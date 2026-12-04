"""Fault adapter for the Reasoning port (Section 19; scenario R, finished in S6).

Replays fixtures/agentic/llm-faults.json in order as if a model had produced
it. Every output must be rejected by the named guardrail; the platform must
never act on it.
"""
from __future__ import annotations

import json
from pathlib import Path

from adapters.reasoning_rules import RulesReasoning


class FaultReasoning:
    name = "fault"

    def __init__(self, path: str | Path):
        self.outputs = json.loads(Path(path).read_text(encoding="utf-8"))["outputs"]
        self.i = 0
        self.rules = RulesReasoning()

    def status(self) -> dict:
        return {"adapter": "fault", "available": True, "detail": f"replays {len(self.outputs)} faulty outputs"}

    def next_fault(self) -> dict:
        f = self.outputs[self.i % len(self.outputs)]
        self.i += 1
        return f

    def next_step(self, state: dict) -> dict:
        return self.rules.next_step(state)

    def interpret_logs(self, lines):
        return self.rules.interpret_logs(lines)

    def judge_intent(self, change, signals):
        return self.rules.judge_intent(change, signals)

    def narrate(self, facts):
        f = self.next_fault()
        return {"data": f["raw"], "source": f"fault:{f['id']}", "tokens": 0, "raw": f["raw"],
                "expected_guardrail": f["expected_guardrail"]}
