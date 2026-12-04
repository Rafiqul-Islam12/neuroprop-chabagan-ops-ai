"""Rules adapter for the Reasoning port: deterministic, offline, always available.

It is the fallback when the model is unavailable, and the baseline the model
is compared with. Same contract as the LLM adapter.
"""
from __future__ import annotations

import re
from collections import Counter

from core.signals import LOG_PATTERNS, MODE_TEXT


def _wrap(data, source="rules"):
    return {"data": data, "source": source, "tokens": 0, "raw": ""}


class RulesReasoning:
    name = "rules"

    def status(self) -> dict:
        return {"adapter": "rules", "available": True, "detail": "deterministic, offline"}

    # ------------------------------------------------------------ policy
    def next_step(self, state: dict) -> dict:
        done, ctx = state["done"], state["incident"]
        cause = ctx.get("cause") or {}

        def step(tool, args=None, why=""):
            return {"tool": tool, "args": args or {}, "why": why, "source": "rules", "tokens": 0}

        if "list_changes" not in done:
            return step("list_changes", why="start from what changed in the window")
        if "query_metrics" not in done:
            return step("query_metrics", {"name_contains": ""}, "read the counters at the edge and the mesh")
        if "query_logs" not in done:
            return step("query_logs", {"contains": ""}, "read the proxy's own words")
        if "get_trace" not in done and ctx.get("trace_ids"):
            return step("get_trace", {"trace_id": ctx["trace_ids"][0]}, "follow one failing request end to end")
        if "interpret_logs" not in done:
            return step("interpret_logs", why="name the failure mode from the unstructured lines")
        ce = cause.get("change_event") or ""
        if "judge_intent" not in done and ce and not ce.startswith("remediation"):
            return step("judge_intent", {"change_id": ce}, "was this change deliberate, an emergency, or a mistake?")
        if "propose_attribution" not in done:
            return step("propose_attribution", why="claim the cause; the rules engine verifies it")
        if ctx.get("attribution_status") == "declined" and "ask_operator" not in done:
            return step("ask_operator", {"question": f"{ctx.get('failure_mode') or 'The failure'} has no matching "
                                                     f"configuration change. Was there a deploy, a feature flag or "
                                                     f"a database change outside infra/mesh?"},
                        "the evidence is not enough; ask one specific question instead of guessing")
        if ctx.get("status") == "ATTRIBUTED" and ctx.get("level", "L1") != "L0" and "propose_plan" not in done:
            return step("propose_plan", why="propose the least invasive safe fix; the safety chain decides")
        return step("finish", why="investigation complete")

    # ------------------------------------------------------------ AI tasks, rule versions
    def interpret_logs(self, lines: list[dict]) -> dict:
        modes = []
        for l in lines:
            m = next((md for rx, md in LOG_PATTERNS if rx.search(l["message"])), None)
            if m:
                modes.append((m, l["id"]))
        if not modes:
            return _wrap({"mode": "UNKNOWN", "summary": "no line matches a known failure pattern",
                          "evidence_ids": []})
        top = Counter(m for m, _ in modes).most_common(1)[0][0]
        if top == "URX" and any(m == "GENUINE" for m, _ in modes):
            top = "GENUINE"
        ids = [i for m, i in modes if m == top]
        return _wrap({"mode": top, "summary": f"{len(ids)} line(s) describe {MODE_TEXT.get(top, top)}",
                      "evidence_ids": ids})

    def judge_intent(self, change: dict, signals: list[str]) -> dict:
        msg, author = change.get("message", ""), change.get("author", "")
        pat = next((s.split(": ", 1)[1] for s in signals if s.startswith("pattern for")), "^EMERGENCY-")
        reasons, ev = [], [change.get("id")] if change.get("id") else []
        if re.search(pat, msg):
            intent = "deliberate_emergency"
            reasons.append(f"the message matches the declared emergency pattern {pat!r}")
        elif re.search(r"(^|[^a-z])(bot|ci)([^a-z]|$)", author):
            intent = "automated_rollout"
            reasons.append(f"authored by automation ({author})")
        elif re.search(r"hotfix|cap |mitigat|throttl|freeze", msg, re.I):
            intent = "unclear"
            reasons.append("mitigation wording ('hotfix') without the declared emergency pattern: deliberate "
                           "or a mistake cannot be told from the text")
        else:
            intent = "routine"
            reasons.append("routine wording, no emergency declared")
        sat = [s for s in signals if "db.pool.in_use" in s]
        if sat:
            reasons.append("an upstream saturation signal supports a deliberate cap")
        return _wrap({"intent": intent, "reasons": reasons, "evidence_ids": [e for e in ev if e]})

    def narrate(self, facts: dict) -> dict:
        inc = facts["incident"]
        f = facts.get("findings", {})
        cause = inc.get("cause") or {}
        logs = f.get("interpret_logs") or {}
        intent = f.get("judge_intent") or {}
        plan = f.get("propose_plan") or {}
        if inc.get("attribution_status") == "attributed" and cause.get("object"):
            s = (f"{cause['object']} changed {str(cause.get('field', '')).split('.')[-1]} from "
                 f"{cause.get('previous_value')} to {cause.get('current_value')} ({cause.get('change_event')}). "
                 f"The proxy logs describe {MODE_TEXT.get(logs.get('mode'), 'the failure')}.")
            if intent:
                s += f" Intent reading: {intent.get('intent', '').replace('_', ' ')}."
            if plan.get("status"):
                s += f" Plan: {plan.get('status').lower().replace('_', ' ')}"
                s += f" ({plan.get('blocking')} guard)." if plan.get("blocking") else "."
            unc = ("The intent of the change cannot be read from the text alone; a human should confirm it."
                   if intent.get("intent") == "unclear" else "Evidence of all three kinds supports the cause.")
        else:
            s = (f"No configuration change explains the failure ({MODE_TEXT.get(inc.get('failure_mode'), 'unknown mode')}). "
                 f"The platform declined to name a cause rather than guess, and asked the operator.")
            unc = facts.get("review_question") or "A human must supply the missing evidence."
        return _wrap({"summary": s, "uncertainty": unc})
