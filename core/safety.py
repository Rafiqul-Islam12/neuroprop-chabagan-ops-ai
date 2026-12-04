"""Decide stage, part 2: the safety chain (R4, R5; Chain of Responsibility, Section 19).

human-recency -> emergency -> self-heal -> sync window -> idempotency -> blast radius
-> autonomy -> approval

Each guard returns pass, needs approval, or refuse, with its name and the
reason. The model (S6) can never override a guard: guards are plain code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

LEVELS = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}


@dataclass
class GuardResult:
    guard: str
    verdict: str          # pass | approval | refuse
    reason: str
    code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class SafetyContext:
    step: dict[str, Any]
    ownership: dict[str, Any] | None
    controllers: list[dict[str, Any]]
    cause: dict[str, Any] | None
    autonomy: dict[str, Any]
    hold_minutes: float = 30
    approved_by: str | None = None
    actions_last_hour: int = 0
    sync_window_open: bool = True


@dataclass
class SafetyDecision:
    results: list[GuardResult]
    decision: str = ""                # auto | needs_approval | approved | refused
    blocking: GuardResult | None = None
    approver_roles: list[str] = field(default_factory=lambda: ["sre", "platform"])

    def as_dict(self) -> dict[str, Any]:
        return {"decision": self.decision, "results": [r.as_dict() for r in self.results],
                "blocking": self.blocking.as_dict() if self.blocking else None,
                "approver_roles": self.approver_roles}


def _changes_cluster(step) -> bool:
    return step["rung"] in ("roll_back", "circuit_break_single_route", "quarantine") and bool(step.get("target"))


def g_human_recency(c: SafetyContext) -> GuardResult:
    o = c.ownership
    if _changes_cluster(c.step) and o and o.get("is_human") and o.get("age_minutes", 1e9) <= c.hold_minutes \
            and c.cause and c.step.get("target") == c.cause.get("object"):
        return GuardResult("human-recency", "approval",
                           f"{o['author']} changed this object {o['age_minutes']:g} minutes ago "
                           f"(hold window {c.hold_minutes:g} min): never auto-reverted", "RECENT_HUMAN_CHANGE")
    return GuardResult("human-recency", "pass", "no identified human changed the target within the hold window")


def g_emergency(c: SafetyContext) -> GuardResult:
    o = c.ownership
    if _changes_cluster(c.step) and o and o.get("declared_emergency"):
        return GuardResult("emergency", "approval",
                           "the change is a declared emergency mitigation: a human owns reverting it",
                           "RECENT_HUMAN_CHANGE")
    return GuardResult("emergency", "pass", "no declared emergency on the target")


def g_self_heal(c: SafetyContext) -> GuardResult:
    if not _changes_cluster(c.step):
        return GuardResult("self-heal", "pass", "the action does not change cluster state")
    path = (c.cause or {}).get("repository") or "infra/mesh"
    for ctl in c.controllers:
        if ctl.get("self_heal") and (ctl.get("path") in (None, path) or path.startswith(ctl.get("path", ""))):
            secs = ctl.get("revert_within_seconds", 30)
            return GuardResult(
                "self-heal", "refuse",
                f"{ctl.get('name')} (app {ctl.get('app')}) owns {ctl.get('path')} with self-heal on: an "
                f"out-of-band change would be reverted within {secs} s while Git still holds the bad value, "
                f"so the error rate would flap. Fix it in Git instead (revert PR).", "CONTROLLER_CONFLICT")
    return GuardResult("self-heal", "pass", "no self-healing controller owns the target")


def g_sync_window(c: SafetyContext) -> GuardResult:
    if not c.sync_window_open and _changes_cluster(c.step):
        return GuardResult("sync-window", "refuse", "the GitOps sync window is closed; hold until it opens",
                           "SYNC_WINDOW_CLOSED")
    return GuardResult("sync-window", "pass", "no sync window blocks the change")


def g_idempotency(c: SafetyContext) -> GuardResult:
    idem, rev = c.step["idempotency"], c.step["reversible"]
    if idem == "irreversible" or not rev:
        return GuardResult("idempotency", "approval", "irreversible action: a human must approve it")
    if idem != "idempotent":
        return GuardResult("idempotency", "approval", "not idempotent: a replay could apply it twice")
    return GuardResult("idempotency", "pass", "idempotent and reversible: safe to replay, can be undone")


def g_blast_radius(c: SafetyContext) -> GuardResult:
    b = c.step["blast_radius"]
    narrow = any(k in b for k in ("canary", "one route", "one replica", "caller only", "none"))
    if _changes_cluster(c.step) and not narrow:
        return GuardResult("blast-radius", "approval", f"affects {b}: wider than one route or replica")
    return GuardResult("blast-radius", "pass", f"blast radius {b}")


def g_autonomy(c: SafetyContext) -> GuardResult:
    a = c.autonomy
    if a.get("kill_switch"):
        return GuardResult("autonomy", "refuse", "kill switch is on: every incident is at L0 (observe only)",
                           "KILL_SWITCH")
    max_h = a.get("max_actions_per_hour", 3)
    if c.actions_last_hour >= max_h:
        return GuardResult("autonomy", "approval", f"{c.actions_last_hour} actions in the last hour "
                                                   f"(budget {max_h}): a human must approve more")
    ceiling = c.step.get("autonomy", "L1")
    chosen = a.get("default", "L3")
    eff = min(LEVELS.get(ceiling, 1), LEVELS.get(chosen, 1))
    lvl = next(k for k, v in LEVELS.items() if v == eff)
    if eff >= 3:
        return GuardResult("autonomy", "pass", f"{c.step['rung']} is allowed at {lvl} (act within guardrails)")
    why = (f"the operator's level is {chosen}; raise it to {ceiling} to let this action run" if LEVELS.get(chosen, 1) < LEVELS.get(ceiling, 1)
           else f"{c.step['rung']} is capped at {ceiling}")
    return GuardResult("autonomy", "approval", f"held at {lvl}: {why} "
                                               f"({'suggest only' if lvl == 'L1' else 'act with approval'})")


def evaluate(c: SafetyContext) -> SafetyDecision:
    if c.step["rung"] == "escalate":
        return SafetyDecision([GuardResult("escalate", "pass", "handing ownership to a human is always safe")],
                              "auto")
    results = [g(c) for g in (g_human_recency, g_emergency, g_self_heal, g_sync_window, g_idempotency,
                              g_blast_radius, g_autonomy)]
    refused = next((r for r in results if r.verdict == "refuse"), None)
    needs = next((r for r in results if r.verdict == "approval"), None)
    if refused:
        results.append(GuardResult("approval", "refuse", "not reached: an earlier guard refused"))
        return SafetyDecision(results, "refused", refused)
    if needs:
        if c.approved_by:
            results.append(GuardResult("approval", "pass", f"approved by {c.approved_by} for exactly this "
                                                           f"action and arguments"))
            return SafetyDecision(results, "approved", None)
        results.append(GuardResult("approval", "approval", "a human approver (sre or platform) must approve "
                                                            "this exact action", "APPROVAL_REQUIRED"))
        return SafetyDecision(results, "needs_approval", needs)
    results.append(GuardResult("approval", "pass", "no guard asked for approval: allowed at L3"))
    return SafetyDecision(results, "auto", None)
