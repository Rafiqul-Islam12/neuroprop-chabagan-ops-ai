"""The agent loop (R15): bounded, observable, interruptible.

Every step records: the input digest, the reasoning summary, the tool and
arguments, the result digest, the guardrail decision, latency and tokens.
The agent never writes state itself: it calls typed tools, and write effects
go through the platform's services and its safety chain.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from core.agent.guards import OutputRejected
from core.agent.tools import ToolError, ToolRegistry


def digest(x: Any, n: int = 320) -> str:
    s = json.dumps(x, default=str, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


@dataclass
class Budgets:
    max_agent_steps: int = 12
    max_tool_calls: int = 30
    max_tokens: int = 60000
    max_wall_clock_seconds: float = 300
    max_identical_calls: int = 2

    @staticmethod
    def from_dict(d: dict) -> "Budgets":
        return Budgets(int(d.get("max_agent_steps", 12)), int(d.get("max_tool_calls", 30)),
                       int(d.get("max_tokens", 60000)), float(d.get("max_wall_clock_seconds", 300)),
                       int(d.get("max_identical_plans", 2)))


@dataclass
class RunResult:
    run_id: str
    adapter: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    output: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)
    hooks_start: list[dict[str, Any]] = field(default_factory=list)
    hooks_end: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


class AgentRunner:
    def __init__(self, reasoning, registry: ToolRegistry, budgets: Budgets,
                 emit: Callable[[str, str, dict], None], level: Callable[[], str],
                 kill_switch: Callable[[], bool], hooks=None, plan=None, reflect=None):
        self.r, self.reg, self.b, self.emit = reasoning, registry, budgets, emit
        self.level, self.kill = level, kill_switch
        self.hooks = hooks
        self.plan, self.reflect = plan, reflect

    def run(self, run_id: str, context: dict[str, Any]) -> RunResult:
        res = RunResult(run_id, getattr(self.r, "name", "?"))
        state = {"incident": context, "observations": [], "findings": {}, "done": [],
                 "tools": self.reg.catalogue(self.level())}
        self.state = state
        tokens = calls = rejections = 0
        seen: dict[str, int] = {}
        t_start = time.monotonic()
        self.emit("agent_run_started", f"{res.adapter} reasoning, autonomy {self.level()}",
                  {"run_id": run_id, "adapter": res.adapter, "level": self.level(),
                   "budgets": self.b.__dict__, "tools": [t["name"] for t in state["tools"]]})

        hctx: dict[str, Any] = {"incident": context.get("id"), "run_id": run_id}

        def fire(point: str, **kw) -> list[dict]:
            if not self.hooks:
                return []
            hctx.update(kw)
            return [v.as_dict() for v in self.hooks.fire(point, hctx) if v.verdict != "ok" or v.note]

        res.hooks_start = fire("run_start", level=self.level())
        if self.plan is not None:      # PLAN: competing hypotheses before the first tool
            p0 = {"n": 0, "run_id": run_id, "tool": "plan", "args": {}, "kind": "reason", "source": "agent",
                  "why": "write competing hypotheses before touching any tool", "guard": "pass", "latency_ms": 0,
                  "tokens": 0, "input_digest": "", "hooks": [],
                  "result": " | ".join(f"{h['id']}: {h['text']}" for h in self.plan),
                  "board": [dict(h, notes=list(h["notes"])) for h in self.plan]}
            res.steps.append(p0)
            self.emit("agent_step", f"0. plan: {len(self.plan)} hypotheses", p0)
        for n in range(1, self.b.max_agent_steps + 1):
            if self.kill():
                res.stop_reason = "kill switch: every incident is at L0; the agent stopped within one step"
                break
            if time.monotonic() - t_start > self.b.max_wall_clock_seconds:
                res.stop_reason = f"budget: wall clock {self.b.max_wall_clock_seconds:g} s"
                break
            if calls >= self.b.max_tool_calls:
                res.stop_reason = f"budget: {self.b.max_tool_calls} tool calls"
                break
            t0 = time.monotonic()
            pre_model = fire("pre_model", payload=json.dumps(state["observations"][-2:], default=str)[:4000])
            prop = self.r.next_step(state)
            tokens += int(prop.get("tokens", 0))
            if tokens > self.b.max_tokens:
                res.stop_reason = f"budget: {self.b.max_tokens} tokens"
                break
            tool, args = prop.get("tool"), prop.get("args") or {}
            step = {"n": n, "run_id": run_id, "tool": tool, "args": args, "why": prop.get("why", ""), "hooks": list(pre_model),
                    "source": prop.get("source", "?"), "model": prop.get("model"), "input_digest": digest(state["observations"][-2:], 200),
                    "tokens": int(prop.get("tokens", 0))}
            if tool == "finish":
                step.update({"guard": "pass", "result": "finished", "latency_ms": int((time.monotonic() - t0) * 1000)})
                res.steps.append(step)
                self.emit("agent_step", f"{n}. finish: {prop.get('why', '')}", step)
                res.stop_reason = "finished"
                break
            key = hashlib.sha1(f"{tool}|{json.dumps(args, sort_keys=True)}".encode()).hexdigest()
            seen[key] = seen.get(key, 0) + 1
            try:
                if seen[key] > 1:
                    raise ToolError("budget", f"{tool} with the same arguments was already called; loop detected")
                spec = self.reg.check(tool, args, self.level())
                pre = fire("pre_tool", tool=tool, kind=spec.kind, args=args, step=n, calls=calls,
                           max_calls=self.b.max_tool_calls, max_steps=self.b.max_agent_steps)
                step["hooks"] += pre
                blocked = next((h for h in pre if h["verdict"] == "block"), None)
                if blocked:
                    raise ToolError("hook", f"blocked by hook {blocked['hook']}: {blocked['note']}")
                calls += 1
                out = spec.fn(**args) if spec.fn else {}
                tokens += int(out.get("tokens", 0)) if isinstance(out, dict) else 0
                step.update({"guard": "pass", "kind": spec.kind, "result": digest(out),
                             "result_source": out.get("source") if isinstance(out, dict) else None,
                             "result_model": out.get("model") if isinstance(out, dict) else None})
                step["hooks"] += fire("post_tool", tool=tool, result=step["result"], guard="pass")
                if self.reflect is not None:   # REFLECT: update the hypothesis board from this result
                    step["reflect"] = self.reflect(tool, out)
                    step["board"] = [dict(h, notes=list(h["notes"])) for h in (self.plan or [])]
                state["findings"][tool] = out
                state["done"].append(tool)
                state["observations"].append({"tool": tool, "args": args, "result": digest(out, 600)})
                rejections = 0
            except (ToolError, OutputRejected) as err:
                rejections += 1
                step.update({"guard": err.guard, "result": f"rejected by the {err.guard} guardrail: {err.message}"})
                step["hooks"] = step.get("hooks", []) + fire("on_reject", tool=tool, guard=err.guard, reason=err.message)
                state["observations"].append({"tool": tool, "rejected": err.message})
                state["done"].append(f"rejected:{tool}")
            step["latency_ms"] = int((time.monotonic() - t0) * 1000)
            res.steps.append(step)
            self.emit("agent_step", f"{n}. {tool} - {step['guard']}", step)
            if rejections >= 3 or (step["guard"] == "budget" and seen[key] > self.b.max_identical_calls):
                res.stop_reason = "stopped: repeated rejected or identical calls; handing to a human"
                break
        else:
            res.stop_reason = f"budget: {self.b.max_agent_steps} steps"

        res.hooks_end = fire("run_end", stop_reason=res.stop_reason,
                             question=bool(state["findings"].get("ask_operator")))
        res.usage = {"steps": len(res.steps), "tool_calls": calls, "tokens": tokens,
                     "seconds": round(time.monotonic() - t_start, 2)}
        res.output = state["findings"].get("_final", {})
        return res
