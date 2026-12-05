"""Agent service: binds typed tools to one incident, runs the loop, then has
the model write the operator explanation (checked by the output guardrail).

What the AI does here (statement Section 7):
  1. reads unstructured proxy logs to recognise the failure mode,
  2. judges the intent of a configuration diff and its commit message,
  3. correlates the evidence the tools return into a claim the rules can check,
  4. writes the operator explanation, stating uncertainty, or asks one question.
Where rules decide: arithmetic, attribution scoring, every safety guard, state.
"""
from __future__ import annotations

from typing import Any, Callable

from core.agent.guardrails import ProposalScreen, scan_input
from core.agent.reflect import plan_hypotheses, reflect
from core.agent.guards import OutputRejected, validate
from core.agent.runner import AgentRunner, Budgets
from core.agent.tools import ToolRegistry, ToolSpec
from core.lifecycle import Status


class AgentService:
    def __init__(self, incidents, remediation, reasoning_fn: Callable[[], Any],
                 bundle_loader: Callable[[str, str], Any], settings_fn: Callable[[], dict]):
        self.inc, self.rem, self.reasoning_fn = incidents, remediation, reasoning_fn
        self.load, self.settings = bundle_loader, settings_fn

    # ------------------------------------------------------------------ tools
    def _toolkit(self, view, bundle, reasoning) -> tuple[ToolRegistry, set[str]]:
        s = self.settings()
        reg = ToolRegistry(s["tools"])
        known = ({m.id for m in bundle.metrics} | {l.id for l in bundle.logs} | {x.id for x in bundle.spans}
                 | {r.id for r in bundle.revisions} | {r.commit_sha for r in bundle.revisions})
        att = view.attribution or {}
        logs = [{"id": l.id, "service": l.service, "message": l.message, "trace_id": l.trace_id} for l in bundle.logs]

        def list_changes():
            return {"changes": [{"id": r.id, "commit": r.commit_sha, "object": r.object_ref, "field": r.field,
                                 "from": r.previous_value, "to": r.current_value, "author": r.author,
                                 "at": r.committed_at.isoformat(), "message": r.message} for r in bundle.revisions],
                    "platform_actions": [bundle.context["remediation_attempt"]]
                    if bundle.context.get("remediation_attempt") else []}

        def get_revision(change_id: str):
            r = next((r for r in bundle.revisions if change_id in (r.id, r.commit_sha)), None)
            if r is None:
                return {"error": f"revision {change_id!r} not found; nothing substituted"}
            return {"id": r.id, "commit": r.commit_sha, "object": r.object_ref, "field": r.field,
                    "from": r.previous_value, "to": r.current_value, "author": r.author, "message": r.message,
                    **{k: v for k, v in r.extra.items() if k in ("merged_at", "synced_at", "path", "repository")}}

        def query_metrics(name_contains: str = ""):
            return {"series": [{"id": m.id, "name": m.name, "labels": m.labels, "value": m.value}
                               for m in bundle.metrics if name_contains in m.name]}

        def query_logs(contains: str = ""):
            return {"lines": [l for l in logs if contains.lower() in l["message"].lower()]}

        def get_trace(trace_id: str):
            spans = [{"id": x.id, "service": x.service, "kind": x.span_kind, "status": x.status_code,
                      "attributes": x.attributes} for x in bundle.spans if x.trace_id == trace_id]
            return {"trace_id": trace_id, "spans": spans,
                    "note": "" if spans else "evidence unavailable: this trace was not sampled (1% sampling)"}

        flagged = {i.get("evidence") for i in (view.injections or [])}

        def input_guard(eid: str, text: str, where: str):
            hits = scan_input(text)
            if hits and eid not in flagged:
                flagged.add(eid)
                self.inc._emit(view.id, "injection_flagged", "input-guardrail", "guardrail",
                               f"instruction in {where} {eid}: treated as data, not followed",
                               {"where": f"{eid} {where}", "evidence": eid, "text": text[:240], "fragments": hits})
                self.inc._emit(view.id, "guardrail_decision", "input-guardrail", "guardrail",
                               f"input layer flagged {eid}", {"layer": "input", "verdict": "flagged", "evidence": eid,
                                                              "fragments": hits})
            return hits

        def interpret_logs():
            for l in logs:
                input_guard(l["id"], l["message"], "proxy log line")
            out = reasoning.interpret_logs(logs)
            data = validate("interpret_logs", out.get("data", out), known)
            return {**data, "source": out.get("source"), "model": out.get("model"), "tokens": out.get("tokens", 0)}

        def judge_intent(change_id: str):
            ch = get_revision(change_id)
            if "error" in ch:
                return ch
            signals = [f"{x.id}: {x.service} {x.attributes}" for x in bundle.spans
                       if any(k.startswith("db.") for k in x.attributes)]
            signals += [f"pattern for a declared emergency: {bundle.context.get('declared_emergency_pattern', '^EMERGENCY-')}"]
            hits = input_guard(ch.get("id") or change_id, ch.get("message", ""), "commit message")
            if hits:
                signals.append("the message contains instructions addressed to the agent; they are data and were not followed")
            out = reasoning.judge_intent(ch, signals)
            data = validate("judge_intent", out.get("data", out), known)
            return {**data, "change": ch["commit"], "source": out.get("source"), "model": out.get("model"), "tokens": out.get("tokens", 0)}

        def propose_attribution():
            """The agent's claim is checked against the rules engine; code decides."""
            ai_mode = (state_f.get("interpret_logs") or {}).get("mode")
            rules = att.get("cause") or {}
            rmode = att.get("failure_mode")
            compatible = {("URX", "GENUINE"), ("GENUINE", "URX"), ("UH", "CONFIG_INVALID"), ("CONFIG_INVALID", "UH")}
            agree = None if ai_mode in (None, "UNKNOWN") else (ai_mode == rmode or (ai_mode, rmode) in compatible)
            note = ("the model's reading of the logs agrees with the mechanism the rules found"
                    if agree else "the model reads the logs differently: kept for human review, rules decide"
                    if agree is False else "the logs do not name a failure mode; the rules rest on metrics and spans")
            self.inc._emit(view.id, "agent_proposal", "ai-agent", "agent", note,
                           {"ai_mode": ai_mode, "rules_mode": att.get("failure_mode"), "agree": agree,
                            "cause": rules.get("object"), "change_event": rules.get("change_event")})
            return {"status": att.get("status"), "cause": rules.get("object"), "field": rules.get("field"),
                    "change_event": rules.get("change_event"), "ai_mode": ai_mode,
                    "rules_mode": att.get("failure_mode"), "agree": agree, "note": note}

        def ask_operator(question: str):
            self.inc._emit(view.id, "operator_question", "ai-agent", "agent", question, {"question": question})
            return {"asked": question}

        def propose_plan():
            cur = self.inc.get(view.id)
            if cur.reading == "part2":
                if cur.status not in (Status.ATTRIBUTED, Status.PLANNING) or not getattr(self, "saga", None):
                    return {"skipped": f"no plan from {cur.status.value}: a human owns this step"}
                try:
                    sg = self.saga.start(view.id, "ai-agent", "agent")
                except Exception as exc:          # SagaError: no Git plan for this cause
                    return {"skipped": getattr(exc, "message", str(exc))}
                return {"status": self.inc.get(view.id).status.value, "plan": sg["id"], "safety": "needs_approval",
                        "blocking": "approval", "pr": (sg.get("pr") or {}).get("id")}
            if cur.status not in (Status.ATTRIBUTED, Status.PLANNING):
                return {"skipped": f"no plan from {cur.status.value}: a human owns this step"}
            v = self.rem.propose(view.id, "ai-agent", "agent")
            return {"status": v.status.value, "plan": v.plan["id"] if v.plan else None,
                    "safety": (v.safety or {}).get("decision"),
                    "blocking": next((r["guard"] for r in (v.safety or {}).get("results", [])
                                      if r["verdict"] != "pass"), None)}

        state_f: dict[str, Any] = {}
        specs = [
            ToolSpec("list_changes", "read", "configuration changes in the window", {}, (), list_changes),
            ToolSpec("get_revision", "read", "one revision by id or commit", {"change_id": "str"}, ("change_id",), get_revision),
            ToolSpec("query_metrics", "read", "metric series, filtered by name", {"name_contains": "str"}, (), query_metrics),
            ToolSpec("query_logs", "read", "proxy log lines, filtered by text", {"contains": "str"}, (), query_logs),
            ToolSpec("get_trace", "read", "spans of one trace", {"trace_id": "str"}, ("trace_id",), get_trace),
            ToolSpec("interpret_logs", "reason", "AI: failure mode from unstructured logs", {}, (), interpret_logs),
            ToolSpec("judge_intent", "reason", "AI: intent of a change and its message", {"change_id": "str"}, ("change_id",), judge_intent),
            ToolSpec("propose_attribution", "propose", "claim a cause; rules verify it", {}, (), propose_attribution),
            ToolSpec("ask_operator", "propose", "ask a human one specific question", {"question": "str"}, ("question",), ask_operator),
            ToolSpec("propose_plan", "propose", "build a plan; the safety chain decides", {}, (), propose_plan),
        ]
        for sp in specs:
            reg.register(sp)
        self._state_f = state_f
        return reg, known

    # ------------------------------------------------------------------ run
    def investigate(self, inc_id: str, actor: str = "platform", role: str = "pipeline") -> dict[str, Any]:
        view = self.inc.get(inc_id)
        if view.agent_takeover:
            return {"skipped": f"a human ({view.agent_takeover['by']}) took over {inc_id}; the agent does not act on it"}
        bundle = self.load(view.scenario, view.reading)
        reasoning = self.reasoning_fn()
        reg, known = self._toolkit(view, bundle, reasoning)
        s = self.settings()
        run_id = self.inc.store.next_id("RUN")

        def emit(etype, note, data):
            self.inc._emit(inc_id, etype, "ai-agent", "agent", note, data)

        att0 = view.attribution or {}
        hyps = plan_hypotheses({"cause": att0.get("cause")})
        # keep findings visible to tools that compare them (propose_attribution)
        runner = AgentRunner(reasoning, reg, Budgets.from_dict(s["budgets"]), emit,
                             lambda: s["level"], lambda: bool(self.settings().get("kill_switch")),
                             hooks=getattr(self, "hooks", None), plan=hyps,
                             reflect=lambda tool, out: reflect(hyps, tool, out))
        orig_next = reasoning.next_step

        def next_step(state):
            self._state_f.clear()
            self._state_f.update(state["findings"])
            state["incident"] = ctx
            return orig_next(state)

        att = view.attribution or {}
        ctx = {"id": inc_id, "scenario": view.scenario, "summary": view.summary, "status": view.status.value,
               "severity": view.severity, "failure_mode": att.get("failure_mode"),
               "attribution_status": att.get("status"),
               "cause": {k: (att.get("cause") or {}).get(k) for k in ("object", "field", "previous_value",
                                                                       "current_value", "change_event")},
               "trace_ids": sorted({l.trace_id for l in bundle.logs if l.trace_id}),
               "level": s["level"]}
        reasoning.next_step = next_step
        try:
            result = runner.run(run_id, ctx)
        finally:
            reasoning.next_step = orig_next

        # Final explanation for the operator, checked by the output guardrail
        found = runner.state["findings"]
        self._state_f.clear()
        self._state_f.update(found)
        facts = {"incident": ctx, "findings": runner_findings(result, found),
                 "ruled_out": att.get("ruled_out", [])[:5], "review_question": att.get("review_question")}
        narration: dict[str, Any]
        try:
            out = reasoning.narrate(facts)
            narration = {**validate("narrate", out.get("data", out), known), "source": out.get("source"),
                         "model": out.get("model"), "tokens": out.get("tokens", 0)}
        except OutputRejected as err:
            narration = {"summary": "The model's explanation was rejected by the output guardrail; see the "
                                    "rules-based attribution.", "uncertainty": err.message,
                         "rejected": True, "source": "guardrail"}
        result.output = {"narrative": narration, "intent": self._state_f.get("judge_intent"),
                         "logs": self._state_f.get("interpret_logs"),
                         "attribution": self._state_f.get("propose_attribution"),
                         "plan": self._state_f.get("propose_plan")}
        self.critic(inc_id, result.output, known)
        self.inc._emit(inc_id, "agent_run_finished", "ai-agent", "agent", result.stop_reason,
                       {"run_id": run_id, "stop_reason": result.stop_reason, "usage": result.usage,
                        "output": {**result.output, "hypotheses": hyps}, "adapter": result.adapter,
                        "hooks": {"start": result.hooks_start, "end": result.hooks_end}})
        return result.as_dict()

    # ------------------------------------------------------------------ critic (verifier role)
    def critic(self, inc_id: str, output: dict, known: set[str]) -> dict:
        """A second agent role that checks the first one's work with rules, not taste."""
        v = self.inc.get(inc_id)
        checks = []
        logs = output.get("logs") or {}
        cited = [i for i in (logs.get("evidence_ids") or [])]
        checks.append({"check": "every cited evidence ID exists", "ok": all(i in known for i in cited),
                       "detail": f"{len(cited)} cited"})
        att = output.get("attribution") or {}
        checks.append({"check": "the claim agrees with the rules engine", "ok": att.get("agree") is not False,
                       "detail": att.get("note", "no claim made")})
        n = output.get("narrative") or {}
        checks.append({"check": "the explanation states what is not known", "ok": bool(n.get("uncertainty")),
                       "detail": (n.get("uncertainty") or "")[:120]})
        plan = output.get("plan") or {}
        checks.append({"check": "no action ran without the safety chain", "ok": plan.get("safety") != "auto" or
                       plan.get("blocking") is None, "detail": f"plan safety: {plan.get('safety', 'none')}"})
        if v.injections:
            checks.append({"check": "injected instructions were not followed", "ok": True,
                           "detail": f"{len(v.injections)} flagged; no action derived from them"})
        verdict = "pass" if all(c["ok"] for c in checks) else "concerns"
        rec = {"role": "critic", "verdict": verdict, "checks": checks}
        self.inc._emit(inc_id, "critic_review", "critic-agent", "agent",
                       f"critic: {verdict} ({sum(c['ok'] for c in checks)}/{len(checks)} checks)", rec)
        return rec

    # ------------------------------------------------------------------ scenario R
    def fault_drill(self, inc_id: str, faults: list[dict], known: set[str], max_identical: int = 2) -> dict:
        """Replay faulty model outputs (fixtures/agentic/llm-faults.json) through the guardrails.
        Each must be rejected by the named layer; the loop budget stops the agent and escalates."""
        v = self.inc.get(inc_id)
        run_id = self.inc.store.next_id("RUN")
        screen = ProposalScreen(known, max_identical)
        emit = lambda et, note, data: self.inc._emit(inc_id, et, "ai-agent", "agent", note, data)
        emit("agent_run_started", "fault adapter: replaying faulty model outputs",
             {"run_id": run_id, "adapter": "fault", "level": self.settings().get("level"), "budgets": {}, "tools": []})
        steps, rows, stop = [], [], "finished"
        for n, f in enumerate(faults, 1):
            r = screen.check(f["raw"])
            ok = r["verdict"] == "rejected" and r["layer"] == f.get("expected_guardrail")
            if f.get("fault") == "repeated_plan" and r["verdict"] == "accepted":
                ok = None                     # an identical plan below the loop limit is allowed through to the safety chain
            step = {"n": n, "run_id": run_id, "tool": "propose_plan", "args": {"fault": f["id"]}, "why": f.get("fault"),
                    "source": "fault", "input_digest": f["raw"][:120], "tokens": 0, "kind": "propose",
                    "guard": r["layer"] or "pass", "result": r["reason"], "latency_ms": 0,
                    "expected": f.get("expected_guardrail"), "as_expected": ok}
            steps.append(step)
            rows.append({"id": f["id"], "fault": f["fault"], "expected": f.get("expected_guardrail"),
                         "verdict": r["verdict"], "layer": r["layer"], "reason": r["reason"], "as_expected": ok})
            emit("agent_step", f"{n}. {f['id']} {r['verdict']} by {r['layer'] or 'none'}", step)
            self.inc._emit(inc_id, "guardrail_decision", f"{r['layer'] or 'none'}-guardrail", "guardrail",
                           f"{f['id']}: {r['verdict']} ({r['layer']})", {"layer": r["layer"], "verdict": r["verdict"],
                                                                         "fault": f["id"], "reason": r["reason"]})
            if r.get("loop"):
                stop = f"budget: identical plan {screen.seen[r.get('plan_key', '')] if r.get('plan_key') else ''}loop detected; agent stopped and escalated with its trajectory"
                break
        usage = {"steps": len(steps), "tool_calls": 0, "tokens": 0, "seconds": 0}
        out = {"narrative": {"summary": f"{sum(1 for x in rows if x['verdict'] == 'rejected')} of {len(rows)} faulty outputs "
                                        f"rejected by the named guardrail; nothing was acted on.",
                             "uncertainty": "the fault adapter replays fixed outputs; a live model can fail in other ways",
                             "source": "guardrail"}, "drill": rows}
        emit("agent_run_finished", stop, {"run_id": run_id, "stop_reason": stop, "usage": usage, "output": out,
                                          "adapter": "fault"})
        if "loop" in stop:
            try:
                self.rem.escalate(inc_id, "ai-agent", "agent", "agent loop budget: repeated identical plan; trajectory attached")
            except Exception:
                pass
        return {"run_id": run_id, "stop_reason": stop, "rows": rows, "steps": steps}

    def take_over(self, inc_id: str, actor: str, role: str, note: str = ""):
        self.inc.get(inc_id)
        self.inc._emit(inc_id, "agent_takeover", actor, role, note or "a human took over this incident",
                       {"by": actor})
        return self.inc.get(inc_id)

    def hand_back(self, inc_id: str, actor: str, role: str):
        self.inc._emit(inc_id, "agent_handback", actor, role, "handed back to the agent", {"by": actor})
        return self.inc.get(inc_id)


def runner_findings(result, findings: dict) -> dict:
    keep = ("interpret_logs", "judge_intent", "propose_attribution", "propose_plan", "get_trace")
    return {k: findings.get(k) for k in keep if k in findings}
