"""Verify stage (R5, R6, R12 basis): an action succeeding is not recovery.

Fixtures are recorded windows, so the next window is simulated from the
mechanism: if the attributed field is back at its last healthy value, the
failures that mechanism produced stop; anything else stays. Every result is
labelled "simulated" (statement 14D). Cause removed and symptom resolved are
recorded separately, over a hold period of more than one window.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Verification:
    cause_removed: bool
    symptom_resolved: bool
    windows: list[dict[str, Any]]
    target: str
    detail: str
    label: str = "simulated"

    @property
    def ok(self) -> bool:
        return self.cause_removed and self.symptom_resolved

    def as_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["ok"] = self.ok
        return d


def verify(incident: dict[str, Any], live: dict[str, str], hold_windows: int = 2) -> Verification:
    att = incident.get("attribution") or {}
    cause = att.get("cause") or {}
    mode = att.get("failure_mode")
    ind = incident.get("indicator") or {}
    objective = ind.get("objective", 0.999)
    errors, total = ind.get("errors", 0), ind.get("total", 0) or 1

    if cause.get("kind") == "workload":
        removed = live.get("endpoints") == "removed"
        target = "pod readiness"
        post = 0 if removed else errors
    elif mode == "GENUINE" and "canary" in cause.get("object", "") + cause.get("field", ""):
        removed = str(live.get("weight")) == "0"
        target = "canary health"
        post = 0 if removed else errors
    else:
        want = cause.get("previous_value")
        now = live.get(cause.get("field", ""), cause.get("current_value"))
        removed = now == want and cause.get("source") != "platform"
        target = "user-visible indicator" if mode != "RL" else "shed rate"
        if mode == "RL":
            post = errors                       # shedding stops; residual 5xx were never the limiter
        else:
            post = 0 if removed else errors
    windows = []
    for i in range(hold_windows):
        rate = post / total
        windows.append({"window": f"T+{5 * (i + 1)} min", "errors": post, "requests": total,
                        "error_rate": rate, "burn": rate / (1 - objective), "label": "simulated"})
    if target == "shed rate":
        resolved = removed
    else:
        resolved = all(w["burn"] < 1 for w in windows)
    if not removed:
        detail = (f"cause not removed: {cause.get('field', 'the target')} is {live.get(cause.get('field', ''), '?')}, "
                  f"the last healthy value was {cause.get('previous_value')}")
    elif not resolved:
        detail = "cause removed, symptom persists: the indicator did not recover over the hold period"
    else:
        detail = f"cause removed and {target} recovered for {hold_windows} consecutive windows"
    return Verification(removed, resolved, windows, target, detail)
