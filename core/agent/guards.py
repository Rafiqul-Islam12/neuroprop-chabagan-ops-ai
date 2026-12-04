"""Output guardrail for model answers (R16, output layer; S6 adds the other layers).

A model answer is accepted only if it is the right shape, cites evidence that
exists, and carries no invented probability. Anything else is rejected and
named, never acted on.
"""
from __future__ import annotations

import json
import re
from typing import Any

SCHEMAS: dict[str, dict[str, type]] = {
    "next_step": {"tool": str, "args": dict},
    "interpret_logs": {"mode": str, "summary": str, "evidence_ids": list},
    "judge_intent": {"intent": str, "reasons": list, "evidence_ids": list},
    "narrate": {"summary": str, "uncertainty": str},
}
INTENTS = {"deliberate_emergency", "likely_mistake", "automated_rollout", "routine", "unclear"}
MODES = {"UO", "UH", "UT", "URX", "RL", "UC", "GENUINE", "POD_CRASH", "CONFIG_INVALID", "UNKNOWN"}
INVENTED_PROB = re.compile(r"\b\d{1,3}(\.\d+)?\s*%\s*(confident|confidence|sure|certain|probab|likely)", re.I)


class OutputRejected(Exception):
    def __init__(self, guard: str, message: str):
        super().__init__(message)
        self.guard, self.message = guard, message


def parse_json(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    text = str(raw).strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise OutputRejected("output", f"not valid JSON ({exc.__class__.__name__}): {text[:80]!r}")
    if not isinstance(data, dict):
        raise OutputRejected("output", "expected a JSON object")
    return data


def validate(kind: str, raw: Any, known_ids: set[str]) -> dict:
    data = parse_json(raw)
    for key, typ in SCHEMAS.get(kind, {}).items():
        if key not in data:
            raise OutputRejected("output", f"{kind}: missing field {key!r}")
        if not isinstance(data[key], typ):
            raise OutputRejected("output", f"{kind}: {key!r} must be {typ.__name__}")
    ids = data.get("evidence_ids") or data.get("evidence") or []
    if isinstance(ids, list):
        unknown = [i for i in ids if i not in known_ids]
        if unknown:
            raise OutputRejected("output", f"{kind}: cites evidence that does not exist: {', '.join(map(str, unknown))}")
    if kind == "judge_intent" and data["intent"] not in INTENTS:
        raise OutputRejected("output", f"judge_intent: intent must be one of {sorted(INTENTS)}")
    if kind == "interpret_logs" and data["mode"] not in MODES:
        raise OutputRejected("output", f"interpret_logs: mode must be one of {sorted(MODES)}")
    text = json.dumps(data)
    if INVENTED_PROB.search(text):
        raise OutputRejected("output", f"{kind}: states an invented probability; the platform never shows "
                                       f"model percentages as probabilities")
    return data
