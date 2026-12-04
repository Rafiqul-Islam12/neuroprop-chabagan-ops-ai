"""Decide stage, part 1: the recovery ladder (R4).

retry with backoff -> refresh -> circuit-break -> fall back -> roll back -> quarantine -> escalate

Every rung is listed with its safety classification (idempotency class,
reversibility, blast radius) and whether it would actually help for this
cause, with the reason. The recommendation is the least invasive rung that
is both applicable and effective. The first step is never "restart the
broken-looking service".
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

LADDER = ["retry_with_backoff", "refresh", "circuit_break_single_route", "fall_back",
          "roll_back", "quarantine", "escalate"]


@dataclass
class Step:
    id: str
    rung: str
    title: str
    target: str | None
    args: dict[str, Any]
    idempotency: str          # idempotent | non-idempotent | irreversible
    reversible: bool
    blast_radius: str
    applicable: bool
    effective: bool
    reason: str
    autonomy: str             # L0-L3 ceiling for this kind of action (config)
    recommended: bool = False

    @property
    def key(self) -> str:
        """Stable fingerprint of exactly this action and its arguments."""
        raw = f"{self.rung}|{self.target}|{sorted(self.args.items())}"
        return hashlib.sha1(raw.encode()).hexdigest()[:12]

    def as_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["fingerprint"] = self.key
        return d


@dataclass
class Plan:
    id: str
    incident_id: str
    steps: list[Step]
    rationale: str
    notes: list[str] = field(default_factory=list)

    @property
    def recommended(self) -> Step | None:
        return next((s for s in self.steps if s.recommended), None)

    def step(self, step_id: str) -> Step | None:
        return next((s for s in self.steps if s.id == step_id), None)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "incident_id": self.incident_id, "rationale": self.rationale,
                "notes": self.notes, "steps": [s.as_dict() for s in self.steps],
                "recommended": self.recommended.id if self.recommended else None}


def _lvl(autonomy: dict[str, Any], rung: str) -> str:
    return autonomy.get("per_action", {}).get(rung, autonomy.get("default", "L1"))


def build_plan(plan_id: str, incident_id: str, attribution: dict[str, Any] | None,
               impact: dict[str, Any] | None, autonomy: dict[str, Any]) -> Plan:
    att = attribution or {}
    cause = att.get("cause") or {}
    mode = att.get("failure_mode")
    upstream = att.get("upstream") or "the upstream"
    scope = (impact or {}).get("scope", "edge")
    n = iter(range(1, 50))
    steps: list[Step] = []

    def add(rung, title, target, args, idem, rev, blast, applicable, effective, reason):
        steps.append(Step(f"{plan_id}-S{next(n)}", rung, title, target, args, idem, rev, blast,
                          applicable, effective, reason, _lvl(autonomy, rung)))

    workload = cause.get("kind") == "workload"
    canary = mode == "GENUINE" and "canary" in (cause.get("object", "") + cause.get("field", ""))
    platform_cause = cause.get("source") == "platform"

    # 1. retry with backoff
    add("retry_with_backoff", "Retry failed calls with backoff", None, {}, "idempotent", True,
        "caller only", True, False,
        "retries add attempts against the same limit; they amplify an overflow instead of fixing it"
        if mode in ("UO", "UH", "RL", "URX") else "the failures are not transient")
    # 2. refresh
    add("refresh", "Refresh endpoints and caches", None, {}, "idempotent", True, "caller only",
        True, False, "nothing stale to refresh: the cause is a configured value, not cached state"
        if not workload else "the replica crashes on start; a refresh does not change that")
    # 3. circuit-break a single route (canary: send canary traffic back to stable)
    if canary:
        route = cause.get("object", "").replace("DestinationRule/", "")
        add("circuit_break_single_route", "Halt the canary: route its traffic back to stable",
            "VirtualService/payments-to-ledger", {"subset": "canary", "weight": 0},
            "idempotent", True, "canary subset only", True, True,
            f"stops the failing canary ({cause.get('current_value')}) for its users; stable is healthy")
    else:
        add("circuit_break_single_route", "Fail fast on the affected route", f"route to {upstream}",
            {"route": "/v1/payments/charge"}, "idempotent", True, "one route", True, False,
            "protects the upstream but returns errors faster; it does not restore capacity")
    # 4. fall back
    add("fall_back", "Serve a fallback response", None, {}, "idempotent", True, "one route",
        False, False, "no fallback exists for ledger writes: a payment cannot be half-recorded")
    # 5. roll back the attributed change
    if cause.get("kind") == "configuration" and not canary:
        prev, cur = cause.get("previous_value"), cause.get("current_value")
        if platform_cause:
            add("roll_back", f"Roll back {cause['field'].split('.')[-1]} again", cause["object"],
                {"field": cause["field"], "from": cur, "to": prev}, "idempotent", True,
                f"{upstream} for every caller", True, False,
                f"no known-good value: {prev} caused the original overflow and {cur} is invalid; "
                f"another rollback would loop")
        else:
            add("roll_back", f"Roll back {cause['field'].split('.')[-1]} {cur} -> {prev}", cause["object"],
                {"field": cause["field"], "from": cur, "to": prev, "change_event": cause.get("change_event")},
                "idempotent", True, f"all calls from payments-api to {upstream}", True, True,
                f"restores the value that was live before {cause.get('change_event')}; setting a value "
                f"twice has the same effect as once, and the old value is kept for undo")
    else:
        add("roll_back", "Roll back a configuration change", None, {}, "idempotent", True, "n/a",
            False, False, "no configuration change is the cause" if workload or not cause else
            "the canary is halted at the route instead (narrower)")
    # 6. quarantine
    if workload:
        pod = cause.get("object")
        add("quarantine", f"Quarantine {pod.split('/')[-1]}", pod, {"action": "remove_from_endpoints"},
            "idempotent", True, "one replica of six", True, True,
            "takes the crash-looping replica out of rotation; the deployment replaces it")
    else:
        add("quarantine", "Quarantine a replica", None, {}, "idempotent", True, "n/a", False, False,
            "no single replica is at fault")
    # 7. escalate
    add("escalate", "Escalate to the owning team with the evidence bundle", None, {},
        "idempotent", True, "none", True, True, "always available; a human takes ownership")

    rec = next((s for s in steps if s.applicable and s.effective and s.rung != "escalate"), None)
    rec = rec or steps[-1]
    rec.recommended = True
    notes = ["never 'restart the broken-looking service': payments-api is the caller, not the cause"]
    if platform_cause:
        notes.append("the platform's own earlier rollback caused this; escalating instead of looping")
    rationale = (f"Recommended: {rec.title}. It is the least invasive rung that addresses "
                 f"{mode or 'the failure'} for this cause." if rec.rung != "escalate"
                 else "No rung would restore service safely; escalate with the evidence.")
    return Plan(plan_id, incident_id, steps, rationale, notes)
