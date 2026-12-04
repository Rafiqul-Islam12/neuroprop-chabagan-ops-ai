"""Incident application service: the IncidentCommand side of the core.

Processing state (what the pipeline did) and decision state (what a human
decided) are kept apart: both are events, tagged by actor and role, and the
incident view is a projection rebuilt from them (Event Sourcing + CQRS).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.events import DomainEvent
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
    history: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self, with_history: bool = True) -> dict[str, Any]:
        d = {
            "id": self.id, "scenario": self.scenario, "reading": self.reading,
            "service": self.service, "summary": self.summary, "status": self.status.value,
            "severity": self.severity, "severity_reason": self.severity_reason,
            "opened_at": self.opened_at, "indicator": self.indicator,
            "has_verification": self.has_verification, "has_closure": self.has_closure,
            "budget_consumed": self.budget_consumed,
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
                indicator=d.get("indicator", {}))
        if view is None:
            continue
        if e.event_type == "status_changed":
            view.status = Status(e.data["to"])
        elif e.event_type == "severity_changed":
            view.severity, view.severity_reason = e.data["severity"], e.note
        elif e.event_type == "indicator_computed":
            view.indicator = e.data.get("indicator", view.indicator)
        elif e.event_type == "recovery_verified":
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
        tiers = ", ".join(str(t) for t in rep.burn.fired_tiers)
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

    def ingest_observation(self, rep: ObserveReport, reading: str) -> dict[str, Any]:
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
        self._emit(inc_id, "incident_detected", *PLATFORM, summary,
                   {"scenario": rep.scenario, "reading": reading, "service": rep.service,
                    "summary": summary, "severity": sev, "severity_reason": why, "indicator": snap})
        self._emit(inc_id, "indicator_computed", *PLATFORM,
                   "; ".join(e.explanation for e in req.effects if e.enabled and e.removed_total)
                   or "no exclusion removed any request; the dashboard and the edge agree",
                   {"indicator": snap, "notes": rep.notes})
        self._emit(inc_id, "severity_changed", *PLATFORM, why, {"severity": sev})
        return {"incident": self.get(inc_id).as_dict()}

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
