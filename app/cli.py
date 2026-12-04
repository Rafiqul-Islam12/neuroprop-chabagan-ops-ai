"""Command-line view of the Observe stage (S0-S1). The web UI arrives in S2.

    python -m app.cli load A
    python -m app.cli sli B --reading corrected
    python -m app.cli sli A --objective 0.99
    python -m app.cli sli B --disable canary-route
    python -m app.cli all --reading corrected
    python -m app.cli shuffle            # new random seed, re-run A-H
    python -m app.cli why A              # attribution, evidence, ruled out, severity
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, ROOT, load_slo
from core.models import to_bst
from core.sli.observe import observe

if os.name == "nt":                     # turn on ANSI colours in the Windows console
    os.system("")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(text, code):
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else str(text)


GREEN, LEAF, AMBER, RED, DIM, BOLD = "38;5;71", "38;5;149", "38;5;179", "38;5;203", "2", "1"


def pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def cmd_load(args) -> int:
    src = FixtureTelemetry(FIXTURES_DIR, args.reading or "part1")
    b = src.load(args.scenario)
    print(c(f"Scenario {b.scenario}: {b.title}", BOLD), c(f"[{src.name}]", DIM))
    print(f"  window   {to_bst(b.window_start)} -> {to_bst(b.window_end)}  ({int(b.window_seconds)} s, "
          f"{b.requests_per_second:g} req/s)")
    print(f"  services {len(b.services)} (edge path: {', '.join(sorted(b.edge_services))})")
    print(f"  requests {len(b.requests):,} | metrics {len(b.metrics)} | logs {len(b.logs)} | "
          f"spans {len(b.spans)} | config revisions {len(b.revisions)}")
    if b.requests:
        r = b.requests[0]
        print(c("  first request:", DIM), r.id, to_bst(r.timestamp), r.route, r.service, r.outcome,
              f"attempt={r.attempt_number} canary={r.is_canary} mesh_rejected={r.mesh_rejected}")
    for rev in b.revisions:
        print(c("  revision:", DIM), rev.commit_sha, rev.object_ref, rev.field,
              f"{rev.previous_value} -> {rev.current_value}", "|", rev.author, "|", to_bst(rev.committed_at),
              "|", repr(rev.message))
    if b.errata:
        print(c("  errata:", AMBER), b.errata)
    return 0


def _report(scenario: str, reading: str | None, objective, fill, disabled, root=None):
    cfg, eff = load_slo(reading, objective, fill, disabled)
    bundle = FixtureTelemetry(root or FIXTURES_DIR, eff).load(scenario)
    return observe(bundle, cfg), cfg, eff, bundle


def cmd_sli(args) -> int:
    rep, cfg, eff, b = _report(args.scenario, args.reading, args.objective, args.fill,
                               set(args.disable or []))
    if args.json:
        print(json.dumps(rep.as_dict(), indent=2, default=str))
        return 0
    req, met, burn = rep.sli.requests, rep.sli.metrics, rep.burn
    slo = cfg.services[rep.service]
    print(c(f"\nScenario {b.scenario}: {b.title}", BOLD),
          c(f"[reading={eff}, objective={slo.objective:.3%}, long-window fill={cfg.long_window_fill}]", DIM))

    print(c("\n  Naive dashboard vs honest SLI (measured at gateway-edge)", BOLD))
    print(f"    naive  : {req.raw_errors:>6,} / {req.raw_total:>6,} = {c(pct(req.raw_error_rate), RED)} "
          f"error rate  -> burn {rep.naive_burn:.1f}x")
    col = RED if burn.pages else (AMBER if burn.single_window_burn >= 1 else LEAF)
    print(f"    honest : {req.errors:>6,} / {req.total:>6,} = {c(pct(req.error_rate), col)} "
          f"error rate  -> SLI {c(pct(req.sli), LEAF)}, burn {c(f'{burn.single_window_burn:.2f}x', col)}")

    print(c("\n  Exclusions (request path)", BOLD))
    print(c(f"    {'rule':<24}{'removed':>9}{'errors':>8}   SLI error rate without this rule", DIM))
    for e in req.effects:
        without = pct(e.error_rate_without) if e.error_rate_without is not None else "-"
        state = "" if e.enabled else c(" (disabled)", AMBER)
        print(f"    {e.rule_id:<24}{e.removed_total:>9,}{e.removed_errors:>8,}   {without:<10}{state}")
        print(c(f"      {e.explanation}", DIM))

    agree = c("agree", GREEN) if rep.sli.agree else c("DISAGREE", RED)
    print(c("\n  Two independent paths", BOLD))
    print(f"    requests: {req.errors:,}/{req.total:,}   metrics: {met.errors:,}/{met.total:,}   -> {agree}")
    for e in met.effects:
        if e.removed_total or e.note:
            print(c(f"      metric {e.rule_id}: {e.explanation}{' - ' + e.note if e.note else ''}", DIM))
    for n in met.notes:
        print(c(f"      {n}", AMBER))

    print(c("\n  Burn-rate ladder (long AND short must both burn)", BOLD))
    for t in burn.tiers:
        mark = c("FIRES", RED) if t.fires else c("quiet", GREEN)
        print(f"    tier {t.tier}  {t.long.window:>3}/{t.short.window:<4} >= {t.factor:<5}  "
              f"long {t.long.burn:8.2f}x  short {t.short.burn:8.2f}x   {mark}")
    verdict = c("PAGE", RED) if burn.pages else c("no page", GREEN)
    print(f"    single-window burn (5 m only): {burn.single_window_burn:.2f}x   decision: {verdict}")

    bud = burn.budget
    print(c("\n  Error budget", BOLD))
    print(f"    {slo.window_days}-day budget ≈ {bud.budget_requests:,.0f} failed requests; this window used "
          f"{bud.consumed_requests:,} = {pct(bud.consumed_fraction)}; remaining {pct(bud.remaining_fraction)}")

    print(c("\n  Observe stage result", BOLD))
    if rep.continue_chain:
        print("   ", c("continue to Attribute", AMBER))
    else:
        print("   ", c("chain ends here: ", GREEN) + rep.stop_reason)
    for n in rep.notes:
        print(c(f"    note: {n}", DIM))
    print()
    return 0


def _acceptance() -> dict:
    with (ROOT / "tests" / "acceptance" / "cases-part1.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def expected_for(case: dict, reading: str) -> dict:
    """Merge the corrected overrides into a Part I case when asked."""
    exp = {"excluded": dict(case.get("excluded", {})), "user_visible": dict(case.get("user_visible", {}))}
    if reading == "corrected" and "corrected" in case:
        corr = case["corrected"]
        exp["excluded"].update(corr.get("excluded", {}))
        exp["user_visible"].update(corr.get("user_visible", {}))
    return exp


def check_case(case: dict, reading: str, root=None) -> list[str]:
    """Return a list of mismatches (empty means the case passes)."""
    rep, *_ = _report(case["id"], reading, None, None, set(), root)
    exp = expected_for(case, reading)
    req = rep.sli.requests
    problems = []
    for rule, n in exp["excluded"].items():
        got = next((e.removed_total for e in req.effects if e.rule_id == rule), None)
        if got != n:
            problems.append(f"{rule}: expected {n}, got {got}")
    uv = exp["user_visible"]
    if "errors" in uv and uv["errors"] != req.errors:
        problems.append(f"user-visible errors: expected {uv['errors']}, got {req.errors}")
    if "total" in uv and uv["total"] != req.total:
        problems.append(f"user-visible total: expected {uv['total']}, got {req.total}")
    if "burn_rate" in uv and abs(uv["burn_rate"] - rep.burn.single_window_burn) > 0.05 * max(1, uv["burn_rate"]):
        problems.append(f"burn: expected {uv['burn_rate']}, got {rep.burn.single_window_burn:.2f}")
    raw_expected = case.get("corrected", {}).get("raw_errors") if reading == "corrected" else case.get("raw_errors")
    if reading == "corrected" and raw_expected is None and "corrected" in case:
        raw_expected = None      # corrected data changes the raw split; not asserted
    elif raw_expected is None:
        raw_expected = case.get("raw_errors")
    if raw_expected is not None and raw_expected != req.raw_errors:
        problems.append(f"raw errors: expected {raw_expected}, got {req.raw_errors}")
    if rep.sli.metrics.total and not rep.sli.agree:
        problems.append("request and metric paths disagree")
    return problems


def cmd_all(args) -> int:
    reading = args.reading or "part1"
    root = Path(args.fixtures) if getattr(args, "fixtures", None) else FIXTURES_DIR
    data = _acceptance()
    print(c(f"\nAcceptance check A-H against tests/acceptance/cases-part1.json  [reading={reading}, data={root}]\n", BOLD))
    print(c(f"  {'case':<5}{'naive':>9}{'honest':>9}{'burn':>9}{'paths':>9}{'page':>7}   result", DIM))
    failures = 0
    for case in data["cases"]:
        rep, *_ = _report(case["id"], reading, None, None, set(), root)
        probs = check_case(case, reading, root)
        failures += bool(probs)
        req = rep.sli.requests
        res = c("PASS", GREEN) if not probs else c("FAIL: " + "; ".join(probs), RED)
        print(f"  {case['id']:<5}{pct(req.raw_error_rate):>9}{pct(req.error_rate):>9}"
              f"{rep.burn.single_window_burn:>8.2f}x{('agree' if rep.sli.agree else 'differ'):>9}"
              f"{('yes' if rep.burn.pages else 'no'):>7}   {res}")
    print()
    return 1 if failures else 0


def cmd_why(args) -> int:
    """Attribute stage in the terminal: cause, evidence, ruled out, blast radius, severity."""
    from core.attribution import attribute
    from core.impact import blast_radius, severity
    rep, cfg, eff, b = _report(args.scenario, args.reading, None, None, set())
    a = attribute(b, eff, cfg.safety.get("emergency_pattern"))
    imp = blast_radius(b, rep.sli.requests, a.as_dict(), rep.anomalies)
    sev, why = severity(rep.burn, imp, a.as_dict(), rep.anomalies)
    print(c(f"\nScenario {b.scenario}: {b.title}", BOLD), c(f"[reading={eff}]", DIM))
    print(f"  failure mode : {a.failure_mode} - {a.failure_text}" + (f"  (upstream {a.upstream})" if a.upstream else ""))
    if a.cause:
        k = a.cause
        print(c("  cause        : ", BOLD) + c(f"{k['object']}  {k['field']}  {k['previous_value']} -> {k['current_value']}  "
                                             f"[{k['change_event']}]", LEAF))
    else:
        print(c("  cause        : declined - ", AMBER) + a.narrative)
        print(c(f"  question     : {a.review_question}", AMBER))
    for kind in ("metric", "log", "span"):
        ids = ", ".join(e["id"] for e in a.evidence[kind]) or c("missing", AMBER)
        print(f"  {kind + ' evidence':<13}: {ids}")
    if a.distinguishing_metric:
        d = a.distinguishing_metric
        print(f"  distinguishing: {d['metric']} = {d['value']:g} ({d['role']})")
    print(c("  ruled out:", BOLD))
    for r in a.ruled_out:
        print(c(f"    - {r}", DIM))
    for x in a.contributing:
        print(c(f"  contributing : {x['change']['object_ref']} {x['change']['field']} "
                f"{x['change']['previous_value']} -> {x['change']['current_value']} ({x['why']})", DIM))
    if a.ownership:
        o = a.ownership
        print(f"  owner        : {o.author} | human={o.is_human} | {o.age_minutes} min ago | "
              f"emergency={o.declared_emergency}")
    for ctl in a.controllers:
        if ctl.get("self_heal"):
            print(c(f"  controller   : {ctl['name']} self-heal on {ctl['path']} (evidence {', '.join(ctl['evidence'])})", AMBER))
    print(f"  blast radius : {imp.scope} -> {', '.join(imp.services)}")
    if imp.amplification:
        am = imp.amplification
        print(f"  amplification: part1 {am['part1_factor']:.2f}x | load {am['load_amplification']:.2f}x | "
              f"{am['attempts_per_failed_request']:.1f} attempts per failed request")
    tone = RED if sev == "SEV-1" else AMBER
    print(c(f"  severity     : {sev}", tone) + f" - {why}\n")
    return 0


def cmd_shuffle(args) -> int:
    """Seed Shuffle: regenerate every fixture with a new seed and re-run A-H.

    Judges may do exactly this (organizer README), so it proves nothing is
    hard-coded for record identifiers.
    """
    import random
    import subprocess
    seed = args.seed if args.seed is not None else random.randint(1, 10_000_000)
    out = ROOT / "data" / f"seed-{seed}"
    print(c(f"Generating fixtures with seed {seed} -> {out}", BOLD))
    subprocess.run([sys.executable, str(ROOT / "tools" / "make_fixtures.py"), "--seed", str(seed),
                    "--out", str(out)], check=True, capture_output=True)
    worst = 0
    for reading in ("part1", "corrected"):
        ns = argparse.Namespace(reading=reading, fixtures=str(out))
        worst = max(worst, cmd_all(ns))
    return worst


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="CHA-BAGAN OPS AI - Observe stage")
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("load", help="show what a scenario fixture holds")
    pl.add_argument("scenario")
    pl.add_argument("--reading", choices=["part1", "corrected"])
    ps = sub.add_parser("sli", help="honest SLI, exclusions, both paths, burn ladder, budget")
    ps.add_argument("scenario")
    ps.add_argument("--reading", choices=["part1", "corrected"])
    ps.add_argument("--objective", type=float, help="override the objective, e.g. 0.99")
    ps.add_argument("--fill", choices=["sustained", "clean_prior"], help="long-window assumption")
    ps.add_argument("--disable", action="append", metavar="RULE", help="switch an exclusion rule off")
    ps.add_argument("--json", action="store_true")
    pa = sub.add_parser("all", help="run A-H against the organizer's acceptance cases")
    pa.add_argument("--reading", choices=["part1", "corrected"])
    pa.add_argument("--fixtures", help="a fixtures directory, e.g. one regenerated with another seed")
    pw = sub.add_parser("why", help="attribution: cause, evidence, ruled out, blast radius, severity")
    pw.add_argument("scenario")
    pw.add_argument("--reading", choices=["part1", "corrected"])
    pz = sub.add_parser("shuffle", help="Seed Shuffle: regenerate the data with a new seed and re-check")
    pz.add_argument("--seed", type=int)
    args = p.parse_args(argv)
    try:
        return {"load": cmd_load, "sli": cmd_sli, "all": cmd_all, "shuffle": cmd_shuffle, "why": cmd_why}[args.cmd](args)
    except (KeyError, ValueError) as exc:
        print(c(f"error: {exc}", RED), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
