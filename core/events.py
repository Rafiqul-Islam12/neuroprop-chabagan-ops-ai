"""Domain events (statement Section 9, minimum history fields).

History is append-only (Event Sourcing): incident state is rebuilt from these
events, so nothing is ever overwritten, re-timestamped or silently removed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# Section 9 event types, plus the ones later stages add.
EVENT_TYPES = {
    "analysis_recorded", "injection_flagged", "saga_step", "saga_paused", "saga_compensated", "saga_completed",
    "critic_review", "plan_edited", "guardrail_decision", "alert_fired", "alert_cleared", "postmortem_generated",
    "correction_recorded", "chaos_injected",
    "incident_detected", "indicator_computed", "cause_attributed", "cause_declined",
    "severity_changed", "plan_proposed", "approval_requested", "action_executed",
    "action_replayed", "action_refused", "recovery_verified", "incident_resolved",
    "incident_escalated",
    # additions (documented in README)
    "status_changed", "transition_refused", "closure_refused", "observation_no_incident",
    "config_changed", "incident_reopened",
    "attribution_confirmed", "attribution_corrected", "blast_radius_measured",
    "approval_granted", "approval_rejected", "verification_failed", "action_undone",
    "agent_run_started", "agent_step", "agent_run_finished", "agent_proposal", "operator_question",
    "agent_takeover", "agent_handback",
}


@dataclass(frozen=True)
class DomainEvent:
    entity_id: str
    event_type: str
    actor: str
    role: str
    timestamp: datetime
    note: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: f"EVT-{uuid.uuid4().hex[:12]}")
    seq: int | None = None          # assigned by the store

    def __post_init__(self):
        if self.event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {self.event_type!r}")
        if self.timestamp.tzinfo is None:
            raise ValueError("event timestamps must carry a UTC offset")

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "seq": self.seq, "entity_id": self.entity_id,
            "event_type": self.event_type, "actor": self.actor, "role": self.role,
            "timestamp": self.timestamp.isoformat(), "note": self.note, "data": self.data,
        }
