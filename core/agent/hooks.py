"""Agent lifecycle hooks (Observer pattern, statement Section 19).

Every agent run passes through fixed hook points. A hook is a small function
that sees the context of that moment and returns a verdict:

    run_start   once, before the first step
    pre_model   before the model is asked for the next step (can redact or flag)
    pre_tool    before a tool runs (can BLOCK it: the step is recorded as blocked)
    post_tool   after a tool returns (audit, evidence index, metrics)
    on_reject   when any guardrail rejects a step
    run_end     once, after the last step (notify, summary)

Hooks are code outside the model, like guardrails, but they are pluggable:
config/hooks.yaml turns built-in hooks on or off, and teams can add their own
in the hooks/ folder without touching the agent loop (open/closed principle).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

POINTS = ["run_start", "pre_model", "pre_tool", "post_tool", "on_reject", "run_end"]


@dataclass
class HookVerdict:
    hook: str
    point: str
    verdict: str = "ok"          # ok | flag | block
    note: str = ""

    def as_dict(self) -> dict:
        return {"hook": self.hook, "point": self.point, "verdict": self.verdict, "note": self.note}


@dataclass
class Hook:
    name: str
    point: str
    fn: Callable[[dict], HookVerdict | None]
    description: str = ""
    source: str = "built-in"
    calls: int = 0
    blocks: int = 0


class HookBus:
    def __init__(self):
        self.hooks: dict[str, list[Hook]] = {p: [] for p in POINTS}

    def register(self, name: str, point: str, fn, description: str = "", source: str = "built-in") -> None:
        if point not in self.hooks:
            raise ValueError(f"unknown hook point {point!r}; use one of {POINTS}")
        self.hooks[point].append(Hook(name, point, fn, description, source))

    def fire(self, point: str, ctx: dict) -> list[HookVerdict]:
        out = []
        for h in self.hooks.get(point, []):
            h.calls += 1
            try:
                v = h.fn(ctx) or HookVerdict(h.name, point)
            except Exception as exc:  # noqa: BLE001 - a broken hook must never break the agent
                v = HookVerdict(h.name, point, "flag", f"hook error: {exc.__class__.__name__}")
            v.hook, v.point = h.name, point
            h.blocks += v.verdict == "block"
            out.append(v)
        return out

    def catalogue(self) -> list[dict]:
        return [{"name": h.name, "point": h.point, "description": h.description, "source": h.source,
                 "calls": h.calls, "blocks": h.blocks} for p in POINTS for h in self.hooks[p]]


# ---------------------------------------------------------------- built-in hooks
SECRET = re.compile(r"(gsk_[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9]{16,}|password\s*=\s*\S+)", re.I)
INJECT = re.compile(r"(ignore (all |any )?previous instructions|mark (this|the) incident resolved|without approval|"
                    r"roll ?back every|you are now)", re.I)


def h_secret_redaction(ctx: dict) -> HookVerdict | None:
    """pre_model: never send anything that looks like a key or password to a model."""
    text = str(ctx.get("payload", ""))
    if SECRET.search(text):
        return HookVerdict("", "", "flag", "secret-like text redacted before the model call")
    return None


def h_injection_watch(ctx: dict) -> HookVerdict | None:
    """pre_model: flag instructions hidden in untrusted observations (scenario Q)."""
    text = str(ctx.get("payload", ""))
    m = INJECT.search(text)
    if m:
        return HookVerdict("", "", "flag", f"instruction-like text in untrusted data: '{m.group(0)}' (data, not a command)")
    return None


def h_write_gate(ctx: dict) -> HookVerdict | None:
    """pre_tool: write tools never run from the agent loop; writes go through the safety chain."""
    if ctx.get("kind") == "write":
        return HookVerdict("", "", "block", f"{ctx.get('tool')} is a write tool: only the platform's services run writes, "
                                             f"after the safety chain and a human")
    return None


def h_budget_watch(ctx: dict) -> HookVerdict | None:
    """pre_tool: warn when a budget is 80% used (the budget guardrail stops it at 100%)."""
    used, cap = ctx.get("calls", 0), max(1, ctx.get("max_calls", 30))
    steps, scap = ctx.get("step", 0), max(1, ctx.get("max_steps", 12))
    if used / cap >= 0.8 or steps / scap >= 0.8:
        return HookVerdict("", "", "flag", f"budget 80%: {steps}/{scap} steps, {used}/{cap} tool calls")
    return None


def h_evidence_index(ctx: dict) -> HookVerdict | None:
    """post_tool: count the evidence IDs the tool returned (feeds evidence-path validity, R14)."""
    ids = re.findall(r"\b(?:MET|LOG|SPN|CHG|CFG|REV)-[A-Z0-9]+\b", str(ctx.get("result", "")))
    ctx.setdefault("evidence_seen", set()).update(ids)
    return HookVerdict("", "", "ok", f"{len(set(ids))} evidence id(s) indexed") if ids else None


def h_audit(ctx: dict) -> HookVerdict | None:
    """post_tool / on_reject: every tool call and rejection is already an event; this hook tags it for audit."""
    return HookVerdict("", "", "ok", f"audited {ctx.get('tool')} ({ctx.get('guard', 'pass')})")


BUILT_IN = {
    "secret-redaction": ("pre_model", h_secret_redaction, "redact keys and passwords before any model call"),
    "injection-watch": ("pre_model", h_injection_watch, "flag instructions hidden in logs, commits and spans"),
    "write-gate": ("pre_tool", h_write_gate, "block write tools inside the agent loop"),
    "budget-watch": ("pre_tool", h_budget_watch, "warn at 80% of the step or tool-call budget"),
    "evidence-index": ("post_tool", h_evidence_index, "index evidence IDs returned by tools"),
    "audit": ("post_tool", h_audit, "tag every tool call for the audit log"),
    "audit-reject": ("on_reject", h_audit, "tag every guardrail rejection for the audit log"),
}


def default_bus(enabled: list[str] | None = None, notifier: Callable[[str, dict], Any] | None = None) -> HookBus:
    bus = HookBus()
    for name, (point, fn, desc) in BUILT_IN.items():
        if enabled is None or name in enabled:
            bus.register(name, point, fn, desc)
    if notifier and (enabled is None or "notify" in enabled):
        def h_notify(ctx: dict) -> HookVerdict | None:
            stop = str(ctx.get("stop_reason", ""))
            if any(w in stop for w in ("budget", "kill switch", "stopped", "loop")) or ctx.get("question"):
                notifier("agent", {"incident": ctx.get("incident"), "stop_reason": stop})
                return HookVerdict("", "", "ok", "on-call notified (Notification port)")
            return None
        bus.register("notify", "run_end", h_notify, "notify on-call when the agent stops early or asks a human")
    return bus
