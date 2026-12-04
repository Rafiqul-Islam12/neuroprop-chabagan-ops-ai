"""Decide -> Remediate -> Verify (R4, R5, R6): plans, approvals, idempotent
actions through a transactional outbox, verification and escalation.

Validation order for an action request (statement Section 12):
field presence -> identifier resolution -> idempotency -> approval -> state.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from core.lifecycle import Status, TransitionError
from core.plan import Plan, Step, build_plan
from core.safety import SafetyContext, evaluate
from core.verify import verify

APPROVER_ROLES = ("sre", "platform")


class PermissionDenied(Exception):
    def __init__(self, message: str, detail: str):
        super().__init__(message)
        self.message, self.detail = message, detail


class ActionRefused(Exception):
    """A 409 with a distinct code: APPROVAL_REQUIRED, RECENT_HUMAN_CHANGE, CONTROLLER_CONFLICT..."""

    def __init__(self, code: str, message: str, detail: str, current: Status, guards: list[dict]):
        super().__init__(message)
        self.code, self.message, self.detail, self.current, self.guards = code, message, detail, current, guards


@dataclass
class RemediationConfig:
    autonomy: dict[str, Any]
    hold_minutes: float = 30
    verify_windows: int = 2
    approval_timeout_minutes: float = 10
    max_identical_plans: int = 2
    max_verify_attempts: int = 2
    inline_worker: bool = True
    autonomy_fn: Any = None          # live settings (kill switch, level); falls back to `autonomy`

    def current_autonomy(self) -> dict[str, Any]:
        return self.autonomy_fn() if self.autonomy_fn else self.autonomy


class RemediationService:
    def __init__(self, incidents, cluster, cfg: RemediationConfig, bundle_loader):
        self.inc, self.cluster, self.cfg, self.load = incidents, cluster, cfg, bundle_loader

    # ---------------------------------------------------------------- helpers
    def _emit(self, *a, **k):
        return self.inc._emit(*a, **k)

    def _move(self, inc_id, to, actor, role, reason):
        return self.inc.transition(inc_id, to, actor, role, reason)

    def _plan(self, view) -> Plan | None:
        p = view.plan
        if not p:
            return None
        steps = [Step(**{k: v for k, v in s.items() if k != "fingerprint"}) for s in p["steps"]]
        return Plan(p["id"], p["incident_id"], steps, p["rationale"], p.get("notes", []))

    def _seed(self, view):
        if self.cluster is not None:
            ctl = (view.attribution or {}).get("controllers", [])
            self.cluster.seed(view.id, self.load(view.scenario, view.reading), ctl)

    def _actions_last_hour(self) -> int:
        now = self.inc.clock.now()
        return sum(1 for e in self.inc.store.events(event_type="action_executed")
                   if now - e.timestamp <= timedelta(hours=1))

    def _safety(self, view, step: Step, approved_by: str | None = None):
        att = view.attribution or {}
        return evaluate(SafetyContext(step.as_dict(), att.get("ownership"), att.get("controllers", []),
                                      att.get("cause"), self.cfg.current_autonomy(), self.cfg.hold_minutes, approved_by,
                                      self._actions_last_hour()))

    # ---------------------------------------------------------------- plan
    def propose(self, inc_id: str, actor: str = "platform", role: str = "pipeline") -> Any:
        view = self.inc.get(inc_id)
        if view.status not in (Status.ATTRIBUTED, Status.PLANNING):
            raise TransitionError("INVALID_TRANSITION", "a plan needs a confirmed or claimed cause",
                                  f"current status is {view.status.value}; attribute or review first. "
                                  f"State unchanged.", view.status)
        if view.status == Status.ATTRIBUTED:
            self._move(inc_id, "PLANNING", actor, role, "building a plan from the recovery ladder")
        self._seed(view)
        view = self.inc.get(inc_id)
        plan = build_plan(self.inc.store.next_id("PLAN"), inc_id, view.attribution, view.impact,
                          self.cfg.current_autonomy())
        rec = plan.recommended
        same = sum(1 for p in view.plans_history if p.get("fingerprint") == rec.key)
        safety = self._safety(view, rec)
        self._emit(inc_id, "plan_proposed", actor, role, plan.rationale,
                   {"plan": plan.as_dict(), "safety": safety.as_dict(), "fingerprint": rec.key})
        if same >= self.cfg.max_identical_plans:
            return self.escalate(inc_id, actor, role,
                                 f"the same plan ({rec.title}) was proposed {same + 1} times; loop guard "
                                 f"(max {self.cfg.max_identical_plans}) stops it")
        if rec.rung == "escalate":
            return self.escalate(inc_id, actor, role, plan.rationale)
        if safety.decision == "refused":
            b = safety.blocking
            self._emit(inc_id, "action_refused", actor, role, b.reason,
                       {"step": rec.id, "guard": b.guard, "code": b.code, "decision": "refused",
                        "guards": safety.as_dict()["results"]})
            return self.escalate(inc_id, actor, role, f"{b.guard} guard refused: {b.reason}")
        if safety.decision == "needs_approval":
            self._emit(inc_id, "approval_requested", actor, role, safety.blocking.reason,
                       {"step": rec.id, "fingerprint": rec.key, "guard": safety.blocking.guard,
                        "approver_roles": list(APPROVER_ROLES),
                        "timeout_minutes": self.cfg.approval_timeout_minutes})
            return self._move(inc_id, "AWAITING_APPROVAL", actor, role,
                              f"waiting for a human: {safety.blocking.guard}")
        # auto (L3, every guard passed)
        self.execute(inc_id, {"plan_id": plan.id, "action_id": rec.id, "action": rec.rung,
                              "target": rec.target, "actor": "platform",
                              "idempotency_key": f"{inc_id}:{rec.key}"}, role="pipeline")
        return self.inc.get(inc_id)

    # ---------------------------------------------------------------- approvals
    def decide(self, inc_id: str, step_id: str, decision: str, actor: str, role: str, note: str = ""):
        view = self.inc.get(inc_id)
        if decision not in ("approve", "reject", "escalate"):
            raise ValueError("decision must be approve, reject or escalate")
        if decision == "escalate":
            return self.escalate(inc_id, actor, role, note or "escalated by a human")
        if role not in APPROVER_ROLES:
            raise PermissionDenied(f"role {role!r} cannot {decision} actions",
                                   f"needs one of {', '.join(APPROVER_ROLES)} (the on-call SRE or a platform "
                                   f"engineer); service owners and managers can review but not approve")
        if view.status != Status.AWAITING_APPROVAL:
            raise TransitionError("INVALID_TRANSITION", "nothing is waiting for approval",
                                  f"current status is {view.status.value}. State unchanged.", view.status)
        plan = self._plan(view)
        step = plan.step(step_id) if plan else None
        if step is None:
            raise KeyError(f"action {step_id!r} is not part of {plan.id if plan else 'any plan'}")
        if decision == "approve":
            self._emit(inc_id, "approval_granted", actor, role, note or "approved",
                       {"step": step.id, "fingerprint": step.key, "action": step.rung, "target": step.target,
                        "args": step.args})
            return self.inc.get(inc_id)
        if not note.strip():
            raise TransitionError("REASON_REQUIRED", "rejecting needs a reason", "it is kept in the history",
                                  view.status)
        self._emit(inc_id, "approval_rejected", actor, role, note, {"step": step.id})
        return self._move(inc_id, "NEEDS_REVIEW", actor, role, f"plan rejected: {note}")

    # ---------------------------------------------------------------- actions
    def execute(self, inc_id: str, body: dict[str, Any], role: str = "sre"):
        # 1. field presence
        missing = [k for k in ("plan_id", "action_id", "action", "idempotency_key", "actor") if not body.get(k)]
        if missing:
            raise ValueError(f"missing field(s): {', '.join(missing)}")
        # 2. identifier resolution
        view = self.inc.get(inc_id)                                     # KeyError -> 404
        plan = self._plan(view)
        if plan is None or plan.id != body["plan_id"]:
            raise KeyError(f"plan {body['plan_id']!r} is not the current plan of {inc_id}")
        step = plan.step(body["action_id"])
        if step is None:
            raise KeyError(f"action {body['action_id']!r} is not in {plan.id}")
        if step.rung != body["action"] or (body.get("target") and body["target"] != step.target):
            raise ValueError(f"action and target must match {step.id}: {step.rung} on {step.target}")
        key, actor = body["idempotency_key"], body["actor"]
        # 3. idempotency
        prior = self.inc.store.idem_get(key)
        if prior and prior["status"] == "done":
            self._emit(inc_id, "action_replayed", actor, role,
                       "same idempotency key: original outcome returned, side effect not applied again",
                       {"step": step.id, "idempotency_key": key, "outcome": prior["outcome"]})
            return {"replayed": True, "outcome": prior["outcome"], "incident": self.inc.get(inc_id).as_dict()}
        # 4. approval and guards
        approved_by = view.approvals.get(step.key, {}).get("by")
        safety = self._safety(view, step, approved_by)
        if safety.decision in ("refused", "needs_approval"):
            b = safety.blocking
            code = b.code if b.code in ("RECENT_HUMAN_CHANGE", "CONTROLLER_CONFLICT", "KILL_SWITCH") \
                else "APPROVAL_REQUIRED"
            self._emit(inc_id, "action_refused", actor, role, b.reason,
                       {"step": step.id, "guard": b.guard, "code": code, "idempotency_key": key,
                        "decision": safety.decision, "guards": safety.as_dict()["results"]})
            detail = b.reason + (" Approver role: sre or platform." if code != "CONTROLLER_CONFLICT" else "")
            raise ActionRefused(code, f"{step.rung} on {step.target} refused by the {b.guard} guard", detail,
                                view.status, safety.as_dict()["results"])
        # 5. state
        if view.status not in (Status.AWAITING_APPROVAL, Status.PLANNING):
            raise TransitionError("INVALID_TRANSITION", "an action runs from PLANNING or AWAITING_APPROVAL",
                                  f"current status is {view.status.value}. State unchanged.", view.status)
        if step.rung == "escalate":
            return {"incident": self.escalate(inc_id, actor, role, "escalation chosen from the plan").as_dict()}
        claimed, existing = self.inc.store.idem_claim(key, inc_id)
        if not claimed:                                                 # another instance won the race
            return {"replayed": True, "outcome": existing["outcome"], "incident": view.as_dict()}
        self._move(inc_id, "EXECUTING", actor, role, f"{step.rung} on {step.target} ({safety.decision})")
        self.inc.store.outbox_put("action", {"incident": inc_id, "step": step.as_dict(), "key": key,
                                             "actor": actor, "role": role, "decision": safety.decision})
        if self.cfg.inline_worker:
            self.drain("api-inline")
        return {"replayed": False, "incident": self.inc.get(inc_id).as_dict()}

    def drain(self, worker: str = "worker-1", limit: int = 20) -> int:
        """Worker side of the outbox: apply each action exactly once."""
        n = 0
        while n < limit:
            item = self.inc.store.outbox_claim(worker)
            if not item:
                break
            n += 1
            p = item["payload"]
            inc_id, step, key = p["incident"], p["step"], p["key"]
            try:
                outcome = self._apply(inc_id, step, p["actor"])
                outcome["worker"] = worker
                self.inc.store.idem_finish(key, outcome)
                self._emit(inc_id, "action_executed", p["actor"], p["role"],
                           f"{step['rung']} on {step['target']}: {outcome.get('before')} -> {outcome.get('after')} "
                           f"(simulated)", {"step": step["id"], "idempotency_key": key, "outcome": outcome,
                                            "decision": p["decision"]})
                self.inc.store.outbox_finish(item["id"], "done", outcome)
                self._move(inc_id, "VERIFYING", "platform", "pipeline",
                           "action applied; an applied action is not a recovery - verifying")
            except Exception as exc:                                    # pragma: no cover - defensive
                self.inc.store.idem_release(key)
                self.inc.store.outbox_finish(item["id"], "failed", {"error": str(exc)})
                self.escalate(inc_id, "platform", "pipeline", f"action failed: {exc}")
        return n

    def _apply(self, inc_id: str, step: dict, actor: str) -> dict:
        rung, target, args = step["rung"], step["target"], step["args"]
        if self.cluster is None or not target:
            return {"before": None, "after": None, "note": "no cluster change for this rung"}
        if rung == "roll_back":
            return self.cluster.apply(inc_id, target, args["field"], str(args["to"]), actor, step["id"])
        if rung == "circuit_break_single_route":
            obj = next((r["object_ref"] for r in self.cluster.state(inc_id) if r["field"] == "weight"), target)
            return self.cluster.apply(inc_id, obj, "weight", "0", actor, step["id"])
        if rung == "quarantine":
            return self.cluster.apply(inc_id, target, "endpoints", "removed", actor, step["id"])
        return {"before": None, "after": None, "note": "no cluster change for this rung"}

    # ---------------------------------------------------------------- verify
    def verify(self, inc_id: str, actor: str, role: str):
        view = self.inc.get(inc_id)
        if view.status != Status.VERIFYING:
            raise TransitionError("INVALID_TRANSITION", "verification runs after an action",
                                  f"current status is {view.status.value}. State unchanged.", view.status)
        cause = (view.attribution or {}).get("cause") or {}
        live = {}
        if self.cluster is not None:
            for r in self.cluster.state(inc_id):
                if r["object_ref"] == cause.get("object") or r["field"] in ("weight", "endpoints"):
                    live[r["field"]] = r["value"]
        v = verify(view.as_dict(), live, self.cfg.verify_windows)
        if v.ok:
            self._emit(inc_id, "recovery_verified", actor, role, v.detail, {"verification": v.as_dict()})
            return self.inc.get(inc_id)
        self._emit(inc_id, "verification_failed", actor, role, v.detail, {"verification": v.as_dict()})
        attempts = sum(1 for e in self.inc.store.events(entity_id=inc_id, event_type="verification_failed"))
        self._move(inc_id, "PLANNING", actor, role, f"verification failed: {v.detail}")
        if attempts >= self.cfg.max_verify_attempts:
            return self.escalate(inc_id, actor, role,
                                 f"verification failed {attempts} times; stopping instead of looping")
        return self.inc.get(inc_id)

    # ---------------------------------------------------------------- escalate
    def escalate(self, inc_id: str, actor: str, role: str, reason: str):
        view = self.inc.get(inc_id)
        if view.status == Status.ESCALATED:
            return view
        if view.status == Status.ATTRIBUTED:
            self._move(inc_id, "PLANNING", actor, role, "escalating")
        # From NEEDS_REVIEW or DETECTED a human already owns the record: the
        # escalation and its evidence bundle are recorded, the status stays.
        att = view.attribution or {}
        bundle = {
            "reason": reason,
            "cause": att.get("cause"),
            "evidence_ids": {k: [e["id"] for e in v] for k, v in (att.get("evidence") or {}).items()},
            "ruled_out": att.get("ruled_out", []),
            "plan": view.plan,
            "guards": view.safety,
            "actions": view.actions,
            "verifications": view.verifications,
            "owner_team": next((s for s in (view.impact or {}).get("services", [])), None),
        }
        self._emit(inc_id, "incident_escalated", actor, role, reason, {"evidence_bundle": bundle})
        cur = self.inc.get(inc_id).status
        if cur in (Status.PLANNING, Status.AWAITING_APPROVAL, Status.EXECUTING, Status.VERIFYING):
            return self._move(inc_id, "ESCALATED", actor, role, reason)
        return self.inc.get(inc_id)

    # ---------------------------------------------------------------- timers
    def tick(self) -> list[str]:
        """Approval timeout: escalate, never auto-approve."""
        out = []
        now = self.inc.clock.now()
        for v in self.inc.list():
            if v.status != Status.AWAITING_APPROVAL or not v.approval_requested_at:
                continue
            pending = v.approval_step_fp and v.approval_step_fp not in v.approvals
            age = (now - v.approval_requested_at).total_seconds() / 60
            if pending and age >= self.cfg.approval_timeout_minutes:
                self.escalate(v.id, "platform", "pipeline",
                              f"approval timed out after {age:.0f} min (limit "
                              f"{self.cfg.approval_timeout_minutes:g}); never auto-approved")
                out.append(v.id)
        return out
