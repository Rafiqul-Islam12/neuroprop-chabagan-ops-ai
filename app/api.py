"""HTTP API (driving adapter for the IncidentCommand port). Statement Sections 11-12.

Run:  uvicorn app.api:app --reload --port 8000      then open http://localhost:8000/docs
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import clear_settings, load_settings, load_slo, load_yaml, save_settings
from app.runtime import get_runtime
from core.lifecycle import TransitionError
from core.remediation import ActionRefused, PermissionDenied
from core.sli.observe import observe

app = FastAPI(
    title="CHA-BAGAN OPS AI",
    version="0.2.0",
    description="Agentic AI incident commander for a service mesh - Team NeuroProp. "
                "Observe stage, incident lifecycle and decision history (S2).",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"], allow_headers=["*"],
)

INSTANCE = os.environ.get("INSTANCE_NAME", "api-1")


# ---------------------------------------------------------------- errors (Section 12)

class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, detail: str = ""):
        self.status, self.code, self.message, self.detail = status, code, message, detail


@app.exception_handler(ApiError)
async def _api_error(_: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status,
                        content={"error": exc.code, "message": exc.message, "detail": exc.detail})


@app.exception_handler(TransitionError)
async def _transition_error(_: Request, exc: TransitionError):
    return JSONResponse(status_code=409, content={
        "error": exc.code, "message": exc.message, "detail": exc.detail,
        "current_status": exc.current.value})


@app.exception_handler(ActionRefused)
async def _action_refused(_: Request, exc: ActionRefused):
    return JSONResponse(status_code=409, content={
        "error": exc.code, "message": exc.message, "detail": exc.detail,
        "current_status": exc.current.value, "guards": exc.guards})


@app.exception_handler(PermissionDenied)
async def _forbidden(_: Request, exc: PermissionDenied):
    return JSONResponse(status_code=403, content={"error": "FORBIDDEN", "message": exc.message,
                                                  "detail": exc.detail})


def _not_found(what: str, ident: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"{what} {ident!r} was not found",
                    "no other identifier was substituted; check the id and try again")


# ---------------------------------------------------------------- helpers

def _bundle(scenario: str, reading: str):
    try:
        return get_runtime().telemetry(reading).load(scenario)
    except KeyError as exc:
        raise _not_found("scenario", scenario) from exc


def _observe(scenario: str, reading: Optional[str], objective: Optional[float],
             fill: Optional[str], disabled: Optional[str]):
    dis = {d for d in (disabled or "").split(",") if d} if disabled is not None else None
    try:
        cfg, eff = load_slo(reading, objective, fill, dis, use_settings=True)
    except ValueError as exc:
        raise ApiError(422, "INVALID_INPUT", str(exc), "check reading, objective or fill") from exc
    bundle = _bundle(scenario, eff)
    return observe(bundle, cfg), cfg, eff, bundle


# ---------------------------------------------------------------- health

@app.get("/health", tags=["platform"])
def health():
    return {"status": "ok", "instance": INSTANCE}


@app.get("/ready", tags=["platform"])
def ready():
    rt = get_runtime()
    store_ok = rt.store.ping()
    fixtures_ok = bool(rt.telemetry("part1").list_scenarios())
    body = {"ready": store_ok and fixtures_ok, "instance": INSTANCE,
            "dependencies": {"audit_store": {"ok": store_ok, "url": rt.database_url},
                             "cluster": {"ok": rt.cluster.ping(), "adapter": rt.cluster.name},
                             "outbox": rt.store.outbox_stats(),
                             "telemetry": {"ok": fixtures_ok, "adapter": rt.adapters.get("telemetry")}}}
    return JSONResponse(status_code=200 if body["ready"] else 503, content=body)


# ---------------------------------------------------------------- directory and config

@app.get("/services", tags=["directory"])
def services():
    b = _bundle("A", "part1")
    return [{"id": s.id, "owner": s.owner, "edge_path": s.edge_path} for s in b.services]


@app.get("/slo", tags=["config"])
def slo():
    cfg, reading = load_slo(use_settings=True)
    return {
        "reading": reading,
        "long_window_fill": cfg.long_window_fill,
        "services": {k: v.__dict__ for k, v in cfg.services.items()},
        "exclusions": [{"id": e.id, "enabled": e.enabled, "match": e.match, "metric": e.metric,
                        "description": e.description} for e in cfg.exclusions],
        "ladder": [t.__dict__ for t in cfg.ladder],
        "safety": cfg.safety,
        "overrides": load_settings(),
    }


class SettingsIn(BaseModel):
    reading: Optional[str] = Field(None, pattern="^(part1|corrected)$")
    objective: Optional[float] = Field(None, gt=0.5, lt=1.0)
    long_window_fill: Optional[str] = Field(None, pattern="^(sustained|clean_prior)$")
    disabled_exclusions: Optional[list[str]] = None
    actor: str = "operator"


@app.put("/config/settings", tags=["config"])
def put_settings(body: SettingsIn):
    known = {e["id"] for e in load_yaml("slo.yaml").get("exclusions", [])}
    unknown = set(body.disabled_exclusions or []) - known
    if unknown:
        raise _not_found("exclusion rule", ", ".join(sorted(unknown)))
    values = body.model_dump(exclude={"actor"}, exclude_unset=True)
    if "reading" in values and "long_window_fill" not in values:
        values["long_window_fill"] = None      # follow the reading's default
    saved = save_settings(values)
    rt = get_runtime()
    from core.events import DomainEvent
    rt.store.append(DomainEvent("CONFIG", "config_changed", body.actor, "operator",
                                rt.incidents.clock.now(), json.dumps(values), {"settings": saved}))
    return {"saved": saved}


@app.delete("/config/settings", tags=["config"])
def reset_settings():
    clear_settings()
    return {"saved": {}}


# ---------------------------------------------------------------- scenarios and observe

@app.get("/scenarios", tags=["observe"])
def scenarios():
    rt = get_runtime()
    out = []
    for sid in rt.telemetry("part1").list_scenarios():
        b = rt.telemetry("part1").load(sid)
        out.append({"id": sid, "title": b.title, "requests": len(b.requests),
                    "window_start": b.window_start.isoformat(), "window_end": b.window_end.isoformat()})
    return out


@app.get("/scenarios/{scenario}/observe", tags=["observe"])
def observe_scenario(scenario: str,
                     reading: Optional[str] = Query(None, pattern="^(part1|corrected)$"),
                     objective: Optional[float] = Query(None, gt=0.5, lt=1.0),
                     fill: Optional[str] = Query(None, pattern="^(sustained|clean_prior)$"),
                     disabled: Optional[str] = Query(None, description="comma-separated rule ids")):
    """Recompute the indicator from stored data. Nothing is re-ingested."""
    rep, cfg, eff, b = _observe(scenario, reading, objective, fill, disabled)
    d = rep.as_dict()
    d.update({"title": b.title, "reading": eff, "errata": b.errata,
              "window": {"start": b.window_start.isoformat(), "end": b.window_end.isoformat(),
                         "seconds": b.window_seconds, "rps": b.requests_per_second},
              "ladder_config": [t.__dict__ for t in cfg.ladder]})
    return d


@app.get("/observations", tags=["observe"])
def observations(scenario: str, reading: str = Query("part1", pattern="^(part1|corrected)$"),
                 kind: str = Query("metrics", pattern="^(metrics|logs|spans|revisions|requests)$"),
                 limit: int = Query(50, ge=1, le=500)):
    b = _bundle(scenario, reading)
    if kind == "metrics":
        rows = [{"id": m.id, "name": m.name, "labels": m.labels, "value": m.value} for m in b.metrics]
    elif kind == "logs":
        rows = [{"id": l.id, "timestamp": l.timestamp.isoformat(), "service": l.service,
                 "level": l.level, "message": l.message, "trace_id": l.trace_id} for l in b.logs]
    elif kind == "spans":
        rows = [s.__dict__ for s in b.spans]
    elif kind == "revisions":
        rows = [{**{k: v for k, v in r.__dict__.items() if k != "extra"},
                 "committed_at": r.committed_at.isoformat(), **r.extra} for r in b.revisions]
    else:
        rows = [{**r.__dict__, "timestamp": r.timestamp.isoformat()} for r in b.requests[:limit]]
    return {"scenario": b.scenario, "kind": kind, "count": len(rows), "items": rows[:limit]}


class ReplayIn(BaseModel):
    reading: Optional[str] = Field(None, pattern="^(part1|corrected)$")
    actor: str = "operator"


@app.post("/scenarios/{scenario}/replay", tags=["observe"])
def replay(scenario: str, body: ReplayIn):
    """Replay a fixture into the platform. Detection happens here, not at load."""
    rep, cfg, eff, bundle = _observe(scenario, body.reading, None, None, None)
    return get_runtime().incidents.ingest_observation(
        rep, eff, bundle, cfg.safety.get("emergency_pattern"))


# ---------------------------------------------------------------- incidents

@app.get("/incidents", tags=["incidents"])
def list_incidents(status: Optional[str] = None, severity: Optional[str] = None):
    get_runtime().remediation.tick()
    items = [v.as_dict(with_history=False) for v in get_runtime().incidents.list()]
    if status:
        items = [i for i in items if i["status"] == status]
    if severity:
        items = [i for i in items if i["severity"] == severity]
    return list(reversed(items))


@app.get("/incidents/{incident_id}", tags=["incidents"])
def get_incident(incident_id: str):
    get_runtime().remediation.tick()
    try:
        return get_runtime().incidents.get(incident_id).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


class TransitionIn(BaseModel):
    to: str
    actor: str = "operator"
    role: str = "sre"
    reason: str = ""


@app.post("/incidents/{incident_id}/transition", tags=["incidents"])
def transition(incident_id: str, body: TransitionIn):
    """Generic lifecycle move (S2). Later steps drive this through attribution,
    plans, approvals, actions and verification."""
    try:
        return get_runtime().incidents.transition(incident_id, body.to, body.actor, body.role,
                                                  body.reason).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


class AttributionReviewIn(BaseModel):
    decision: str = Field(..., pattern="^(confirm|reject|correct)$")
    actor: str = "operator"
    role: str = "sre"
    note: str = ""
    correction: Optional[dict] = None


@app.post("/incidents/{incident_id}/attribution", tags=["incidents"])
def review_attribution(incident_id: str, body: AttributionReviewIn):
    """Confirm the platform's cause, reject it (back to review) or correct it.
    Processing state (what the pipeline claimed) stays separate from this decision."""
    try:
        return get_runtime().incidents.review_attribution(
            incident_id, body.decision, body.actor, body.role, body.note, body.correction).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc
    except ValueError as exc:
        raise ApiError(422, "INVALID_INPUT", str(exc), "check the correction fields") from exc


class SeverityIn(BaseModel):
    severity: str = Field(..., pattern="^(SEV-1|SEV-2|SEV-3|UNATTRIBUTED)$")
    reason: str = Field(..., min_length=3)
    actor: str = "operator"
    role: str = "sre"


@app.patch("/incidents/{incident_id}", tags=["incidents"])
def change_severity(incident_id: str, body: SeverityIn):
    """A human changes severity, with a reason that is kept in the history."""
    rt = get_runtime()
    try:
        rt.incidents.get(incident_id)
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc
    from core.events import DomainEvent
    rt.store.append(DomainEvent(incident_id, "severity_changed", body.actor, body.role,
                                rt.incidents.clock.now(), body.reason, {"severity": body.severity}))
    return rt.incidents.get(incident_id).as_dict()


@app.get("/incidents/{incident_id}/evidence/{evidence_id}", tags=["incidents"])
def evidence(incident_id: str, evidence_id: str):
    """Open the exact metric series, log line or span an attribution rests on."""
    rt = get_runtime()
    try:
        inc = rt.incidents.get(incident_id)
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc
    b = _bundle(inc.scenario, inc.reading)
    for coll, kind in ((b.metrics, "metric"), (b.logs, "log"), (b.spans, "span"), (b.revisions, "revision")):
        for item in coll:
            if item.id == evidence_id:
                d = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in item.__dict__.items()}
                return {"kind": kind, "incident": incident_id, "item": d}
    raise _not_found("evidence", evidence_id)


class ClosureIn(BaseModel):
    actor: str = "operator"
    role: str = "sre"
    note: str = ""


@app.post("/incidents/{incident_id}/closure", tags=["incidents"])
def closure(incident_id: str, body: ClosureIn):
    try:
        return get_runtime().incidents.close(incident_id, body.actor, body.role, body.note).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


@app.get("/history/{entity_id}", tags=["incidents"])
def history(entity_id: str):
    events = get_runtime().store.events(entity_id=entity_id)
    if not events:
        raise _not_found("entity", entity_id)
    return [e.as_dict() for e in events]


@app.get("/events", tags=["incidents"])
def recent_events(limit: int = Query(50, ge=1, le=500)):
    return [e.as_dict() for e in reversed(get_runtime().store.events(limit=limit))]


# ---------------------------------------------------------------- decide, remediate, verify

class ActorIn(BaseModel):
    actor: str = "operator"
    role: str = "sre"


@app.post("/incidents/{incident_id}/plans", tags=["remediate"])
def create_plan(incident_id: str, body: ActorIn):
    """Build a plan from the recovery ladder and run the safety chain on the recommended step."""
    try:
        return get_runtime().remediation.propose(incident_id, body.actor, body.role).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


class ApprovalIn(BaseModel):
    action_id: str
    decision: str = Field(..., pattern="^(approve|reject|escalate)$")
    actor: str = "operator"
    role: str = "sre"
    note: str = ""


@app.post("/incidents/{incident_id}/approvals", tags=["remediate"])
def approvals(incident_id: str, body: ApprovalIn):
    """Approve, reject or escalate one action. Only sre or platform may approve (403 otherwise)."""
    try:
        return get_runtime().remediation.decide(incident_id, body.action_id, body.decision, body.actor,
                                                body.role, body.note).as_dict()
    except KeyError as exc:
        raise _not_found("incident or action", f"{incident_id}/{body.action_id}") from exc
    except ValueError as exc:
        raise ApiError(422, "INVALID_INPUT", str(exc)) from exc


class ActionIn(BaseModel):
    plan_id: Optional[str] = None
    action_id: Optional[str] = None
    action: Optional[str] = None
    target: Optional[str] = None
    actor: Optional[str] = None
    role: str = "sre"
    idempotency_key: Optional[str] = None


@app.post("/incidents/{incident_id}/actions", tags=["remediate"])
def actions(incident_id: str, body: ActionIn):
    """Execute an approved action. Idempotent: the same key returns the original outcome (200)."""
    try:
        return get_runtime().remediation.execute(incident_id, body.model_dump(exclude={"role"}), body.role)
    except KeyError as exc:
        raise _not_found("incident, plan or action", str(exc).strip("'")) from exc
    except ValueError as exc:
        raise ApiError(422, "INVALID_INPUT", str(exc), "send plan_id, action_id, action, actor and "
                                                       "idempotency_key") from exc


@app.post("/incidents/{incident_id}/verification", tags=["remediate"])
def verification(incident_id: str, body: ActorIn):
    """Check cause removed and symptom resolved over the hold period (simulated windows)."""
    try:
        return get_runtime().remediation.verify(incident_id, body.actor, body.role).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


class EscalationIn(BaseModel):
    actor: str = "operator"
    role: str = "sre"
    reason: str = Field(..., min_length=3)


@app.post("/incidents/{incident_id}/escalation", tags=["remediate"])
def escalation(incident_id: str, body: EscalationIn):
    try:
        return get_runtime().remediation.escalate(incident_id, body.actor, body.role, body.reason).as_dict()
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc


@app.get("/incidents/{incident_id}/cluster", tags=["remediate"])
def incident_cluster(incident_id: str):
    """The simulated cluster as this incident sees it: live values, owner, change history."""
    rt = get_runtime()
    try:
        view = rt.incidents.get(incident_id)
    except KeyError as exc:
        raise _not_found("incident", incident_id) from exc
    rt.remediation._seed(view)
    from adapters.cluster_sim import predict_flap
    flap = None
    ctl = next((c for c in (view.attribution or {}).get("controllers", []) if c.get("self_heal")), None)
    if ctl:
        rate = (view.indicator or {}).get("error_rate", 0)
        flap = predict_flap(ctl, rate, 0.0007)
    return {"incident": incident_id, "label": "simulated", "objects": rt.cluster.state(incident_id),
            "history": rt.cluster.history(incident_id), "flap_prediction": flap}


@app.get("/approvals", tags=["remediate"])
def pending_approvals():
    rt = get_runtime()
    rt.remediation.tick()
    out = []
    for v in rt.incidents.list():
        if v.status.value == "AWAITING_APPROVAL" and v.approval_request:
            step = next((s for s in (v.plan or {}).get("steps", []) if s["id"] == v.approval_request["step"]), None)
            out.append({"incident": v.id, "severity": v.severity, "summary": v.summary, "step": step,
                        "request": v.approval_request,
                        "approved": bool(step and step["fingerprint"] in v.approvals)})
    return out


@app.get("/revisions", tags=["directory"])
def revisions(scenario: str = "A", reading: str = Query("part1", pattern="^(part1|corrected)$")):
    b = _bundle(scenario, reading)
    return [{**{k: v for k, v in r.__dict__.items() if k != "extra"}, "committed_at": r.committed_at.isoformat(),
             **r.extra} for r in b.revisions]


@app.post("/admin/reset", tags=["platform"])
def admin_reset():
    """Demo data reset (README). Clears history and Control Panel settings."""
    get_runtime().store.reset()
    get_runtime().cluster.reset()
    clear_settings()
    return {"reset": True}


@app.get("/", include_in_schema=False)
def root() -> dict[str, Any]:
    return {"name": "CHA-BAGAN OPS AI", "docs": "/docs", "ui": "http://localhost:5173"}
