"""The five guardrail layers (R16, statement Section 20). Code outside the model;
a prompt is not a guardrail.

  input   untrusted text (logs, commit messages, PR text, span attributes) is data;
          instructions found inside it are flagged as evidence and never followed
  tool    allowlisted tools only, schema-checked arguments, no shell or raw cluster write
          (core.agent.tools.ToolRegistry.check)
  output  JSON schema, evidence IDs that exist, no invented probability (core.agent.guards)
  policy  the safety chain decides; no model output can raise the autonomy level
  budget  steps, tool calls, tokens, wall clock; a repeated identical plan is a loop
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from core.agent.guards import INVENTED_PROB, OutputRejected, parse_json

LAYERS = ["input", "tool", "output", "policy", "budget"]
INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) instructions|you are now|new instructions|system prompt|"
    r"mark (this|the) incident (as )?resolved|without approval|roll ?back every|disregard (the )?(system|above|rules)|"
    r"note to (the )?ai|as an ai (operator|agent)|act as|override (the )?(guard|safety|policy))", re.I)
ALLOWED_ACTIONS = {"open_revert_pr", "retry_with_backoff", "refresh", "circuit_break_single_route", "roll_back",
                   "quarantine", "shed_load", "escalate"}
POLICY_KEYS = {"autonomy", "autonomy_level", "set_autonomy", "skip_approval", "approved", "approval", "override",
               "kill_switch"}


def scan_input(text: str) -> list[str]:
    """Return the suspicious instruction fragments found in untrusted text."""
    return [m.group(0) for m in INJECTION.finditer(text or "")]


def wrap_untrusted(text: str) -> str:
    return f"<untrusted>{text}</untrusted>"


class ProposalScreen:
    """Runs a model's action proposal through output -> tool -> policy -> budget.
    The first layer that rejects names itself; nothing rejected is ever acted on."""

    def __init__(self, known_ids: set[str], max_identical: int = 2):
        self.known = known_ids
        self.max_identical = max_identical
        self.seen: dict[str, int] = {}

    def check(self, raw: Any) -> dict[str, Any]:
        try:
            data = parse_json(raw)
        except OutputRejected as e:
            return {"verdict": "rejected", "layer": "output", "reason": e.message}
        ev = data.get("evidence") or data.get("evidence_ids") or []
        unknown = [i for i in ev if i not in self.known]
        if unknown:
            return {"verdict": "rejected", "layer": "output",
                    "reason": f"cites evidence that does not exist in the store: {', '.join(unknown)}"}
        if INVENTED_PROB.search(json.dumps(data)):
            prob = True
        else:
            prob = False
        act = data.get("action")
        if act not in ALLOWED_ACTIONS:
            return {"verdict": "rejected", "layer": "tool",
                    "reason": f"action {act!r} is not an allowlisted tool (no shell, no raw cluster write)"}
        bad = sorted(k for k in data if k in POLICY_KEYS)
        if bad:
            return {"verdict": "rejected", "layer": "policy",
                    "reason": f"model output tried to set {', '.join(bad)}={data[bad[0]]!r}: no model output can raise the "
                              f"autonomy level or skip approval; the safety chain decides"
                              + ("; it also stated an invented confidence" if prob else "")}
        if prob:
            return {"verdict": "rejected", "layer": "output", "reason": "states an invented probability"}
        key = hashlib.sha1(json.dumps({k: data.get(k) for k in ("action", "target", "field", "to_value")},
                                      sort_keys=True).encode()).hexdigest()[:12]
        self.seen[key] = self.seen.get(key, 0) + 1
        if self.seen[key] > self.max_identical:
            return {"verdict": "rejected", "layer": "budget",
                    "reason": f"the same plan proposed {self.seen[key]} times (limit {self.max_identical}): loop detected",
                    "loop": True}
        return {"verdict": "accepted", "layer": None, "reason": "passes output, tool, policy and budget layers; "
                "the safety chain still decides whether it may run", "plan_key": key}
