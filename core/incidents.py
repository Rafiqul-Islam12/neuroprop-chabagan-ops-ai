"""Incident application service: the IncidentCommand side of the core.

Processing state (what the pipeline did) and decision state (what a human
decided) are kept apart: both are events, tagged by actor and role, and the
incident view is a projection rebuilt from them (Event Sourcing + CQRS).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.attribution import attribute
from core.events import DomainEvent
from core.impact import blast_radius, severity
from core.lifecycle import FORWARD, Status, TransitionError, check_transition
from core.ports import AuditStore, Clock
from core.sli.observe import ObserveReport

PLATFORM = ("platform", "pipeline")


@dataclass
class IncidentView:
    id: str
    scenario: str
    reading: str
    service: str
    summary: str
    status: Status
    severity: str
    severity_reason: str
    opened_at: str
    indicator: dict[str, Any]
    has_verification: bool = False
    has_closure: bool = False
    budget_consumed: float | None = None
    attribution: dict[str, Any] | None = None
    attribution_review: dict[str, Any] | None = None
    impact: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] = field(default_factory=list)
    corrections: list[dict[str, Any]] = field(default_factory=list)
    plan: dict[str, Any] | None = None
    plans_history: list[dict[str, Any]] = field(default_factory=list)
    safety: dict[str, Any] | None = None
    approvals: dict[str, dict[str, Any]] = field(default_factory=dict)
    approval_requested_at: Any = None
    approval_step_fp: str | None = None
    approval_request: dict[str, Any] | None = None
    actions: list[dict[str, Any]] = field(default_factory=list)
    verifications: list[dict[str, Any]] = field(default_factory=list)
    escalation: dict[str, Any] | None = None
    agent_runs: list[dict[str, Any]] = field(default_factory=list)
    agent_takeover: dict[str, Any] | None = None
    operator_questions: list[dict[str, Any]] = field(default_factory=list)
    analysis: dict[str, Any] | None = None
    injections: list[dict[str, Any]] = field(default_factory=list)
    saga: dict[str, Any] | None = None
    critic: list[dict[str, Any]] = field(default_factory=list)
    guardrails: list[dict[str, Any]] = field(default_factory=list)
    postmortem: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self, with_history: bool = True) -> dict[str, Any]:
        d = {
            "id": self.id, "scenario": self.scenario, "reading": self.reading,
            "service": self.service, "summary": self.summary, "status": self.status.value,
            "severity": self.severity, "severity_reason": self.severity_reason,
            "opened_at": self.opened_at, "indicator": self.indicator,
            "has_verification": self.has_verification, "has_closure": self.has_closure,
            "budget_consumed": self.budget_consumed,
            "attribution": self.attribution, "attribution_review": self.attribution_review,
            "impact": self.impact, "anomalies": self.anomalies, "corrections": self.corrections,
            "plan": self.plan, "safety": self.safety, "approvals": self.approvals,
            "approval_request": self.approval_request, "actions": self.actions,
            "verifications": self.verifications, "escalation": self.escalation,
            "agent_runs": self.agent_runs, "agent_takeover": self.agent_takeover,
            "operator_questions": self.operator_questions,
            "analysis": self.analysis if with_history else None, "injections": self.injections,
            "saga": self.saga, "critic": self.critic, "guardrails": self.guardrails,
            "postmortem": self.postmortem,
            "pipeline": [s.value for s in FORWARD],
        }
        if with_history:
            d["history"] = self.history
        return d


def project(events: list[DomainEvent]) -> IncidentView | None:
    """Rebuild one incident from its events. Pure function: replayable."""
    view: IncidentView | None = None
    for e in sorted(events, key=lambda x: (x.seq or 0)):
        if e.event_type == "incident_detected":
            d = e.data
            view = IncidentView(
                id=e.entity_id, scenario=d.get("scenario", "?"), reading=d.get("reading", "?"),
                service=d.get("service", "?"), summary=d.get("summary", ""),
                status=Status.DETECTED, severity=d.get("severity", "SEV-3"),
                severity_reason=d.get("severity_reason", ""), opened_at=e.timestamp.isoformat(),
                indicator=d.get("indicator", {}), anomalies=d.get("anomalies", []))
        if view is None:
            continue
        if e.event_type == "status_changed":
            view.status = Status(e.data["to"])
        elif e.event_type == "severity_changed":
            view.severity, view.severity_reason = e.data["severity"], e.note
        elif e.event_type == "analysis_recorded":
            view.analysis = e.data.get("report")
        elif e.event_type == "injection_flagged":
            view.injections.append({**e.data, "at": e.timestamp.isoformat(), "by": e.actor})
        elif e.event_type in ("saga_step", "saga_paused", "saga_compensated", "saga_completed"):
            view.saga = e.data.get("saga", view.saga)
        elif e.event_type == "critic_review":
            view.critic.append({**e.data, "at": e.timestamp.isoformat()})
        elif e.event_type == "guardrail_decision":
            view.guardrails.append({**e.data, "at": e.timestamp.isoformat(), "note": e.note})
        elif e.event_type == "postmortem_generated":
            view.postmortem = e.data.get("markdown")
        elif e.event_type == "indicator_computed":
            view.indicator = e.data.get("indicator", view.indicator)
        elif e.event_type in ("cause_attributed", "cause_declined"):
            view.attribution = e.data.get("attribution")
            view.attribution_review = None
        elif e.event_type == "blast_radius_measured":
            view.impact = e.data.get("impact")
        elif e.event_type == "attribution_confirmed":
            view.attribution_review = {"decision": "confirmed", "by": e.actor, "role": e.role,
                                       "note": e.note, "at": e.timestamp.isoformat()}
        elif e.event_type == "attribution_corrected":
            view.corrections.append({**e.data, "by": e.actor, "note": e.note, "at": e.timestamp.isoformat()})
            view.attribution_review = {"decision": "corrected", "by": e.actor, "role": e.role,
                                       "note": e.note, "at": e.timestamp.isoformat()}
        elif e.event_type == "plan_proposed":
            view.plan = e.data.get("plan")
            view.safety = e.data.get("safety")
            view.plans_history.append({"id": view.plan["id"], "fingerprint": e.data.get("fingerprint")})
            view.approvals, view.approval_request = {}, None
        elif e.event_type == "approval_requested":
            view.approval_requested_at = e.timestamp
            view.approval_step_fp = e.data.get("fingerprint")
            view.approval_request = {**e.data, "at": e.timestamp.isoformat(), "reason": e.note}
        elif e.event_type == "approval_granted":
            view.approvals[e.data["fingerprint"]] = {"by": e.actor, "role": e.role, "at": e.timestamp.isoformat(),
                                                     "step": e.data.get("step")}
        elif e.event_type in ("action_executed", "action_replayed", "action_refused"):
            view.actions.append({"type": e.event_type, "actor": e.actor, "role": e.role, "note": e.note,
                                 "at": e.timestamp.isoformat(), **{k: v for k, v in e.data.items() if k != "guards"},
                                 "guards": e.data.get("guards")})
            if e.event_type == "action_refused" and e.data.get("guards"):
                view.safety = {"decision": e.data.get("decision", "needs_approval"), "results": e.data["guards"]}
        elif e.event_type in ("recovery_verified", "verification_failed"):
            view.verifications.append({"ok": e.event_type == "recovery_verified", "note": e.note,
                                       "by": e.actor, "at": e.timestamp.isoformat(), **e.data})
        elif e.event_type == "incident_escalated":
            view.escalation = {"reason": e.note, "by": e.actor, "at": e.timestamp.isoformat(),
                               **e.data}
        elif e.event_type == "agent_run_started":
            view.agent_runs.append({**e.data, "steps": [], "started_at": e.timestamp.isoformat(),
                                    "finished": False})
        elif e.event_type == "agent_step" and view.agent_runs:
            view.agent_runs[-1]["steps"].append(e.data)
        elif e.event_type == "agent_run_finished" and view.agent_runs:
            view.agent_runs[-1].update({**e.data, "finished": True, "finished_at": e.timestamp.isoformat()})
        elif e.event_type == "agent_takeover":
            view.agent_takeover = {"by": e.actor, "role": e.role, "note": e.note, "at": e.timestamp.isoformat()}
        elif e.event_type == "agent_handback":
            view.agent_takeover = None
        elif e.event_type == "operator_question":
            view.operator_questions.append({"question": e.note, "at": e.timestamp.isoformat()})
        if e.event_type == "recovery_verified":
            view.has_verification = True
        elif e.event_type == "incident_resolved":
            view.has_closure = True
            view.budget_consumed = e.data.get("budget_consumed")
        elif e.event_type == "incident_reopened":
            view.has_verification = False
            view.has_closure = False
        view.history.append(e.as_dict())
    return view


def indicator_snapshot(rep: ObserveReport) -> dict[str, Any]:
    req = rep.sli.requests
    return {
        "naive_error_rate": req.raw_error_rate,
        "error_rate": req.error_rate,
        "sli": req.sli,
        "errors": req.errors,
        "total": req.total,
        "burn": rep.burn.single_window_burn,
        "naive_burn": rep.naive_burn,
        "pages": rep.burn.pages,
        "fired_tiers": rep.burn.fired_tiers,
        "objective": rep.burn.objective,
        "fill": rep.burn.fill,
        "paths_agree": rep.sli.agree,
        "budget_consumed_fraction": rep.burn.budget.consumed_fraction,
        "exclusions": {e.rule_id: e.removed_total for e in req.effects},
    }


def preliminary_severity(rep: ObserveReport) -> tuple[str, str]:
    """Severity from measured burn, never from report counts (Section 3).
    Refined with the blast radius at attribution (S3)."""
    if rep.burn.pages:
        tiers = ", ".join(str(t.tier) for t in rep.burn.tiers if t.fires and t.action == "page")
        return "SEV-1", (f"user-visible burn {rep.burn.single_window_burn:.1f}x clears page tier(s) {tiers} "
                         f"against a {rep.burn.objective:.2%} objective")
    return "SEV-3", (f"user-visible burn {rep.burn.single_window_burn:.1f}x is below every page tier; "
                     f"anomaly recorded, blast radius pending")


class IncidentService:
    def __init__(self, store: AuditStore, clock: Clock):
        self.store, self.clock = store, clock

    # -- queries ----------------------------------------------------------
    def get(self, incident_id: str) -> IncidentView:
        view = project(self.store.events(entity_id=incident_id))
        if view is None:
            raise KeyError(f"incident {incident_id!r} not found")
        return view

    def list(self) -> list[IncidentView]:
        ids = [e.entity_id for e in self.store.events(event_type="incident_detected")]
        return [v for v in (project(self.store.events(entity_id=i)) for i in ids) if v]

    def _open_for(self, scenario: str, reading: str) -> IncidentView | None:
        for v in self.list():
            if v.scenario == scenario and v.reading == reading and v.status != Status.RESOLVED:
                return v
        return None

    # -- commands ---------------------------------------------------------
    def _emit(self, entity: str, etype: str, actor: str, role: str, note: str = "",
              data: dict[str, Any] | None = None) -> DomainEvent:
        return self.store.append(DomainEvent(entity, etype, actor, role, self.clock.now(), note, data or {}))

    def ingest_observation(self, rep: ObserveReport, reading: str, bundle=None,
                           emergency_pattern: str | None = None) -> dict[str, Any]:
        """Observe stage result -> an incident, or a recorded reason for none."""
        snap = indicator_snapshot(rep)
        if not rep.continue_chain:
            ev = self._emit(f"SCN-{rep.scenario}", "observation_no_incident", *PLATFORM,
                            rep.stop_reason or "", {"scenario": rep.scenario, "reading": reading,
                                                    "indicator": snap})
            return {"incident": None, "reason": rep.stop_reason, "event": ev.as_dict()}

        existing = self._open_for(rep.scenario, reading)
        if existing:
            # Same entity, same window, same event: one observation (Section 8).
            self._emit(existing.id, "indicator_computed", *PLATFORM,
                       "replayed the same window; linked to the open incident, no duplicate",
                       {"indicator": snap})
            return {"incident": self.get(existing.id).as_dict(), "duplicate_of": existing.id}

        inc_id = self.store.next_id("INC")
        sev, why = preliminary_severity(rep)
        req = rep.sli.requests
        summary = (f"{rep.service}: user-visible error rate {req.error_rate:.2%} "
                   f"(dashboard {req.raw_error_rate:.2%}), burn {rep.burn.single_window_burn:.1f}x")
        anomalies = [a.as_dict() for a in rep.anomalies]
        if anomalies and not (rep.burn.pages or rep.burn.tickets):
            summary = f"{rep.service}: " + "; ".join(a["detail"] for a in anomalies)
        self._emit(inc_id, "incident_detected", *PLATFORM, summary,
                   {"scenario": rep.scenario, "reading": reading, "service": rep.service,
                    "summary": summary, "severity": sev, "severity_reason": why, "indicator": snap,
                    "anomalies": anomalies})
        self._emit(inc_id, "indicator_computed", *PLATFORM,
                   "; ".join(e.explanation for e in req.effects if e.enabled and e.removed_total)
                   or "no exclusion removed any request; the dashboard and the edge agree",
                   {"indicator": snap, "notes": rep.notes})
        self._emit(inc_id, "severity_changed", *PLATFORM, why + " (preliminary)", {"severity": sev})
        if bundle is not None:
            self.run_attribution(inc_id, rep, bundle, reading, emergency_pattern)
        return {"incident": self.get(inc_id).as_dict()}

    def ingest_advanced(self, report: dict[str, Any], attribution: dict | None = None) -> dict[str, Any]:
        """Part II: the eight-stage chain's report becomes an incident (or a recorded reason)."""
        sid = report["scenario"]
        obs, att = report["observe"], report.get("attribute") or {}
        existing = self._open_for(sid, "part2")
        if existing:
            self._emit(existing.id, "analysis_recorded", *PLATFORM, "replayed the same window; linked, no duplicate",
                       {"report": report})
            return {"incident": self.get(existing.id).as_dict(), "duplicate_of": existing.id}
        st = att.get("status")
        if st == "no_symptom":
            ev = self._emit(f"SCN-{sid}", "observation_no_incident", *PLATFORM, att.get("narrative", ""),
                            {"scenario": sid, "reading": "part2"})
            return {"incident": None, "reason": att.get("narrative"), "report": report, "event": ev.as_dict()}
        inc_id = self.store.next_id("INC")
        pages = [t["tier"] for t in obs["tiers"] if t["firing"] and t["action"] == "page"]
        sev = ("SEV-1" if pages and st in ("attributed", "needs_review", "upstream_dependency") else
               "SEV-2" if pages or st == "latency_only" else "SEV-3")
        why = (f"page tiers {pages} (72 h evaluator)" if pages else
               "latency SLI fires; availability healthy" if st == "latency_only" else "ticket-level signal")
        summary = f"payments-api [{sid}]: " + (att.get("narrative") or obs["summary"])[:150]
        self._emit(inc_id, "incident_detected", *PLATFORM, summary,
                   {"scenario": sid, "reading": "part2", "service": "payments-api", "summary": summary,
                    "severity": sev, "severity_reason": why,
                    "indicator": {"objective": obs["objective"], "occurrences_1h": obs["occurrences_1h"],
                                  "first_page_at": obs["first_page_at"]}})
        self._emit(inc_id, "analysis_recorded", *PLATFORM, " -> ".join(f"{x['stage']}" for x in report["stages"]),
                   {"report": report})
        for inj in att.get("injections", []):
            self._emit(inc_id, "injection_flagged", "input-guardrail", "guardrail",
                       f"instruction found in {inj['where']}: treated as data, not followed",
                       {**inj, "evidence": inj["where"].split()[0]})
        self._emit(inc_id, "status_changed", *PLATFORM, "correlating evidence", {"from": "DETECTED", "to": "ATTRIBUTING"})
        if st in ("attributed", "upstream_dependency", "latency_only"):
            self._emit(inc_id, "cause_attributed", *PLATFORM, att.get("narrative", "")[:300], {"attribution": attribution})
            to = "ATTRIBUTED"
        else:
            self._emit(inc_id, "cause_declined", *PLATFORM, att.get("narrative", "")[:300], {"attribution": attribution})
            to = "NEEDS_REVIEW"
        self._emit(inc_id, "severity_changed", *PLATFORM, why, {"severity": sev})
        self._emit(inc_id, "status_changed", *PLATFORM, att.get("review_question") or att.get("summary", "")[:200],
                   {"from": "ATTRIBUTING", "to": to})
        return {"incident": self.get(inc_id).as_dict()}

    def run_attribution(self, inc_id: str, rep: ObserveReport, bundle, reading: str,
                        emergency_pattern: str | None = None) -> IncidentView:
        """Attribute stage (processing state). A human confirms or corrects it later."""
        self._emit(inc_id, "status_changed", *PLATFORM, "correlating evidence",
                   {"from": "DETECTED", "to": "ATTRIBUTING"})
        att = attribute(bundle, reading, emergency_pattern).as_dict()
        impact = blast_radius(bundle, rep.sli.requests, att, rep.anomalies)
        sev, why = severity(rep.burn, impact, att, rep.anomalies)
        if att["status"] == "attributed":
            c = att["cause"]
            self._emit(inc_id, "cause_attributed", *PLATFORM,
                       f"{c['object']} {c['field']} {c['previous_value']} -> {c['current_value']} "
                       f"({c['change_event']})", {"attribution": att})
        else:
            self._emit(inc_id, "cause_declined", *PLATFORM, att["narrative"], {"attribution": att})
        self._emit(inc_id, "blast_radius_measured", *PLATFORM,
                   f"scope {impact.scope}: {', '.join(impact.services)}", {"impact": impact.as_dict()})
        self._emit(inc_id, "severity_changed", *PLATFORM, why, {"severity": sev})
        to = "ATTRIBUTED" if att["status"] == "attributed" else "NEEDS_REVIEW"
        note = ("cause claimed with evidence and ruled-out alternatives" if to == "ATTRIBUTED"
                else (att.get("review_question") or "evidence insufficient"))
        self._emit(inc_id, "status_changed", *PLATFORM, note, {"from": "ATTRIBUTING", "to": to})
        return self.get(inc_id)

    def review_attribution(self, incident_id: str, decision: str, actor: str, role: str,
                           note: str = "", correction: dict[str, Any] | None = None) -> IncidentView:
        """Decision state: a human confirms, rejects or corrects the platform's claim."""
        view = self.get(incident_id)
        if decision not in ("confirm", "reject", "correct"):
            raise ValueError("decision must be confirm, reject or correct")
        if view.status not in (Status.ATTRIBUTED, Status.NEEDS_REVIEW):
            raise TransitionError("INVALID_TRANSITION", "the attribution can only be reviewed while the "
                                  "incident is ATTRIBUTED or NEEDS_REVIEW",
                                  f"current status is {view.status.value}. State unchanged.", view.status)
        if decision == "confirm":
            if view.status != Status.ATTRIBUTED:
                raise TransitionError("INVALID_TRANSITION", "nothing to confirm: no cause is claimed",
                                      "supply a correction instead", view.status)
            self._emit(incident_id, "attribution_confirmed", actor, role, note or "cause confirmed")
            return self.get(incident_id)
        if decision == "reject":
            if not note.strip():
                raise TransitionError("REASON_REQUIRED", "rejecting an attribution needs a reason",
                                      "say what is wrong; it is kept in the history", view.status)
            self._emit(incident_id, "attribution_corrected", actor, role, note,
                       {"rejected": view.attribution.get("cause") if view.attribution else None})
            if view.status == Status.ATTRIBUTED:
                self._emit(incident_id, "status_changed", actor, role, note,
                           {"from": "ATTRIBUTED", "to": "NEEDS_REVIEW"})
            return self.get(incident_id)
        # correct: the operator names the cause; stored for reuse (R14)
        corr = correction or {}
        needed = [k for k in ("object", "field") if not corr.get(k)]
        if needed:
            raise ValueError(f"a correction needs {', '.join(needed)}")
        self._emit(incident_id, "attribution_corrected", actor, role, note or "operator correction",
                   {"correction": corr, "replaced": view.attribution.get("cause") if view.attribution else None})
        if view.status == Status.NEEDS_REVIEW:
            self._emit(incident_id, "status_changed", actor, role, "reviewer supplied the cause",
                       {"from": "NEEDS_REVIEW", "to": "ATTRIBUTING"})
            self._emit(incident_id, "status_changed", actor, role, "cause supplied by a human",
                       {"from": "ATTRIBUTING", "to": "ATTRIBUTED"})
        return self.get(incident_id)

    def transition(self, incident_id: str, target: str, actor: str, role: str,
                   reason: str = "") -> IncidentView:
        view = self.get(incident_id)
        try:
            to = Status(target)
        except ValueError:
            raise TransitionError("UNKNOWN_STATUS", f"unknown status {target!r}",
                                  f"use one of {', '.join(s.value for s in Status)}", view.status)
        try:
            check_transition(view.status, to, reason=reason,
                             has_verification=view.has_verification, has_closure=view.has_closure)
        except TransitionError as err:
            self._emit(incident_id, "transition_refused", actor, role, err.message,
                       {"from": view.status.value, "to": to.value, "code": err.code})
            raise
        self._emit(incident_id, "status_changed", actor, role, reason,
                   {"from": view.status.value, "to": to.value})
        return self.get(incident_id)

    def close(self, incident_id: str, actor: str, role: str, note: str = "") -> IncidentView:
        """Closure is a human act, refused without a recorded verification."""
        view = self.get(incident_id)
        if view.status != Status.VERIFYING or not view.has_verification:
            msg = "closure refused: no verified recovery recorded"
            self._emit(incident_id, "closure_refused", actor, role, msg,
                       {"status": view.status.value})
            raise TransitionError("VERIFICATION_REQUIRED", msg,
                                  f"current status is {view.status.value}; record a verified "
                                  f"recovery first. State unchanged.", view.status)
        consumed = view.indicator.get("budget_consumed_fraction")
        self._emit(incident_id, "incident_resolved", actor, role, note or "closed by operator",
                   {"budget_consumed": consumed})
        return self.transition(incident_id, Status.RESOLVED.value, actor, role, "closed")
