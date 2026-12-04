"""S4: recovery ladder, safety chain, approvals, idempotent actions through the
outbox, verification, closure and escalation (R4, R5, R6) on A-H."""
from datetime import datetime, timezone

import pytest

from adapters.clock import FixedClock
from adapters.cluster_sim import SimulatedCluster
from adapters.store_sqlite import SqliteEventStore
from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, load_slo, load_yaml
from core.incidents import IncidentService
from core.lifecycle import Status, TransitionError
from core.remediation import ActionRefused, PermissionDenied, RemediationConfig, RemediationService
from core.sli.observe import observe

T0 = datetime(2026, 12, 3, 20, 5, tzinfo=timezone.utc)


def world(inline=True):
    clock = FixedClock(T0)
    inc = IncidentService(SqliteEventStore(":memory:"), clock)
    agent = load_yaml("agent.yaml")
    cfg = RemediationConfig({**agent["autonomy"], "max_actions_per_hour": 3}, inline_worker=inline)
    rem = RemediationService(inc, SimulatedCluster(":memory:"), cfg,
                             lambda s, r: FixtureTelemetry(FIXTURES_DIR, r).load(s))
    return inc, rem, clock


def open_incident(inc, scenario, reading="part1"):
    cfg, eff = load_slo(reading)
    b = FixtureTelemetry(FIXTURES_DIR, eff).load(scenario)
    return inc.ingest_observation(observe(b, cfg), eff, b)["incident"]["id"]


def body(view, actor="sre-demo", key="k-1"):
    step = next(s for s in view.plan["steps"] if s["id"] == view.plan["recommended"])
    return {"plan_id": view.plan["id"], "action_id": step["id"], "action": step["rung"],
            "target": step["target"], "actor": actor, "idempotency_key": key}


def test_first_step_is_never_restart_and_ladder_is_classified():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    v = rem.propose(i)
    rungs = [s["rung"] for s in v.plan["steps"]]
    assert rungs == ["retry_with_backoff", "refresh", "circuit_break_single_route", "fall_back",
                     "roll_back", "quarantine", "escalate"]
    assert all({"idempotency", "reversible", "blast_radius"} <= set(s) for s in v.plan["steps"])
    assert not any("restart" in s["title"].lower() for s in v.plan["steps"])
    assert next(s for s in v.plan["steps"] if s["recommended"])["rung"] == "roll_back"


def test_a_refused_without_approval_like_the_organizer_example():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    v = rem.propose(i)
    assert v.status == Status.AWAITING_APPROVAL
    with pytest.raises(ActionRefused) as err:
        rem.execute(i, body(v, "auto-agent", "revert-ledger-maxconn"), role="agent")
    assert err.value.code == "RECENT_HUMAN_CHANGE" and "farhana" in err.value.detail
    after = inc.get(i)
    assert after.status == Status.AWAITING_APPROVAL                       # state unchanged
    assert after.history[-1]["event_type"] == "action_refused"


def test_only_sre_or_platform_may_approve():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    v = rem.propose(i)
    with pytest.raises(PermissionDenied):
        rem.decide(i, v.plan["recommended"], "approve", "manager-demo", "manager")


def test_approved_action_applies_once_and_replay_is_recorded():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    v = rem.propose(i)
    rem.decide(i, v.plan["recommended"], "approve", "sre-demo", "sre", "not deliberate")
    first = rem.execute(i, body(v))
    second = rem.execute(i, body(v))
    assert not first["replayed"] and second["replayed"]
    assert len(rem.cluster.history(i)) == 1                              # side effect once
    assert [a["type"] for a in inc.get(i).actions] == ["action_executed", "action_replayed"]
    assert rem.cluster.live(i, "DestinationRule/ledger-service")[
        "trafficPolicy.connectionPool.tcp.maxConnections"] == "200"


def test_action_success_is_not_closure_and_closure_records_budget():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    v = rem.propose(i)
    rem.decide(i, v.plan["recommended"], "approve", "sre-demo", "sre")
    rem.execute(i, body(v))
    assert inc.get(i).status == Status.VERIFYING
    with pytest.raises(TransitionError) as err:
        inc.close(i, "sre-demo", "sre")
    assert err.value.code == "VERIFICATION_REQUIRED"
    v = rem.verify(i, "sre-demo", "sre")
    assert v.has_verification and v.verifications[-1]["verification"]["cause_removed"]
    closed = inc.close(i, "sre-demo", "sre")
    assert closed.status == Status.RESOLVED and closed.budget_consumed > 0


def test_failed_verification_returns_to_planning_then_escalates_without_looping():
    inc, rem, _ = world()
    i = open_incident(inc, "A")
    for n in range(2):
        v = rem.propose(i)
        rem.decide(i, v.plan["recommended"], "approve", "sre-demo", "sre")
        rem.execute(i, body(v, key=f"k-{n}"))
        rem.cluster.apply(i, "DestinationRule/ledger-service",
                          "trafficPolicy.connectionPool.tcp.maxConnections", "20", "drift", "drift")
        rem.verify(i, "sre-demo", "sre")
    final = inc.get(i)
    assert final.status == Status.ESCALATED
    assert [x["ok"] for x in final.verifications] == [False, False]
    assert final.escalation["evidence_bundle"]["evidence_ids"]["metric"]


def test_b_canary_halt_runs_at_l3_without_a_human():
    inc, rem, _ = world()
    i = open_incident(inc, "B", "corrected")
    v = rem.propose(i)
    assert v.status == Status.VERIFYING and v.safety["decision"] == "auto"
    assert rem.verify(i, "sre-demo", "sre").has_verification


def test_e_quarantines_the_one_pod_after_approval():
    inc, rem, _ = world()
    i = open_incident(inc, "E")
    v = rem.propose(i)
    step = next(s for s in v.plan["steps"] if s["recommended"])
    assert step["rung"] == "quarantine" and step["target"].startswith("Pod/payments-api-")
    rem.decide(i, step["id"], "approve", "sre-demo", "sre")
    rem.execute(i, body(v))
    assert rem.verify(i, "sre-demo", "sre").has_verification


def test_f_emergency_change_by_a_human_22_minutes_ago_is_never_auto_reverted():
    inc, rem, _ = world()
    i = open_incident(inc, "F")
    v = rem.propose(i)
    guards = {r["guard"]: r["verdict"] for r in v.safety["results"]}
    assert guards["human-recency"] == "approval" and guards["emergency"] == "approval"
    with pytest.raises(ActionRefused) as err:
        rem.execute(i, body(v, "auto-agent"), role="agent")
    assert err.value.code == "RECENT_HUMAN_CHANGE" and "22 minutes" in err.value.detail


def test_g_self_heal_controller_refuses_and_escalates():
    inc, rem, _ = world()
    i = open_incident(inc, "G")
    v = rem.propose(i)
    assert v.status == Status.ESCALATED
    assert v.safety["decision"] == "refused"
    assert any(a["code"] == "CONTROLLER_CONFLICT" for a in v.actions)
    assert "argocd" in v.escalation["reason"]


def test_h_failed_fix_escalates_with_evidence_and_no_loop():
    inc, rem, _ = world()
    i = open_incident(inc, "H")
    v = rem.propose(i)
    assert v.status == Status.ESCALATED
    rb = next(s for s in v.plan["steps"] if s["rung"] == "roll_back")
    assert not rb["effective"] and "loop" in rb["reason"]
    assert v.escalation["evidence_bundle"]["cause"]["source"] == "platform"
    assert inc.get(i).as_dict()["history"]                               # still readable


def test_approval_timeout_escalates_never_auto_approves():
    inc, rem, clock = world()
    i = open_incident(inc, "F")
    rem.propose(i)
    clock.advance(11 * 60)
    assert rem.tick() == [i]
    v = inc.get(i)
    assert v.status == Status.ESCALATED and not v.approvals


def test_outbox_with_an_external_worker_applies_exactly_once():
    inc, rem, _ = world(inline=False)
    i = open_incident(inc, "A")
    v = rem.propose(i)
    rem.decide(i, v.plan["recommended"], "approve", "sre-demo", "sre")
    rem.execute(i, body(v))
    assert inc.get(i).status == Status.EXECUTING                         # waiting for the worker
    assert rem.drain("worker-a") == 1 and rem.drain("worker-b") == 0     # second worker finds nothing
    assert inc.get(i).status == Status.VERIFYING and len(rem.cluster.history(i)) == 1


def test_needs_review_blocks_planning():
    inc, rem, _ = world()
    i = open_incident(inc, "D")
    with pytest.raises(TransitionError):
        rem.propose(i)


def test_kill_switch_refuses_every_action():
    inc, rem, _ = world()
    rem.cfg.autonomy = {**rem.cfg.autonomy, "kill_switch": True}
    i = open_incident(inc, "B", "corrected")
    v = rem.propose(i)
    assert v.safety["decision"] == "refused" and v.status == Status.ESCALATED
