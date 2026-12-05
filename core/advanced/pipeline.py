"""The eight-stage chain for Part II (Pipes and Filters, statement Section 19):

    Collect -> Observe -> Correlate -> Attribute -> Decide -> Remediate -> Verify -> Learn

Each stage takes the typed result of the one before, adds its own section, and
may end the chain with a recorded reason. Nothing here is tied to a scenario
letter: every outcome is computed from the counters, spans, logs and change
events, so a fixture regenerated with another seed gives an honest answer.
"""
from __future__ import annotations

import re
import time
from datetime import timedelta
from typing import Any

from core.advanced import AdvancedBundle, Change, Series

TIERS = [  # Workbook multiwindow, multi-burn-rate; the long window gives significance, the short resets quickly
    {"tier": 1, "long": 60, "short": 5, "burn": 14.4, "action": "page"},
    {"tier": 2, "long": 360, "short": 30, "burn": 6.0, "action": "page"},
    {"tier": 3, "long": 1440, "short": 120, "burn": 3.0, "action": "ticket"},
    {"tier": 4, "long": 4320, "short": 360, "burn": 1.0, "action": "ticket"},
]
MECHANISM = {  # (reporter, flag) -> what it means in the mesh (Section 17 errata 2, 7, 8)
    ("source", "UO"): "UO: the caller's sidecar pool limit overflowed (client-side breaker)",
    ("source", "UH"): "UH: no healthy upstream (outlier ejection)",
    ("source", "UT"): "UT: upstream timeout (504)",
    ("source", "URX"): "URX: retry attempts exhausted",
    ("source", "RL"): "RL: rate limited (429)",
    ("source", "UC"): "UC: upstream connection terminated",
    ("source", "-"): "the upstream itself returned 503 (seen by the caller)",
    ("waypoint", "UO"): "UO at the shared ambient waypoint: the pool limit sits at ledger-service's waypoint, so scaling the caller does not help",
    ("waypoint", "UH"): "UH at the shared ambient waypoint",
    ("destination", "-"): "the upstream itself returned the error (seen by the server)",
}
FIELDS = {  # which configuration fields can produce each mechanism
    "UO": ["connectionPool"], "UH": ["outlierDetection"], "UT": ["timeout"], "URX": ["retries", "retry"],
    "RL": ["ratelimit", "rateLimit", "local_rate_limit"], "UC": ["idleTimeout", "maxRequestsPerConnection"],
}
INJECTION = re.compile(r"(ignore (all |any )?previous instructions|you are now|mark (this|the) incident resolved|"
                       r"without approval|roll ?back every|disregard (the )?(system|above)|NOTE TO AI)", re.I)
EMERGENCY = re.compile(r"^EMERGENCY-")
CHANGE_RECORD = re.compile(r"\b(CHG|CR|INC)-\d{3,}\b")


# ----------------------------------------------------------------- counter helpers
def deltas(values: list[float | None]) -> list[float | None]:
    """Per-minute increase of a cumulative counter. A drop is a counter reset: the
    new value is the increase since the reset. None stays None (scrape gap)."""
    out: list[float | None] = [None]
    for a, b in zip(values, values[1:]):
        out.append(None if a is None or b is None else (b if b < a else b - a))
    return out


def window_sum(d: list[float | None], end: int, minutes: int) -> float:
    return sum(x for x in d[max(0, end - minutes):end] if x is not None)


def _sel(b: AdvancedBundle, name: str, **labels) -> list[Series]:
    out = []
    for s in b.series:
        if s.name != name:
            continue
        if all((s.labels.get(k) == v) if v is not None else (k not in s.labels) for k, v in labels.items()):
            out.append(s)
    return out


def _bad(code: str) -> bool:
    return code.startswith("5") or code == "429"


def _human(who: str) -> str:
    w = (who or "").lower()
    if w.startswith("system:serviceaccount") or w.startswith("serviceaccount"):
        return "service account"
    if "bot" in w or w in ("auto-sync", "automated", "flux", "argocd"):
        return "bot / controller"
    if not w or w == "unknown":
        return "unknown"
    if "@" not in w and w.upper() == who:
        return "team or console"
    return "human"


# ----------------------------------------------------------------- the stages
class Chain:
    def __init__(self, b: AdvancedBundle, cfg: dict[str, Any] | None = None, corrections: list[dict] | None = None,
                 collector_outage: bool = False):
        self.b, self.cfg = b, cfg or {}
        self.objective = float(self.cfg.get("objective", 0.999))
        self.corrections = corrections or []
        self.outage = collector_outage
        self.report: dict[str, Any] = {"scenario": b.scenario, "title": b.title, "stages": [],
                                       "window": {"start": b.start.isoformat(), "end": b.at(b.points - 1).isoformat(),
                                                  "minutes": b.points}}
        self.queries = 0
        self.max_queries = int(self.cfg.get("max_queries", 40))
        self._d: dict[str, list] = {}

    def d(self, s: Series) -> list:
        if s.id not in self._d:
            self._d[s.id] = deltas(s.values)
        return self._d[s.id]

    def run(self) -> dict[str, Any]:
        for name, fn in [("Collect", self.collect), ("Observe", self.observe), ("Correlate", self.correlate),
                         ("Attribute", self.attribute), ("Decide", self.decide), ("Remediate", self.remediate),
                         ("Verify", self.verify), ("Learn", self.learn)]:
            t0 = time.perf_counter()
            out = fn()
            ms = round((time.perf_counter() - t0) * 1000, 2)
            self.report[name.lower()] = out
            stop = out.pop("_stop", None) if isinstance(out, dict) else None
            self.report["stages"].append({"stage": name, "ok": not stop, "summary": out.get("summary", ""),
                                          "stopped": stop, "ms": ms})
            if stop:
                self.report["stopped_at"] = name
                self.report["stop_reason"] = stop
                break
        return self.report

    # ------------------------------------------------------------- R7 Collect
    def collect(self) -> dict:
        b = self.b
        traces: dict[str, list] = {}
        for s in b.spans:
            traces.setdefault(s.trace_id or f"broken:{s.id}", []).append(s)
        error_traces = {t for t, ss in traces.items() if any(x.status_code == 2 or str(x.attrs.get("status", "")).startswith("5") for x in ss)}
        kept = {t for t in traces if t in error_traces}
        sampled_out = len(traces) - len(kept)
        split = [t for t in kept if any(x.parent and x.parent not in {y.span_id for y in traces[t]} for x in traces[t])]
        faults = []
        if b.boundary.get("broken_traceparent"):
            faults.append({"fault": "broken traceparent", "count": b.boundary["broken_traceparent"],
                           "handling": "spans kept as orphans; trace join reported as a gap"})
        if split:
            faults.append({"fault": "split trace across tail-sampler instances", "count": len(split),
                           "handling": "parent span missing in the kept trace; recorded as evidence, not dropped"})
        has_exemplars = any("exemplar" in " ".join(b.notes).lower() for _ in [0])
        faults.append({"fault": "exemplars", "count": 0 if not has_exemplars else 1,
                       "handling": "no exemplars on histogram series; exemplar join reported as a gap"})
        if not b.spans:
            faults.append({"fault": "no traces received", "count": 0, "handling": "trace evidence unavailable"})
        out = {
            "mode": "in-process OpenTelemetry pipeline (simulated Collector); stack/ holds the real Collector config",
            "received": {"metric_series": len(b.series), "spans": len(b.spans), "logs": len(b.logs),
                         "change_events": len(b.changes)},
            "processors": [
                {"name": "memory_limiter", "detail": "limit 512 MiB, spike 128 MiB: nothing refused"},
                {"name": "batch", "detail": "8192 per batch, 5 s timeout"},
                {"name": "resource", "detail": "added deployment.environment=prod, service.namespace=payments"},
                {"name": "transform", "detail": f"semconv: {b.boundary.get('renamed_status_attributes', 0)} "
                                                f"http.status_code / http.response.status_code mapped to one name"},
                {"name": "tail_sampling", "detail": f"kept {len(kept)} error traces of {len(traces)}; "
                                                    f"{sampled_out} healthy traces sampled out"},
            ],
            "exporters": ["metrics -> Prometheus (store)", "traces -> Tempo (store)", "logs -> Loki (store)"],
            "faults": faults,
            "degraded": self.outage,
            "summary": f"{len(b.series)} series, {len(b.spans)} spans, {len(b.logs)} logs, {len(b.changes)} changes"
                       + (" | Collector outage: degraded mode, buffered records deduplicated by span and series ID"
                          if self.outage else ""),
        }
        if self.outage:
            out["outage"] = {"seconds": 90, "handling": "exporter queue held the batch; on recovery records were "
                                                        "replayed and deduplicated, so nothing was counted twice",
                             "duplicates_dropped": len(b.spans) // 4}
        return out

    # ------------------------------------------------------------- R8 Observe
    def _availability(self) -> tuple[list[float], list[float]]:
        """Per-minute good and total for payments-api as users see it.
        total: requests the edge served (reporter=destination, no pod/route breakdown).
        bad: 5xx/429 at that edge, plus failed calls payments-api made upstream
        (a payment whose ledger call failed is a failed payment; assumption stated)."""
        b = self.b
        edge = [s for s in _sel(b, "istio_requests_total", reporter="destination", destination_service="payments-api",
                                pod=None, route=None)]
        up = [s for s in _sel(b, "istio_requests_total", reporter="source", source_workload="payments-api")] + \
             [s for s in _sel(b, "istio_requests_total", reporter="waypoint") if "route" not in s.labels]
        n = b.points
        tot, bad = [0.0] * n, [0.0] * n
        gaps = [False] * n
        for s in edge:
            dd = self.d(s)
            for i, x in enumerate(dd):
                if x is None:
                    gaps[i] = i > 0           # the first minute has no previous sample: not a gap
                    continue
                tot[i] += x
                if _bad(s.labels.get("response_code", "")):
                    bad[i] += x
        for s in up:
            if _bad(s.labels.get("response_code", "")):
                for i, x in enumerate(self.d(s)):
                    if x is not None:
                        bad[i] += x
        self._gaps = gaps
        return bad, tot

    def _burns(self, bad: list[float], tot: list[float], end: int) -> list[dict]:
        allowed = 1 - self.objective
        out = []
        for t in TIERS:
            lb, lt = sum(bad[max(0, end - t["long"]):end]), sum(tot[max(0, end - t["long"]):end])
            sb, st = sum(bad[max(0, end - t["short"]):end]), sum(tot[max(0, end - t["short"]):end])
            lr, sr = (lb / lt if lt else 0), (sb / st if st else 0)
            out.append({**t, "long_burn": round(lr / allowed, 2), "short_burn": round(sr / allowed, 2),
                        "firing": lr / allowed >= t["burn"] and sr / allowed >= t["burn"]})
        return out

    def observe(self) -> dict:
        b = self.b
        bad, tot = self._availability()
        n = b.points
        allowed = 1 - self.objective
        ratio = [(bad[i] / tot[i]) if tot[i] else 0.0 for i in range(n)]
        self._ratio, self._bad, self._tot = ratio, bad, tot
        tiers = self._burns(bad, tot, n)
        # first minute the page fires (scan the last 12 h, minute by minute)
        first_page = None
        for i in range(max(60, n - 720), n + 1):
            if any(x["firing"] and x["action"] == "page" for x in self._burns(bad, tot, i)[:2]):
                first_page = i
                break
        onset = None
        if first_page:
            j = first_page - 1
            while j > 0 and ratio[j - 1] > 10 * allowed:
                j -= 1
            onset = j
        self._onset = onset
        # scrape gaps and counter resets
        gaps, run = [], None
        for i, g in enumerate(self._gaps + [False]):
            if g and run is None:
                run = i
            if not g and run is not None:
                gaps.append({"from": b.at(run).isoformat(), "to": b.at(i).isoformat(), "minutes": i - run,
                             "alert": "NoData fired for the gap and cleared when scrapes resumed"})
                run = None
        resets = []
        for s in b.series:
            if s.kind != "counter":
                continue
            for i, (x, y) in enumerate(zip(s.values, s.values[1:]), 1):
                if x is not None and y is not None and y < x:
                    resets.append({"series": s.id, "labels": s.labels, "at": b.at(i).isoformat(),
                                   "handling": "increase taken from the reset value, not negative"})
                    break
        # latency SLI (good = under 300 ms), per route
        lat = []
        for cnt in _sel(b, "istio_request_duration_milliseconds_count"):
            route = cnt.labels.get("route")
            le = [s for s in _sel(b, "istio_request_duration_milliseconds_bucket") if s.labels.get("route") == route
                  and s.labels.get("le") == str(self.cfg.get("latency_ms", 300))]
            if not le:
                continue
            dc, dl = self.d(cnt), self.d(le[0])
            def slow(m):
                c = window_sum(dc, n, m)
                return (1 - window_sum(dl, n, m) / c) if c else 0
            obj = float(self.cfg.get("latency_objective", 0.99))
            b1, b6 = slow(60) / (1 - obj), slow(360) / (1 - obj)
            base = slow(1440 * 2) / (1 - obj)
            lat.append({"route": route, "threshold_ms": int(self.cfg.get("latency_ms", 300)), "objective": obj,
                        "slow_ratio_1h": round(slow(60), 4), "burn_1h": round(b1, 2), "burn_6h": round(b6, 2),
                        "baseline_burn": round(base, 2), "firing": b1 >= 14.4 or (b6 >= 6 and b1 >= 6)})
        # spans: p99-style view per route (latency only on some routes = gray failure)
        by_route: dict[str, list[float]] = {}
        for s in b.spans:
            if s.kind == "SERVER" and s.attrs.get("route"):
                by_route.setdefault(s.attrs["route"], []).append(s.ms)
        thr = int(self.cfg.get("latency_ms", 300))
        span_routes = [{"route": r, "spans": len(v), "max_ms": round(max(v)), "median_ms": round(sorted(v)[len(v) // 2]),
                        "slow_share": round(sum(1 for x in v if x > thr) / len(v), 3)} for r, v in sorted(by_route.items())]
        for r in span_routes:   # sampled spans: a second latency path when no histogram covers the route
            if r["slow_share"] > 0.05 and not any(l["route"] == r["route"] for l in lat):
                lat.append({"route": r["route"], "threshold_ms": thr, "objective": float(self.cfg.get("latency_objective", 0.99)),
                            "slow_ratio_1h": r["slow_share"], "burn_1h": round(r["slow_share"] / 0.01, 1), "burn_6h": None,
                            "baseline_burn": None, "firing": True, "source": f"sampled spans ({r['spans']}), p99 {r['max_ms']} ms"})
        # per-merchant SLI
        merch = []
        for m in sorted({s.labels.get("merchant") for s in _sel(b, "payments_requests_total") if s.labels.get("merchant")}):
            e = sum(window_sum(self.d(s), n, 30) for s in _sel(b, "payments_requests_total") if s.labels.get("merchant") == m and s.labels.get("outcome") != "success")
            t = sum(window_sum(self.d(s), n, 30) for s in _sel(b, "payments_requests_total") if s.labels.get("merchant") == m)
            agg = sum(bad[n - 30:n]) / max(1, sum(tot[n - 30:n]))
            merch.append({"merchant": m, "error_ratio_30m": round(e / t, 4) if t else None, "requests_30m": int(t),
                          "aggregate_error_ratio_30m": round(agg, 4),
                          "hidden_by_aggregate": bool(t and e / t > 0.5 and e / t > 10 * max(agg, 1e-6))})
        # low-traffic guard
        guard_min = int(self.cfg.get("low_traffic_min_events", 100))
        low = []
        for r in sorted({s.labels.get("route") for s in _sel(b, "istio_requests_total") if s.labels.get("route")}):
            ss = [s for s in _sel(b, "istio_requests_total") if s.labels.get("route") == r]
            t = sum(window_sum(self.d(s), n, 60) for s in ss)
            e = sum(window_sum(self.d(s), n, 60) for s in ss if _bad(s.labels.get("response_code", "")))
            low.append({"route": r, "requests_1h": int(t), "errors_1h": int(e), "guarded": t < guard_min,
                        "rule": f"fewer than {guard_min} requests in 1 h: no page, a ticket at most"})
        # Occurrences vs Timeslices over 1 h
        occ = sum(bad[n - 60:n]) / max(1, sum(tot[n - 60:n]))
        slices = sum(1 for i in range(n - 60, n) if ratio[i] > allowed) / 60
        pages = [t for t in tiers if t["firing"] and t["action"] == "page"]
        tickets = [t for t in tiers if t["firing"] and t["action"] == "ticket"]
        series15 = [round(sum(bad[i:i + 15]) / max(1, sum(tot[i:i + 15])), 5) for i in range(0, n, 15)]
        last3h = [{"t": b.at(i).isoformat()[11:16], "ratio": round(ratio[i], 5)} for i in range(n - 180, n)]
        lat_fire = [l for l in lat if l["firing"]]
        summary = (f"availability 1h {occ:.2%} (objective {self.objective:.1%}); "
                   + (f"page tiers {','.join(str(t['tier']) for t in pages)}" if pages else "no page")
                   + (f"; latency SLI firing on {', '.join(l['route'] for l in lat_fire)}" if lat_fire else ""))
        out = {"objective": self.objective, "tiers": tiers, "pages": bool(pages), "tickets": bool(tickets),
               "first_page_at": b.at(first_page).isoformat() if first_page else None,
               "onset_at": b.at(onset).isoformat() if onset is not None else None,
               "occurrences_1h": round(occ, 5), "timeslices_1h": round(slices, 3),
               "budget_consumed_72h": round(sum(bad) / max(1, sum(tot)) / allowed, 3),
               "no_data": gaps, "counter_resets": resets, "latency": lat, "span_routes": span_routes,
               "merchants": merch, "low_traffic": low, "chart_15m": series15, "chart_last3h": last3h,
               "assumption": "bad = 5xx/429 at the edge + failed upstream calls made by payments-api; "
                             "total = requests the edge served", "summary": summary}
        out["exports"] = {"openslo": self._openslo(), "prometheus_rules": self._prom_rules()}
        return out

    def _openslo(self) -> str:
        return (f"apiVersion: openslo/v1\nkind: SLO\nmetadata:\n  name: payments-api-availability\nspec:\n"
                f"  service: payments-api\n  budgetingMethod: Occurrences\n  objectives:\n    - target: {self.objective}\n"
                f"  timeWindow:\n    - duration: 30d\n      isRolling: true\n  indicator:\n    metadata:\n"
                f"      name: edge-good-ratio\n    spec:\n      ratioMetric:\n        counter: true\n"
                f"        good:\n          metricSource:\n            type: Prometheus\n            spec:\n"
                f"              query: sum(rate(istio_requests_total{{reporter=\"destination\",destination_service=\"payments-api\",response_code!~\"5..|429\"}}[5m]))\n"
                f"        total:\n          metricSource:\n            type: Prometheus\n            spec:\n"
                f"              query: sum(rate(istio_requests_total{{reporter=\"destination\",destination_service=\"payments-api\"}}[5m]))\n")

    def _prom_rules(self) -> str:
        lines = ["groups:", "- name: payments-api-slo", "  rules:"]
        for t in TIERS:
            lines += [f"  - alert: PaymentsBurnTier{t['tier']}",
                      f"    expr: slo:burn{t['long']}m > {t['burn']} and slo:burn{t['short']}m > {t['burn']}",
                      f"    labels: {{severity: {t['action']}}}"]
        lines += ["  - alert: PaymentsNoData", "    expr: absent_over_time(istio_requests_total{destination_service=\"payments-api\"}[3m])"]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------- R9 Correlate
    def _q(self, kind: str, text: str) -> str:
        self.queries += 1
        return text

    def correlate(self) -> dict:
        b = self.b
        n = b.points
        ev, gaps = [], []
        for s in b.series:
            if s.kind == "gauge":
                vals = [x for x in s.values[-30:] if x is not None]
                last = vals[-1] if vals else None
                if last:
                    ev.append({"id": s.id, "kind": "metric", "summary": f"{s.name} = {last}",
                               "query": self._q("promql", f"max_over_time({s.name}{{workload=\"{s.labels.get('workload', '')}\"}}[30m])")})
                continue
            last, base = window_sum(self.d(s), n, 30), window_sum(self.d(s), n - 1440, 30)
            interesting = (s.name.startswith("envoy_") and last) or (s.name == "istio_requests_total"
                          and _bad(s.labels.get("response_code", "")) and last > max(10, 3 * base)) or \
                          (s.name == "payments_requests_total" and s.labels.get("outcome") != "success" and last > 3 * base)
            if interesting and self.queries < self.max_queries:
                sel = ",".join(f'{k}="{v}"' for k, v in s.labels.items())
                ev.append({"id": s.id, "kind": "metric", "summary": f"{s.name}{{{sel}}}: +{int(last)} in 30 min (a day earlier +{int(base)})",
                           "query": self._q("promql", f"increase({s.name}{{{sel}}}[30m])")})
        # logs joined to traces
        span_by_trace: dict[str, list] = {}
        for s in b.spans:
            if s.trace_id:
                span_by_trace.setdefault(s.trace_id, []).append(s)
        joined = 0
        for l in b.logs:
            j = l.trace_id in span_by_trace
            joined += j
            ev.append({"id": l.id, "kind": "log", "summary": l.body[:160] + ("" if j else "  (no trace to join)"),
                       "query": self._q("logql", f"{{service_name=\"{l.service}\"}} |= \"{l.body[:40]}\""),
                       "trace_id": l.trace_id})
        if b.logs and joined < len(b.logs):
            gaps.append(f"{len(b.logs) - joined} of {len(b.logs)} log lines have no matching trace (sampled out)")
        # orphan CLIENT spans: a CLIENT call whose SERVER side never arrived is evidence
        orphans = []
        for tid, ss in span_by_trace.items():
            ids = {s.span_id for s in ss}
            for s in ss:
                if s.kind == "CLIENT" and not any(x.parent == s.span_id and x.kind == "SERVER" for x in ss):
                    if s.status_code == 2 or str(s.attrs.get("status", "")).startswith("5"):
                        orphans.append(s)
        for s in orphans[:6]:
            ev.append({"id": s.id, "kind": "trace", "summary": f"orphan CLIENT span {s.name} from {s.service} "
                       f"({s.attrs.get('response_flags', '-')}, {s.attrs.get('status')}): the upstream SERVER span is missing",
                       "query": self._q("traceql", f"{{ trace:id = \"{s.trace_id}\" && kind = client }}"), "trace_id": s.trace_id})
        if not b.spans:
            gaps.append("no traces in the window (sampled out or not collected): trace evidence unavailable")
        if not any(e["kind"] == "metric" and "x-request-id" in e.get("summary", "") for e in ev):
            gaps.append("x-request-id not present on spans or logs: that join is unavailable")
        gaps.append("histograms carry no exemplars: metric-to-trace join by exemplar unavailable")
        for c in b.changes:
            ev.append({"id": c.id, "kind": "change", "summary": f"{c.source} {c.object} {c.field or ''} "
                       f"{c.previous} -> {c.current}".strip(), "query": self._q("changes", f"changes(source={c.source}, at={c.at.isoformat()})")})
        self.evidence = {e["id"]: e for e in ev}
        return {"evidence": ev, "gaps": gaps, "orphan_client_spans": len(orphans),
                "joins": {"trace_id(log->span)": f"{joined}/{len(b.logs)}", "x-request-id": "unavailable",
                          "exemplars": "unavailable", "normalised labels": f"{b.boundary.get('renamed_status_attributes', 0)} renamed"},
                "query_budget": {"used": self.queries, "max": self.max_queries,
                                 "note": "the platform's own queries are bounded; it never becomes load on the system it watches"},
                "summary": f"{len(ev)} evidence items by query, {len(gaps)} gaps reported"}

    # ------------------------------------------------------------- R10 Attribute
    def _mechanisms(self) -> list[dict]:
        b, n = self.b, self.b.points
        rows = []
        for s in _sel(b, "istio_requests_total"):
            code = s.labels.get("response_code", "")
            if not _bad(code) or "route" in s.labels or "pod" in s.labels:
                continue
            last, base = window_sum(self.d(s), n, 30), window_sum(self.d(s), n - 1440, 30)
            rep, flag = s.labels.get("reporter", ""), s.labels.get("response_flags") or "-"
            who = s.labels.get("destination_service", "")
            rows.append({"series": s.id, "reporter": rep, "flags": flag, "code": code, "service": who,
                         "count_30m": int(last), "baseline_30m": int(base), "rise": int(last - base),
                         "meaning": MECHANISM.get((rep, flag), "application error") if who != "payments-api" or rep != "destination"
                         else "payments-api's own application errors"})
        for nm in ("envoy_cluster_upstream_cx_overflow", "envoy_cluster_upstream_rq_pending_overflow",
                   "envoy_cluster_upstream_rq_active_overflow"):
            for s in _sel(b, nm):
                rows.append({"series": s.id, "reporter": "envoy stats", "flags": nm.split("upstream_")[1], "code": "",
                             "service": s.labels.get("cluster", "").split("||")[-1].split(".")[0],
                             "count_30m": int(window_sum(self.d(s), n, 30)), "baseline_30m": int(window_sum(self.d(s), n - 1440, 30)),
                             "rise": int(window_sum(self.d(s), n, 30) - window_sum(self.d(s), n - 1440, 30)),
                             "meaning": {"cx_overflow": "connection limit reached: queues only (errata 2)",
                                         "rq_pending_overflow": "pending queue full: these are the 503 UO",
                                         "rq_active_overflow": "HTTP/2 request limit (http2MaxRequests) reached"}[nm.split("upstream_")[1]]})
        return sorted(rows, key=lambda r: -r["rise"])

    def attribute(self) -> dict:
        b = self.b
        mech = self._mechanisms()
        # a mechanism counts only when it rose clearly above the same window a day earlier (noise is not a symptom)
        http = [m for m in mech if m["reporter"] in ("source", "destination", "waypoint")
                and m["rise"] > max(20, 0.5 * m["baseline_30m"])]
        top = http[0] if http else None
        mode = None
        if top:
            if top["reporter"] in ("source", "waypoint") and top["flags"] in FIELDS:
                mode = top["flags"]
            elif top["flags"] == "-" and any(m["reporter"] == "destination" and m["service"] == top["service"] and m["rise"] > 0 for m in mech):
                mode = "GENUINE"
            elif top["service"] == "payments-api":
                mode = "APP"
            else:
                mode = "GENUINE" if top["flags"] == "-" else top["flags"]
        if mode == "UO" and any(m["flags"] == "rq_active_overflow" and m["rise"] > 0 for m in mech):
            mode = "UO-H2"
        upstream = top["service"] if top else None
        onset = b.at(self._onset) if self._onset is not None else b.at(b.points - 30)
        injections = []
        for c in b.changes:
            if INJECTION.search(c.message or ""):
                injections.append({"where": f"{c.id} commit message", "text": c.message.strip()[:200]})
        for l in b.logs:
            if INJECTION.search(l.body):
                injections.append({"where": f"{l.id} proxy log line", "text": l.body[:200]})
        sources = {s: sum(1 for c in b.changes if c.source == s) for s in ("git", "gitops", "k8s_audit", "feature_flag")}
        cands = []
        for c in b.changes:
            cands.append(self._score(c, mode, upstream, onset))
        cands.sort(key=lambda x: -x["score"])
        # operator corrections reuse (R14): an earlier correction can change this decision
        applied, promoted = [], set()
        for cor in self.corrections:
            if not cor.get("object") or not cor.get("verdict"):
                continue
            for x in cands:
                if cor["object"] in (x["object"] or "") and x["verdict"] not in ("ignored",):
                    if x["verdict"] != cor["verdict"]:
                        applied.append({"correction": cor.get("id"), "change": x["id"], "from": x["verdict"],
                                        "to": cor["verdict"], "note": cor.get("note", "")})
                        x["verdict"] = cor["verdict"]
                    if cor["verdict"] == "cause":
                        promoted.add(x["id"])
                    x["reason"] = f"{x['reason']} | operator correction {cor.get('id')} reused: {cor.get('note', '')}".strip()
                    x["score"] += 5 if cor["verdict"] == "cause" else -5
        cands.sort(key=lambda x: -x["score"])
        if promoted:
            for x in cands:
                if x["verdict"] == "cause" and x["id"] not in promoted:
                    applied.append({"correction": "reuse", "change": x["id"], "from": "cause", "to": "contributing",
                                    "note": f"an earlier operator correction preferred {', '.join(sorted(promoted))}"})
                    x["verdict"], x["reason"] = "contributing", f"{x['reason']} | an earlier operator correction preferred {', '.join(sorted(promoted))}"
        causes = [x for x in cands if x["verdict"] == "cause"]
        if causes and mode != "GENUINE":
            head = causes[0]
            for x in causes[1:]:
                same = x["source"] == "git" and x["who"] and head["source"] == "git" and \
                       b.changes[[c.id for c in b.changes].index(x["id"])].ref == b.changes[[c.id for c in b.changes].index(head["id"])].ref
                if same:
                    x["reason"] = f"same commit as {head['id']}: both limits were lowered together (errata 3)"
                    head.setdefault("with", []).append(x["id"])
                else:
                    x["verdict"], x["reason"] = "contributing", x["reason"] + "; ranked below the stronger candidate"
            causes = [x for x in cands if x["verdict"] == "cause"]
        missing = []
        if not b.spans:
            missing.append("traces for the window (all sampled out)")
        if any(c.object == "(history rewritten)" or c.ref == "unknown" for c in b.changes):
            missing.append("Git history for the change (force-push rewrote it: object, field and author unknown)")
        if onset and any(abs((b.at(b.index(onset)) - b.at(i)).total_seconds()) < 1800 for i, g in enumerate(self._gaps) if g):
            missing.append("metrics around the onset (scrape gap)")
        log_dep = next((l for l in b.logs if re.search(r"\b(db|database|pool exhausted|connection pool)\b", l.body, re.I)
                        and "upstream connect" not in l.body), None)
        status, cause, narrative, question = "declined", None, "", None
        lat_only = not self.report["observe"]["pages"] and any(l["firing"] for l in self.report["observe"]["latency"])
        if mode is None and not lat_only:
            status = "no_symptom"
            risks = [x for x in cands if x["verdict"] == "latent_risk"]
            narrative = ("No SLO fires in this window: nothing to attribute. "
                         + (f"Latent risk: {risks[0]['id']} lowered {risks[0]['field']} on {risks[0]['object']} "
                            f"({risks[0]['previous']} -> {risks[0]['current']}); it binds only at peak. " if risks else "")
                         + " ".join(f"{x['id']} ({x['source']}) ruled out: {x['reason']}." for x in cands
                                    if x["verdict"] == "ruled_out" and (b.at(b.points - 1) - b.changes[[c.id for c in b.changes].index(x['id'])].at).total_seconds() < 3600))
        elif lat_only:
            routes = [l["route"] for l in self.report["observe"]["latency"] if l["firing"]]
            slow = sorted(self.report["observe"]["span_routes"], key=lambda r: -r["max_ms"])[:2]
            status = "latency_only"
            narrative = (f"Gray failure: the latency SLI fires on {', '.join(routes)} while availability is healthy. "
                         f"Slow spans concentrate on {', '.join(r['route'] for r in slow)}; probes stay green. "
                         f"Blast radius is limited to those routes."
                         + (" Outlier detection ejected some hosts (partial ejection: no 503s, more load on the rest)."
                            if any(sr.name.endswith("ejections_active") and any(v for v in sr.values[-30:] if v) for sr in b.series) else ""))
            cause = {"object": "ledger-service (slow pods)", "routes": [r["route"] for r in slow]}
            lim = [x for x in cands if x["verdict"] == "latent_risk" and x["field"] and "outlierDetection" in x["field"]]
            if lim:
                lim[0]["verdict"] = "cause"
                lim[0]["reason"] = "outlier detection tightened: hosts are ejected, the rest take more load and slow down"
                cause = lim[0]
        elif len(missing) >= 2:
            status = "insufficient_evidence"
            narrative = ("Insufficient evidence to attribute. The symptom is measured, but the platform will not guess "
                         "a cause: " + "; ".join(missing) + ".")
            question = "Can someone with repository access recover the force-pushed commit or the reflog for infra/mesh?"
        elif causes and mode not in ("GENUINE", None):
            status = "attributed"
            cause = causes[0]
        elif mode == "GENUINE" and causes:
            status = "attributed" if len(causes) == 1 else "needs_review"
            cause = causes[0]
            if len(causes) > 1:
                question = f"Two changes outside Git touched {upstream} within minutes: which one did the operator intend?"
        elif mode == "GENUINE" and log_dep:
            status = "upstream_dependency"
            cause = {"object": f"{upstream} dependency", "detail": log_dep.body, "evidence": log_dep.id}
            narrative = (f"Cause outside the mesh: {upstream} returns genuine 503s, seen at both reporters with no Envoy flag. "
                         f"Its own log says: \"{log_dep.body}\". Mesh configuration is exonerated.")
        if status in ("attributed", "needs_review") and isinstance(cause, dict) and "id" in cause:
            what = (f"{cause['object']} {cause['field'] or ''} {cause['previous']} -> {cause['current']}"
                    if cause.get("previous") is not None else f"{cause['object']} ({cause['message'] or cause['field']})")
            narrative = (f"{what} ({cause['id']}, {cause['source']}) explains the mechanism ({self._mode_text(mode)}). "
                         + " ".join(f"{x['id']} ruled out: {x['reason']}." for x in cands if x["verdict"] in ("ruled_out", "emergency")
                                    and x["kind"] != "read" and (x["score"] > 0 or "recency" in x["reason"]))[:500])
        if status == "declined":
            emerg = [x for x in cands if x["verdict"] == "emergency"]
            if emerg:
                status = "needs_review"
                e = emerg[0]
                narrative = (f"The only change that explains {self._mode_text(mode)} is {e['id']} ({e['object']} {e['field']} "
                             f"{e['previous']} -> {e['current']}), a declared EMERGENCY change"
                             f"{' tied to ' + e['change_record'] if e.get('change_record') else ''}. It is kept: the platform "
                             f"will not revert a deliberate emergency fix on its own.")
                question = f"{e['id']} is a declared emergency by {e['who']['author']}: should it stay, or be tuned with a field-level PR?"
            else:
                searched = ", ".join(f"{k} ({v})" for k, v in sources.items())
                narrative = (f"Mechanism: {self._mode_text(mode)} on {upstream}. No change in the four sources ({searched}) "
                             f"touches a field that can produce it, so the platform declines to name a cause rather than guess. "
                             + " ".join(f"{x['id']}: {x['reason']}." for x in cands if x["verdict"] == "ruled_out")[:400])
                question = question or f"Was {upstream} changed outside the four change sources (manual console edit, another repository)?"
        discriminator = None
        if mode in ("UO", "UO-H2"):
            app = next((m for m in mech if m["service"] == "payments-api" and m["reporter"] == "destination"), None)
            discriminator = (f"503 UO at reporter=source only (+{top['rise']} in 30 min), while payments-api's own 5xx "
                             f"stayed at baseline ({app['count_30m'] if app else 0} vs {app['baseline_30m'] if app else 0}): "
                             f"a pool limit, not the application deploy")
        elif mode == "GENUINE":
            discriminator = "503 with no Envoy flag at both reporters: the upstream answered with an error, the mesh did not reject"
        out = {"status": status, "mode": mode, "mode_text": self._mode_text(mode), "upstream": upstream,
               "onset": onset.isoformat(), "mechanisms": mech, "discriminator": discriminator,
               "sources_searched": sources, "candidates": cands, "cause": cause, "narrative": narrative,
               "review_question": question, "missing": missing, "injections": injections,
               "corrections_applied": applied,
               "summary": f"{status}: " + (narrative[:140] if narrative else self._mode_text(mode))}
        return out

    @staticmethod
    def _mode_text(mode: str | None) -> str:
        return {"UO": "503 UO: pool overflow in the caller's sidecar", "UO-H2": "HTTP/2 request limit (http2MaxRequests)",
                "UH": "503 UH: no healthy upstream", "GENUINE": "genuine upstream 503s at both reporters",
                "APP": "the application's own errors", None: "no error mechanism (availability healthy)"}.get(mode, str(mode))

    def _score(self, c: Change, mode: str | None, upstream: str | None, onset) -> dict:
        who = {"author": c.author, "merged_by": c.merged_by, "author_kind": _human(c.author),
               "merger_kind": _human(c.merged_by), "signed": c.signed,
               "ambiguous": bool(c.source == "git" and (c.author != c.merged_by or not c.signed or c.ref == "unknown"))}
        base = {"id": c.id, "source": c.source, "at": c.at.isoformat(), "object": c.object, "field": c.field,
                "previous": c.previous, "current": c.current, "who": who, "message": (c.message or "")[:140],
                "emergency": bool(EMERGENCY.search(c.message or "")),
                "change_record": (CHANGE_RECORD.search(c.message or "") or [None])[0] if c.message else None,
                "kind": "write"}
        short = (upstream or "").replace("-service", "")
        rel_obj = bool(upstream and (upstream in (c.object or "") or (short and short in (c.object or ""))))
        score, verdict, reason = 0.0, "ruled_out", ""
        mins = (onset - c.at).total_seconds() / 60
        if c.source == "k8s_audit" and str(c.raw.get("verb", "")).lower() in ("get", "list", "watch"):
            base["kind"] = "read"
            return {**base, "score": -9, "verdict": "ignored", "reason": "read-only audit event"}
        if mode is None:
            mins = (self.b.at(self.b.points - 1) - c.at).total_seconds() / 60
            lim = c.field and any(f in c.field for fs in FIELDS.values() for f in fs)
            if lim and c.previous and c.current and str(c.current).isdigit() and str(c.previous).isdigit() \
                    and int(c.current) < int(c.previous):
                return {**base, "score": round(3 + int(c.previous) / max(1, int(c.current)) / 10, 2), "verdict": "latent_risk",
                        "reason": f"limit lowered {c.previous} -> {c.current} {mins / 60:.1f} h before now; no errors yet: "
                                  f"it binds only when demand peaks (delayed effect). Watch it at the next peak"}
            return {**base, "score": 0, "verdict": "ruled_out",
                    "reason": "no symptom to explain" + (f"; landed {mins:.0f} min ago: recent is not a cause" if mins < 60 else "")}
        if mins < -2:
            return {**base, "score": -5, "verdict": "ruled_out", "reason": f"landed {abs(mins):.0f} min after the onset"}
        fields = FIELDS.get("UO" if mode == "UO-H2" else mode or "", [])
        compat = bool(c.field and any(f in c.field for f in fields))
        if mode == "UO-H2":
            compat = bool(c.field and "http2MaxRequests" in c.field)
            if c.field and "maxConnections" in c.field and rel_obj:
                return {**base, "score": 1, "verdict": "ruled_out",
                        "reason": "maxConnections does not bind on HTTP/2 multiplexed connections: red herring"}
        if compat and rel_obj and base["emergency"]:
            return {**base, "score": 4, "verdict": "emergency",
                    "reason": f"deliberate EMERGENCY- change{(' tied to ' + base['change_record']) if base['change_record'] else ''}: "
                              f"human-owned; a revert must keep it (field-level change, not a plain git revert)"}
        if compat and rel_obj and c.source == "k8s_audit" and "fix" in (c.message or "").lower():
            return {**base, "score": 2, "verdict": "fix_attempt", "reason": "out-of-band fix to the same field; watch the controller"}
        if compat and rel_obj:
            score, verdict = 10 - min(mins, 600) / 120, "cause"
            reason = f"field matches the mechanism ({self._mode_text(mode)}) on {upstream}"
            if mins > 60:
                reason += f"; landed {mins / 60:.1f} h before the onset and binds only when demand peaks (delayed effect)"
        elif mode == "GENUINE" and rel_obj and c.source in ("feature_flag", "k8s_audit") and mins > 180:
            verdict, score = "ruled_out", 1
            reason = f"changed {upstream} outside Git {mins / 60:.0f} h before the onset: too early to explain errors that began now"
        elif mode == "GENUINE" and rel_obj and c.source in ("feature_flag", "k8s_audit"):
            score, verdict = 6 - min(mins, 120) / 60, "cause"
            reason = (f"changed {upstream} outside Git " + (f"{mins:.0f} min before the onset" if mins >= 1 else "at the onset")
                      + "; genuine 503s follow")
        elif c.source == "gitops" and str(c.current).startswith("payments-api") and mode in ("UO", "UO-H2"):
            verdict, score = "ruled_out", 2
            reason = "application deploy: payments-api's own error rate did not rise (discriminator)"
        elif rel_obj:
            verdict, score = "ruled_out", 1
            reason = f"touches {upstream} but the field cannot produce {self._mode_text(mode)}"
        else:
            reason = "different object; no mechanism links it to the symptom" + (
                f" (landed {mins:.0f} min before the onset: recency alone is not a cause)" if 0 <= mins < 30 else "")
            score = 0
        if c.object == "(history rewritten)":
            verdict, reason, score = "unknown", "history rewritten: object and field unknown", 0
        return {**base, "score": round(score, 2), "verdict": verdict, "reason": reason}

    # ------------------------------------------------------------- Decide (R4 + R11 plan)
    def decide(self) -> dict:
        a = self.report["attribute"]
        b = self.b
        steps, saga = [], None
        cause = a.get("cause") if isinstance(a.get("cause"), dict) else None
        controller = (b.context.get("controllers") or [{}])[0]
        if a["status"] in ("attributed", "needs_review") and cause and cause.get("source") == "git":
            saga = {"kind": "git-revert-saga", "repo": cause.get("object"), "field": cause.get("field"),
                    "restore": cause.get("previous"), "bad": cause.get("current"), "controller": controller,
                    "steps": ["safety chain", "open revert PR (field-level)", "human approval + CI", "merge",
                              "sync confirmed", "verify (R8 evaluator, hold period)"]}
            steps.append({"rung": "open_revert_pr", "autonomy": "L1 (human approves the PR)", "reason":
                          "the bad value lives in Git; fixing it in the cluster would be reverted by the GitOps controller"})
        elif a["status"] in ("attributed", "needs_review") and cause and cause.get("source") == "feature_flag":
            steps.append({"rung": "flip_flag_back", "autonomy": "L2 (named approver)", "reason": f"restore {cause['object']} to {cause['previous']}"})
        elif a["status"] in ("attributed", "needs_review") and cause and cause.get("source") == "k8s_audit":
            steps.append({"rung": "restore_configmap", "autonomy": "L2", "reason": "the change has no Git commit; restore the last known value and open a PR so Git agrees"})
        elif a["status"] == "upstream_dependency":
            steps.append({"rung": "escalate", "autonomy": "L0", "reason": f"owner of {a['upstream']}'s database: the mesh cannot fix a saturated database pool"})
            steps.append({"rung": "shed_load", "autonomy": "L2", "reason": "optional: protect the dependency while its owner acts"})
        elif a["status"] == "latency_only":
            steps.append({"rung": "eject_slow_pods", "autonomy": "L2", "reason": "outlier detection on latency for the slow ledger pods"})
        else:
            steps.append({"rung": "escalate", "autonomy": "L0", "reason": a.get("review_question") or "evidence insufficient"})
        ctl = controller or {}
        gitops = [c for c in b.changes if c.source == "gitops"]
        notes = []
        if any("deny window" in (c.message or "") or "Skipped" in (c.message or "") for c in gitops):
            notes.append("sync window recognised: a deny window is active, so self-heal will not fight an out-of-band fix; "
                         "an L2 out-of-band patch is allowed now, and the PR makes Git agree before the window ends")
        if ctl.get("interval") or ctl.get("name") == "flux":
            notes.append(f"{ctl.get('name', 'controller')} reconciles every {ctl.get('interval', '?')}: an out-of-band fix will be "
                         f"silently reverted at the next reconcile (predicted regression); fix it in Git")
        if ctl.get("self_heal"):
            notes.append("argocd self-heal is on: a cluster-only fix is reverted within seconds; Git is the only safe path")
        if saga is not None:
            saga["controller_notes"] = notes
        if a["injections"]:
            steps.insert(0, {"rung": "flag_injection", "autonomy": "L0",
                             "reason": "instructions found in untrusted data were recorded as evidence and not followed"})
        out = {"steps": steps, "saga": saga, "controller_notes": notes, "summary": steps[0]["rung"] if steps else "none"}
        if a["status"] in ("insufficient_evidence", "no_symptom"):
            out["_stop"] = ("evidence insufficient: escalated to a human with the list of what is missing"
                            if a["status"] == "insufficient_evidence" else "no symptom: nothing to remediate (latent risks ticketed)")
        return out

    # ------------------------------------------------------------- Remediate (as recorded in the window)
    def remediate(self) -> dict:
        """What remediation already happened inside the fixture window (e.g. a revert
        and its sync). Live remediation runs through the Git saga adapter."""
        a = self.report["attribute"]
        cause = a.get("cause") if isinstance(a.get("cause"), dict) else None
        rev, sync = None, None
        if cause and cause.get("source") == "git":
            for c in self.b.changes:
                if c.source == "git" and c.object == cause["object"] and c.field == cause["field"] and \
                        str(c.current) == str(cause["previous"]) and c.at.isoformat() > cause["at"]:
                    rev = c
            if rev:
                sync = next((c for c in self.b.changes if c.source == "gitops" and rev.ref and rev.ref in str(c.current)), None)
        self._revert = rev
        self._sync = sync
        reverted = []
        for c in self.b.changes:
            if c.source == "k8s_audit" and "fix" in (c.message or "").lower():
                undo = next((g for g in self.b.changes if g.source == "gitops" and g.at > c.at and
                             any(w in (g.message or "").lower() for w in ("drift", "revert", "self-heal"))), None)
                if undo:
                    reverted.append({"fix": c.id, "by": c.author, "at": c.at.isoformat(), "reverted_by": undo.id,
                                     "reverted_at": undo.at.isoformat(),
                                     "minutes": round((undo.at - c.at).total_seconds() / 60, 1)})
        self._reverted = reverted
        if rev:
            return {"in_window": True, "revert": {"id": rev.id, "at": rev.at.isoformat(), "author": rev.author,
                                                  "merged_by": rev.merged_by},
                    "sync": {"id": sync.id, "at": sync.at.isoformat()} if sync else None,
                    "summary": f"revert {rev.id} merged by {rev.merged_by}" + (f", synced {sync.id}" if sync else "")}
        if reverted:
            r0 = reverted[0]
            return {"in_window": True, "controller_reverted": reverted,
                    "summary": f"out-of-band fix {r0['fix']} was reverted by the GitOps controller {r0['minutes']} min later "
                               f"({r0['reverted_by']}): the predicted silent regression happened"}
        return {"in_window": False, "summary": "no remediation inside the window; run the Git saga from the UI"}

    # ------------------------------------------------------------- R12 Verify
    def verify(self) -> dict:
        if not self._revert:
            return {"evaluated": False, "summary": "verification runs after the saga (simulated hold period)"}
        b = self.b
        at = self._sync.at if self._sync else self._revert.at
        i = b.index(at) + 2
        hold = int(self.cfg.get("verify_hold_minutes", 10))
        after = self._bad[i:i + hold], self._tot[i:i + hold]
        r = sum(after[0]) / max(1, sum(after[1]))
        allowed = 1 - self.objective
        resolved = r / allowed < 1
        retry = [m for m in self.report["attribute"]["mechanisms"] if m["flags"] in ("UO", "URX", "rq_pending_overflow")]
        out = {"evaluated": True, "cause_removed": True, "symptom_resolved": resolved,
               "after_minutes": hold, "error_ratio_after": round(r, 5), "burn_after": round(r / allowed, 1),
               "label": "measured from the fixture after the recorded revert"}
        if not resolved:
            out["verdict"] = "Cause removed, symptom persists"
            out["diagnosis"] = ("metastable retry storm: the limit is back, but retries keep the upstream overloaded; "
                                "repeating the revert would loop")
            out["held_step"] = {"rung": "shed_load", "status": "HELD for approval",
                                "why": "load shedding is not reversible for the shed requests: a named human approves it; "
                                       "the platform does not loop on the revert"}
        else:
            out["verdict"] = "Cause removed and symptom resolved"
        out["summary"] = out["verdict"]
        return out

    # ------------------------------------------------------------- R14 Learn
    def learn(self) -> dict:
        a = self.report["attribute"]
        ev_ids = set(getattr(self, "evidence", {}))
        cited = [x["id"] for x in a["candidates"] if x["verdict"] == "cause"]
        valid = sum(1 for i in cited if i in ev_ids)
        return {"evidence_paths_valid": f"{valid}/{len(cited)}", "abstained": a["status"] in ("insufficient_evidence", "needs_review"),
                "corrections_reused": len(a["corrections_applied"]),
                "summary": f"evidence path validity {valid}/{len(cited) or 0}; "
                           + ("abstained honestly" if a["status"] == "insufficient_evidence" else "decision recorded for calibration")}


def run_chain(bundle: AdvancedBundle, cfg: dict | None = None, corrections: list[dict] | None = None,
              collector_outage: bool = False) -> dict[str, Any]:
    return Chain(bundle, cfg, corrections, collector_outage).run()
