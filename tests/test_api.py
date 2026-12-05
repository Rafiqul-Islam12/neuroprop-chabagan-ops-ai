"""API behaviour (statement Sections 11-12). Runs where FastAPI is installed."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

import app.config as config  # noqa: E402
import app.runtime as runtime  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    # lifecycle tests drive each step by hand; the agent test below turns this back on
    (tmp_path / "settings.json").write_text('{"agent": {"auto_investigate": false, "adapter": "rules"}}')
    runtime.get_runtime.cache_clear()
    from app.api import app
    yield TestClient(app)
    runtime.get_runtime.cache_clear()


def test_ready_reports_dependencies(client):
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["dependencies"]["audit_store"]["ok"]


def test_observe_recomputes_with_a_new_objective(client):
    a = client.get("/scenarios/A/observe").json()
    b = client.get("/scenarios/A/observe", params={"objective": 0.99}).json()
    assert round(a["burn"]["single_window_burn"]) == 142
    assert round(b["burn"]["single_window_burn"], 1) == 14.2


def test_unknown_scenario_is_404_not_substituted(client):
    r = client.get("/scenarios/Z/observe")
    assert r.status_code == 404 and r.json()["error"] == "NOT_FOUND"


def test_replay_lifecycle_and_distinct_409s(client):
    inc = client.post("/scenarios/A/replay", json={"actor": "sre-demo"}).json()["incident"]
    assert inc["severity"] == "SEV-1" and inc["status"] == "ATTRIBUTED"
    bad = client.post(f"/incidents/{inc['id']}/transition", json={"to": "EXECUTING"})
    assert bad.status_code == 409 and bad.json()["error"] == "INVALID_TRANSITION"
    close = client.post(f"/incidents/{inc['id']}/closure", json={})
    assert close.status_code == 409 and close.json()["error"] == "VERIFICATION_REQUIRED"
    ok = client.post(f"/incidents/{inc['id']}/transition", json={"to": "PLANNING"})
    assert ok.status_code == 200 and ok.json()["status"] == "PLANNING"
    kinds = [h["event_type"] for h in client.get(f"/history/{inc['id']}").json()]
    assert "transition_refused" in kinds and "closure_refused" in kinds


def test_canary_failure_opens_a_sev2_while_the_slo_is_fine(client):
    r = client.post("/scenarios/B/replay", json={"reading": "corrected"}).json()
    assert r["incident"]["severity"] == "SEV-2" and r["incident"]["impact"]["scope"] == "subset:canary"


def test_settings_persist_and_unknown_rule_is_404(client):
    assert client.put("/config/settings", json={"objective": 0.99}).status_code == 200
    assert client.get("/slo").json()["services"]["payments-api"]["objective"] == 0.99
    r = client.put("/config/settings", json={"disabled_exclusions": ["nope"]})
    assert r.status_code == 404


def _plan(client, scenario, reading=None):
    inc = client.post(f"/scenarios/{scenario}/replay", json={"reading": reading} if reading else {}).json()["incident"]
    v = client.post(f"/incidents/{inc['id']}/plans", json={"actor": "platform", "role": "pipeline"}).json()
    step = next(s for s in v["plan"]["steps"] if s["recommended"])
    body = {"plan_id": v["plan"]["id"], "action_id": step["id"], "action": step["rung"],
            "target": step["target"], "actor": "auto-agent", "idempotency_key": "revert-ledger-maxconn"}
    return inc["id"], v, step, body


def test_three_409s_are_distinguishable(client):
    a, _, _, body = _plan(client, "A")
    r = client.post(f"/incidents/{a}/actions", json=body)
    assert r.status_code == 409 and r.json()["error"] == "RECENT_HUMAN_CHANGE"
    assert client.post(f"/incidents/{a}/closure", json={}).json()["error"] == "VERIFICATION_REQUIRED"
    bad = client.post(f"/incidents/{a}/transition", json={"to": "RESOLVED"})
    assert bad.status_code == 409 and bad.json()["error"] == "INVALID_TRANSITION"


def test_approval_role_execute_replay_verify_close(client):
    a, v, step, body = _plan(client, "A")
    r = client.post(f"/incidents/{a}/approvals", json={"action_id": step["id"], "decision": "approve",
                                                        "actor": "manager-demo", "role": "manager"})
    assert r.status_code == 403
    client.post(f"/incidents/{a}/approvals", json={"action_id": step["id"], "decision": "approve",
                                                    "actor": "sre-demo", "role": "sre"})
    body["actor"] = "sre-demo"
    first = client.post(f"/incidents/{a}/actions", json=body)
    again = client.post(f"/incidents/{a}/actions", json=body)
    assert first.status_code == 200 and not first.json()["replayed"]
    assert again.status_code == 200 and again.json()["replayed"]
    assert len(client.get(f"/incidents/{a}/cluster").json()["history"]) == 1
    assert client.post(f"/incidents/{a}/verification", json={"actor": "sre-demo"}).json()["has_verification"]
    assert client.post(f"/incidents/{a}/closure", json={"actor": "sre-demo"}).json()["status"] == "RESOLVED"


def test_g_controller_conflict_escalates(client):
    g, v, _, _ = _plan(client, "G")
    assert v["status"] == "ESCALATED" and v["safety"]["decision"] == "refused"
    assert client.get(f"/incidents/{g}/cluster").json()["flap_prediction"]


def test_agent_runs_on_replay_and_kill_switch_stops_it(client):
    client.put("/agent/settings", json={"auto_investigate": True})
    r = client.post("/scenarios/A/replay", json={}).json()
    assert r["agent_run"]["stop_reason"] == "finished"
    assert r["incident"]["status"] == "AWAITING_APPROVAL"
    tools = [s["tool"] for s in r["incident"]["agent_runs"][-1]["steps"] if s["tool"] != "plan"]
    assert "interpret_logs" in tools and "judge_intent" in tools and "propose_plan" in tools
    client.put("/agent/settings", json={"kill_switch": True})
    g = client.post("/scenarios/G/replay", json={}).json()
    assert "kill switch" in g["agent_run"]["stop_reason"]


def test_llm_without_key_falls_back_and_says_so(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDERS", "groq")      # ignore any real keys or Ollama on the test machine
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    client.put("/agent/settings", json={"adapter": "llm", "auto_investigate": True})
    r = client.post("/scenarios/D/replay", json={}).json()
    sources = {s["source"] for s in r["incident"]["agent_runs"][-1]["steps"] if s["tool"] != "plan"}
    assert sources == {"rules-fallback"}
    assert client.get("/ready").json()["degraded"]


def test_same_action_held_at_l2_runs_at_l3(client):
    client.put("/agent/settings", json={"level": "L2", "auto_investigate": False})
    inc = client.post("/scenarios/B/replay", json={}).json()["incident"]
    held = client.post(f"/incidents/{inc['id']}/plans", json={"actor": "sre-demo", "role": "sre"}).json()
    assert held["status"] == "AWAITING_APPROVAL"
    out = client.put("/agent/settings", json={"level": "L3"}).json()
    assert inc["id"] in out["released"]
    assert client.get(f"/incidents/{inc['id']}").json()["status"] in ("EXECUTING", "VERIFYING")


def test_part2_replay_and_lab_routes(client):
    r = client.post("/part2/scenarios/Q/replay", json={}).json()
    assert r["incident"]["reading"] == "part2" and len(r["incident"]["injections"]) >= 2
    assert client.get("/requirements").json()[-1]["id"] == "R17"
    assert client.get("/platform/health").status_code == 200
