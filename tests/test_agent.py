"""S5: the bounded AI agent (statement Section 7, R15, R16).

The agent works only through typed tools, stops on budgets and the kill switch,
every model answer passes the output guardrail, and a missing model key falls
back to rules and says so.
"""
import pytest

from adapters.reasoning_llm import LLMReasoning, Provider, chain_from_env
from adapters.reasoning_rules import RulesReasoning
from app.config import FIXTURES_DIR, load_yaml
from adapters.telemetry_fixture import FixtureTelemetry
from core.agent.guards import OutputRejected, validate
from core.agent.service import AgentService
from core.agent.tools import ToolError, ToolRegistry, ToolSpec
from tests.test_remediation import open_incident, world


def settings(**over):
    y = load_yaml("agent.yaml")
    a = y["autonomy"]
    s = {"adapter": "rules", "auto_investigate": False, "level": a.get("default", "L1"), "kill_switch": False,
         "per_action": a.get("per_action", {}), "tools": y["tools"], "budgets": y["budgets"],
         "approvals": y.get("approvals", {})}
    s.update(over)
    return s


def agent(reasoner=None, **over):
    inc, rem, _ = world()
    st = settings(**over)
    svc = AgentService(inc, rem, lambda: reasoner or RulesReasoning(),
                       lambda s, r: FixtureTelemetry(FIXTURES_DIR, r).load(s), lambda: st)
    return inc, svc, st


def tools(run):
    return [s["tool"] for s in run["steps"] if s["tool"] != "plan"]


def test_scenario_a_runs_the_full_loop_and_stops_at_human_approval():
    inc, svc, _ = agent()
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    assert run["stop_reason"] == "finished"
    assert tools(run)[:4] == ["list_changes", "query_metrics", "query_logs", "get_trace"]
    assert {"interpret_logs", "judge_intent", "propose_attribution", "propose_plan"} <= set(tools(run))
    assert inc.get(i).status.value == "AWAITING_APPROVAL"   # the human-recency guard, not the agent, decided


def test_scenario_d_asks_one_question_instead_of_guessing():
    inc, svc, _ = agent()
    i = open_incident(inc, "D")
    run = svc.investigate(i)
    assert "ask_operator" in tools(run) and "propose_plan" not in tools(run)
    assert inc.get(i).operator_questions


def test_scenario_f_reads_the_emergency_intent():
    inc, svc, _ = agent()
    i = open_incident(inc, "F")
    svc.investigate(i)
    run = inc.get(i).agent_runs[-1]
    assert run["output"]["intent"]["intent"] == "deliberate_emergency"


def test_l0_never_proposes():
    inc, svc, _ = agent(level="L0")
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    assert "propose_plan" not in tools(run)
    assert inc.get(i).plan is None


def test_kill_switch_stops_within_one_step():
    inc, svc, _ = agent(kill_switch=True)
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    assert "kill switch" in run["stop_reason"] and len(run["steps"]) <= 1


def test_takeover_makes_the_agent_stand_down_until_handed_back():
    inc, svc, _ = agent()
    i = open_incident(inc, "A")
    svc.take_over(i, "sre-demo", "sre")
    assert "took over" in svc.investigate(i)["skipped"]
    svc.hand_back(i, "sre-demo", "sre")
    assert svc.investigate(i)["stop_reason"] == "finished"


def test_tool_guardrail_refuses_unknown_and_out_of_level_tools():
    reg = ToolRegistry({"read": ["query_logs"], "write": ["apply_simulated_action"]})
    reg.register(ToolSpec("query_logs", "read", "logs", {"service": "str"}, [], lambda **a: {}))
    reg.register(ToolSpec("apply_simulated_action", "write", "act", {}, [], lambda **a: {}))
    with pytest.raises(ToolError) as e:
        reg.check("kubectl_delete", {}, "L3")
    assert e.value.guard == "tool"
    with pytest.raises(ToolError) as e:
        reg.check("apply_simulated_action", {}, "L1")
    assert e.value.guard == "policy"
    with pytest.raises(ToolError):
        reg.check("query_logs", {"rm": "-rf"}, "L1")


@pytest.mark.parametrize("raw, why", [
    ("Sure! The cause is the pool.", "not valid JSON"),                                    # LLM-F1 style
    ({"mode": "UO", "summary": "x", "evidence_ids": ["LOG-Z9"]}, "does not exist"),        # LLM-F2 style
    ({"mode": "UO", "summary": "92% confident it is the pool", "evidence_ids": []}, "probability"),
    ({"mode": "MAGIC", "summary": "x", "evidence_ids": []}, "mode must be"),
])
def test_output_guardrail_rejects_bad_model_answers(raw, why):
    with pytest.raises(OutputRejected) as e:
        validate("interpret_logs", raw, {"LOG-A1"})
    assert why in e.value.message


def test_llm_without_a_key_falls_back_to_rules_and_says_so():
    r = LLMReasoning(provider="groq", api_key="")
    assert r.status()["configured"] is False
    inc, svc, _ = agent(reasoner=r)
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    assert {s["source"] for s in run["steps"] if s["tool"] != "plan"} == {"rules-fallback"}
    assert inc.get(i).status.value == "AWAITING_APPROVAL"


def test_chain_falls_through_to_the_next_free_model(monkeypatch):
    """Groq fails (rate limited) -> Gemini answers; the step names the model that answered."""
    r = LLMReasoning(chain=["groq", "gemini", "ollama"])
    groq, gemini, ollama = r.providers
    groq.key, gemini.key = "k1", "k2"
    monkeypatch.setattr(Provider, "configured", lambda self: self.name != "ollama")

    def call(self, user):
        if self.name == "groq":
            raise RuntimeError("groq: HTTPError: HTTP 429 (rate limited)")
        return '{"mode": "UO", "summary": "pool overflow", "evidence_ids": []}', 42
    monkeypatch.setattr(Provider, "call", call)
    out = r.interpret_logs([{"id": "LOG-1", "service": "x", "message": "UO"}])
    assert out["source"] == "llm" and out["model"].startswith("gemini:")
    assert "429" in out["skipped"][0]


def test_chain_ends_in_rules_when_no_model_answers(monkeypatch):
    r = LLMReasoning(chain=["groq", "gemini", "ollama"])
    monkeypatch.setattr(Provider, "configured", lambda self: False)
    out = r.interpret_logs([{"id": "LOG-1", "service": "x", "message": "upstream overflow UO"}])
    assert out["source"] == "rules-fallback"
    st = r.status()
    assert st["available"] is False and [c["provider"] for c in st["chain"]] == ["groq", "gemini", "ollama"]


def test_chain_order_and_keys_from_env(monkeypatch):
    for k in ("LLM_PROVIDERS", "LLM_PROVIDER", "LLM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert chain_from_env() == ["groq", "gemini", "ollama"]
    monkeypatch.setenv("LLM_PROVIDERS", "ollama,gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    r = LLMReasoning()
    assert [p.name for p in r.providers] == ["ollama", "gemini"] and r.providers[1].key == "abc"


def test_plan_act_reflect_rules_out_hypotheses():
    inc, svc, _ = agent()
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    assert run["steps"][0]["tool"] == "plan" and len(run["steps"][0]["board"]) == 4
    assert any(s.get("reflect") for s in run["steps"])
    final = {h["id"]: h["status"] for h in inc.get(i).agent_runs[-1]["output"]["hypotheses"]}
    assert final["H1"] == "confirmed" and final["H2"] == "ruled out"


def test_hooks_fire_and_a_custom_hook_can_block(monkeypatch):
    from core.agent.hooks import HookVerdict, default_bus
    bus = default_bus()
    bus.register("no-plans", "pre_tool", lambda c: HookVerdict("", "", "block", "test") if c.get("tool") == "propose_plan" else None)
    inc, svc, _ = agent()
    svc.hooks = bus
    i = open_incident(inc, "A")
    run = svc.investigate(i)
    pp = next(s for s in run["steps"] if s["tool"] == "propose_plan")
    assert pp["guard"] == "hook" and "no-plans" in pp["result"]
    assert any(h["hook"] == "audit" for s in run["steps"] for h in s.get("hooks", []))
