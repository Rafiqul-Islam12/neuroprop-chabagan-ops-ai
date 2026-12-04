"""R1 tests: loader, exclusions, both paths, burn ladder, configuration recompute,
and the organizer's acceptance numbers on A-H for both readings and a new seed."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from adapters.telemetry_fixture import FixtureTelemetry
from app.cli import check_case
from app.config import FIXTURES_DIR, ROOT, load_slo
from core.sli.config import ExclusionConfig
from core.sli.exclusions import build_rules
from core.sli.observe import observe

CASES = json.loads((ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8"))["cases"]


def run(scenario, reading="part1", **kw):
    cfg, eff = load_slo(reading, kw.get("objective"), kw.get("fill"), kw.get("disabled"))
    return observe(FixtureTelemetry(FIXTURES_DIR, eff).load(scenario), cfg)


# ---- loader --------------------------------------------------------------

def test_loader_expands_compact_rows_and_normalises_time():
    b = FixtureTelemetry(FIXTURES_DIR).load("A")
    assert len(b.requests) == 30000
    assert b.requests[0].id == "REQ-00001"
    assert b.requests[0].timestamp.utcoffset().total_seconds() == 0      # stored in UTC
    assert b.window_seconds == 300
    assert any(r.commit_sha == "a41f9c2" for r in b.revisions)


def test_unknown_scenario_is_reported_not_substituted():
    with pytest.raises(KeyError):
        FixtureTelemetry(FIXTURES_DIR).load("Z")


# ---- exclusions ------------------------------------------------------------

def test_unknown_match_field_is_rejected():
    with pytest.raises(ValueError):
        build_rules([ExclusionConfig("x", True, {"not_a_field": True})])


def test_rule_explains_itself():
    rep = run("B")
    canary = next(e for e in rep.sli.requests.effects if e.rule_id == "canary-route")
    assert canary.explanation == "removed 4,080 requests: is_canary = true"
    assert canary.error_rate_without == pytest.approx(0.142, abs=0.001)


def test_disabling_a_rule_changes_the_indicator():
    on = run("C").sli.requests
    off = run("C", disabled={"mesh-local-rate-limit"}).sli.requests
    assert on.error_rate == pytest.approx(0.005)
    assert off.error_rate == pytest.approx(0.3035)


def test_retry_is_not_counted_as_an_extra_request():
    req = run("D").sli.requests
    assert (req.errors, req.total) == (1200, 30000)


# ---- burn ladder -----------------------------------------------------------

def test_corrected_reading_long_window_is_11_8x():
    rep = run("A", "corrected")
    tier1 = rep.burn.tiers[0]
    assert tier1.long.burn == pytest.approx(11.83, abs=0.01)
    assert not tier1.fires
    assert rep.burn.seconds_to_page is not None and rep.burn.seconds_to_page < 120


def test_part1_reading_pages_scenario_a():
    rep = run("A", "part1")
    assert rep.burn.pages and 1 in rep.burn.fired_tiers
    assert rep.burn.single_window_burn == pytest.approx(142)


def test_canary_is_excluded_from_the_slo_but_still_watched():
    rep = run("B", "corrected")
    assert not rep.burn.pages                                   # the SLO is fine
    assert rep.continue_chain                                   # the canary is not
    assert any(a.kind == "canary_failing" for a in rep.anomalies)


def test_truly_healthy_window_ends_the_chain():
    cfg, eff = load_slo("corrected")
    b = FixtureTelemetry(FIXTURES_DIR, eff).load("B")
    b.requests = [r for r in b.requests if not r.is_canary]
    b.metrics = [m for m in b.metrics if m.labels.get("rollout") != "canary"]
    rep = observe(b, cfg)
    assert not rep.continue_chain and "inside" in rep.stop_reason


def test_changing_objective_recomputes_without_reingest():
    strict = run("A", objective=0.999)
    loose = run("A", objective=0.99)
    assert strict.sli.requests.errors == loose.sli.requests.errors       # same stored data
    assert strict.burn.single_window_burn == pytest.approx(142)
    assert loose.burn.single_window_burn == pytest.approx(14.2)
    assert loose.burn.budget.budget_requests == pytest.approx(strict.burn.budget.budget_requests * 10)


def test_budget_consumption_matches_appendix_c():
    rep = run("A")
    assert rep.burn.budget.budget_requests == pytest.approx(259_200)
    assert rep.burn.budget.consumed_fraction == pytest.approx(0.0164, abs=0.0001)


# ---- acceptance: organizer's numbers ------------------------------------

@pytest.mark.parametrize("reading", ["part1", "corrected"])
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_acceptance_case(case, reading):
    assert check_case(case, reading) == []


def test_new_seed_gives_the_same_answers(tmp_path):
    """Judges may regenerate the fixtures with another seed; nothing is hard-coded."""
    subprocess.run([sys.executable, str(ROOT / "tools" / "make_fixtures.py"), "--seed", "9917",
                    "--out", str(tmp_path)], check=True, capture_output=True)
    for reading in ("part1", "corrected"):
        for case in CASES:
            assert check_case(case, reading, tmp_path) == [], (case["id"], reading)
