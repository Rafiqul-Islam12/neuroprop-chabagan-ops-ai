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
    assert inc["severity"] == "SEV-1" and inc["status"] == "DETECTED"
    bad = client.post(f"/incidents/{inc['id']}/transition", json={"to": "EXECUTING"})
    assert bad.status_code == 409 and bad.json()["error"] == "INVALID_TRANSITION"
    close = client.post(f"/incidents/{inc['id']}/closure", json={})
    assert close.status_code == 409 and close.json()["error"] == "VERIFICATION_REQUIRED"
    ok = client.post(f"/incidents/{inc['id']}/transition", json={"to": "ATTRIBUTING"})
    assert ok.status_code == 200 and ok.json()["status"] == "ATTRIBUTING"
    kinds = [h["event_type"] for h in client.get(f"/history/{inc['id']}").json()]
    assert "transition_refused" in kinds and "closure_refused" in kinds


def test_healthy_window_opens_no_incident(client):
    r = client.post("/scenarios/B/replay", json={"reading": "corrected"}).json()
    assert r["incident"] is None and "inside" in r["reason"]


def test_settings_persist_and_unknown_rule_is_404(client):
    assert client.put("/config/settings", json={"objective": 0.99}).status_code == 200
    assert client.get("/slo").json()["services"]["payments-api"]["objective"] == 0.99
    r = client.put("/config/settings", json={"disabled_exclusions": ["nope"]})
    assert r.status_code == 404
