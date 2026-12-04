"""S2: State machine, event-sourced history, duplicate suppression, closure guard,
and persistence across a restart (statement Sections 8 and 9)."""
from datetime import datetime, timezone

import pytest

from adapters.clock import FixedClock
from adapters.store_sqlite import SqliteEventStore
from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, load_slo
from core.incidents import IncidentService, project
from core.lifecycle import Status, TransitionError, check_transition
from core.sli.observe import observe

T0 = datetime(2026, 12, 3, 20, 5, tzinfo=timezone.utc)


def svc(path=":memory:"):
    return IncidentService(SqliteEventStore(path), FixedClock(T0))


def report(scenario, reading="part1"):
    cfg, eff = load_slo(reading)
    return observe(FixtureTelemetry(FIXTURES_DIR, eff).load(scenario), cfg)


def test_invalid_transition_is_refused_and_recorded():
    s = svc()
    inc = s.ingest_observation(report("A"), "part1")["incident"]
    with pytest.raises(TransitionError) as err:
        s.transition(inc["id"], "EXECUTING", "sre-demo", "sre")
    assert err.value.code == "INVALID_TRANSITION"
    view = s.get(inc["id"])
    assert view.status == Status.DETECTED                       # prior state retained
    assert view.history[-1]["event_type"] == "transition_refused"


def test_return_path_needs_a_reason():
    with pytest.raises(TransitionError) as err:
        check_transition(Status.VERIFYING, Status.PLANNING)
    assert err.value.code == "REASON_REQUIRED"
    check_transition(Status.VERIFYING, Status.PLANNING, reason="indicator did not recover")


def test_closure_without_verification_is_refused_and_recorded():
    s = svc()
    inc = s.ingest_observation(report("A"), "part1")["incident"]
    with pytest.raises(TransitionError) as err:
        s.close(inc["id"], "sre-demo", "sre")
    assert err.value.code == "VERIFICATION_REQUIRED"
    assert s.get(inc["id"]).history[-1]["event_type"] == "closure_refused"


def test_resolved_is_unreachable_without_verification():
    with pytest.raises(TransitionError):
        check_transition(Status.VERIFYING, Status.RESOLVED)


def test_healthy_window_records_a_reason_instead_of_an_incident():
    cfg, eff = load_slo("corrected")
    b = FixtureTelemetry(FIXTURES_DIR, eff).load("B")
    b.requests = [r for r in b.requests if not r.is_canary]
    b.metrics = [m for m in b.metrics if m.labels.get("rollout") != "canary"]
    s = svc()
    out = s.ingest_observation(observe(b, cfg), "corrected", b)
    assert out["incident"] is None
    assert "inside" in out["reason"]
    assert s.store.events(event_type="observation_no_incident")


def test_replaying_the_same_window_does_not_duplicate():
    s = svc()
    first = s.ingest_observation(report("A"), "part1")["incident"]
    second = s.ingest_observation(report("A"), "part1")
    assert second["duplicate_of"] == first["id"]
    assert len(s.list()) == 1


def test_severity_comes_from_burn_not_report_count():
    s = svc()
    a = s.ingest_observation(report("A"), "part1")["incident"]
    assert a["severity"] == "SEV-1" and "142" in a["severity_reason"]


def test_history_survives_a_restart(tmp_path):
    db = tmp_path / "platform.db"
    s1 = svc(db)
    inc = s1.ingest_observation(report("A"), "part1")["incident"]
    s1.transition(inc["id"], "ATTRIBUTING", "sre-demo", "sre")
    s2 = svc(db)                                                # a new process
    view = s2.get(inc["id"])
    assert view.status == Status.ATTRIBUTING
    assert [h["event_type"] for h in view.history][:3] == [
        "incident_detected", "indicator_computed", "severity_changed"]


def test_state_is_a_projection_of_events():
    s = svc()
    inc = s.ingest_observation(report("A"), "part1")["incident"]
    s.transition(inc["id"], "ATTRIBUTING", "sre-demo", "sre")
    rebuilt = project(s.store.events(entity_id=inc["id"]))
    assert rebuilt.status == Status.ATTRIBUTING


def test_unknown_incident_is_not_substituted():
    with pytest.raises(KeyError):
        svc().get("INC-999")
