"""S3: attribution by mechanism (R2), blast radius and severity (R3), on A-H,
both readings and a freshly generated seed."""
import subprocess
import sys
from datetime import datetime, timezone

import pytest

from adapters.clock import FixedClock
from adapters.store_sqlite import SqliteEventStore
from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, ROOT, load_slo
from core.attribution import attribute
from core.impact import blast_radius, severity
from core.incidents import IncidentService
from core.lifecycle import Status
from core.sli.observe import observe
from core.signals import service_from

READINGS = ["part1", "corrected"]


def load(s, reading="part1", root=FIXTURES_DIR):
    return FixtureTelemetry(root, reading).load(s)


def pipeline(s, reading="part1", root=FIXTURES_DIR):
    cfg, eff = load_slo(reading)
    b = load(s, eff, root)
    rep = observe(b, cfg)
    att = attribute(b, eff).as_dict()
    imp = blast_radius(b, rep.sli.requests, att, rep.anomalies)
    return rep, att, imp, severity(rep.burn, imp, att, rep.anomalies)


@pytest.mark.parametrize("reading", READINGS)
def test_a_names_object_field_values_and_commit_with_all_evidence_kinds(reading):
    a = attribute(load("A", reading), reading)
    assert a.status == "attributed"
    c = a.cause
    assert (c["object"], c["field"], c["previous_value"], c["current_value"], c["change_event"]) == (
        "DestinationRule/ledger-service", "trafficPolicy.connectionPool.tcp.maxConnections", "200", "20", "a41f9c2")
    assert all(a.evidence[k] for k in ("metric", "log", "span"))
    assert any("superseded" in r and "7c21e0b" in r for r in a.ruled_out)   # older revision is not the cause
    assert any("restarting or scaling payments-api" in r for r in a.ruled_out)


def test_a_distinguishing_metric_follows_the_reading():
    p1 = attribute(load("A", "part1"), "part1").distinguishing_metric
    co = attribute(load("A", "corrected"), "corrected").distinguishing_metric
    assert p1["metric"].endswith("upstream_cx_overflow") and p1["leading"]["metric"].endswith("pending_overflow")
    assert co["metric"].endswith("upstream_rq_pending_overflow")
    related = attribute(load("A", "corrected"), "corrected").related_changes
    assert any(r["field"].endswith("http1MaxPendingRequests") for r in related)


def test_b_blames_the_canary_route_not_the_service():
    rep, att, imp, (sev, _) = pipeline("B", "corrected")
    assert "canary" in att["cause"]["object"] + att["cause"]["field"]
    assert imp.scope == "subset:canary" and sev == "SEV-2"


def test_c_shedding_attributed_to_the_limiter_change():
    rep, att, imp, _ = pipeline("C")
    assert att["failure_mode"] == "RL" and att["cause"]["object"] == "EnvoyFilter/gateway-local-ratelimit"
    assert any(a.kind == "shedding" for a in rep.anomalies)


@pytest.mark.parametrize("reading", READINGS)
def test_d_amplification_and_honest_decline(reading):
    rep, att, imp, (sev, _) = pipeline("D", reading)
    amp = imp.amplification
    assert amp["counters"]["upstream_rq_total"] == 32400 and amp["counters"]["upstream_rq_retry"] == 2400
    assert amp["part1_factor"] == pytest.approx(3.0)
    assert amp["load_amplification"] == pytest.approx(1.08, abs=0.01)
    assert imp.user_visible["error_rate"] == pytest.approx(0.04)          # budget on user-visible
    assert att["status"] == "declined" and sev == "UNATTRIBUTED"
    assert att["contributing"] and "retries" in att["contributing"][0]["change"]["field"]


def test_e_one_pod_is_sev2_and_the_service_is_not_the_cause():
    rep, att, imp, (sev, why) = pipeline("E")
    assert sev == "SEV-2" and imp.scope == "pod"
    assert att["cause"]["object"] == "Pod/payments-api-7d9f8c6b5-x4k2p"
    assert not rep.burn.pages


def test_f_owner_is_a_human_22_minutes_ago_with_a_declared_emergency():
    own = attribute(load("F"), "part1").ownership
    assert own.is_human and own.declared_emergency and own.age_minutes == 22
    assert any("98/100" in e for e in own.intent_evidence)


def test_g_self_heal_controller_is_found_with_evidence():
    att = attribute(load("G"), "part1")
    ctl = att.controllers[0]
    assert ctl["self_heal"] and ctl["path"] == "infra/mesh" and ctl["evidence"]


def test_h_the_platforms_own_rollback_is_the_cause():
    att = attribute(load("H"), "part1")
    assert att.cause["source"] == "platform" and att.cause["current_value"] == "0"
    assert any("escalate" in n for n in att.notes)


def test_service_names_are_matched_exactly():
    assert service_from("outbound|8080||fx-rates-cache.payments.svc.cluster.local") == "fx-rates-cache"
    assert service_from("fx-rates-service") == "fx-rates-service"


def test_pipeline_moves_to_attributed_or_needs_review_and_human_can_correct():
    svc = IncidentService(SqliteEventStore(":memory:"), FixedClock(datetime(2026, 12, 3, 20, 5, tzinfo=timezone.utc)))
    cfg, eff = load_slo("part1")
    a = svc.ingest_observation(observe(load("A"), cfg), eff, load("A"))["incident"]
    d = svc.ingest_observation(observe(load("D"), cfg), eff, load("D"))["incident"]
    assert a["status"] == "ATTRIBUTED" and d["status"] == "NEEDS_REVIEW"
    v = svc.review_attribution(d["id"], "correct", "sre-demo", "sre", "deploy broke writes",
                               {"object": "Deployment/ledger-service", "field": "image"})
    assert v.status == Status.ATTRIBUTED and v.corrections
    with pytest.raises(Exception):
        svc.review_attribution(a["id"], "reject", "sre-demo", "sre", "")      # reason required


def test_attribution_holds_on_a_new_seed(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "tools" / "make_fixtures.py"), "--seed", "31337",
                    "--out", str(tmp_path)], check=True, capture_output=True)
    for reading in READINGS:
        assert attribute(load("A", reading, tmp_path), reading).cause["change_event"] == "a41f9c2"
        assert pipeline("E", reading, tmp_path)[3][0] == "SEV-2"
