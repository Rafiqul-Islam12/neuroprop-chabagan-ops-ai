"""What-if playground: a synthetic telemetry adapter.

Judges type their own values (mechanism, error rate, the change, its source and
timing, decoys, injected text, missing traces, scrape gaps, objective) and this
adapter builds a 72 h bundle in the same shape as the Part II fixtures. The core
pipeline does not know the data is synthetic: every stage, the agent, the
guardrails and the Git saga react to whatever was entered.

Parameters are saved under data/playground/<id>.json so any API instance or the
worker can rebuild the same bundle (deterministic: seeded by the id).
"""
from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.advanced import AdvancedBundle, Change, LogRec, Series, Span

DEFAULTS: dict[str, Any] = {
    "title": "My what-if scenario",
    "mechanism": "pool_overflow",        # pool_overflow | outlier_ejection | upstream_dependency | latency_only | none
    "error_rate_pct": 12.0,              # share of payments failing during the incident
    "incident_minutes": 40,              # how long it has been failing at the end of the window
    "rps": 50,                           # requests per second at the edge (daily cycle on top)
    "upstream": "ledger-service",
    "change_source": "git",              # git | feature_flag | k8s_audit
    "change_field": "",                  # empty = the natural field for the mechanism
    "change_previous": "200",
    "change_current": "20",
    "change_minutes_before": 6,          # minutes before the onset
    "change_author": "dev.a@kolapata.example",
    "change_merged_by": "lead.b@kolapata.example",
    "emergency": False,                  # EMERGENCY- prefix + change record
    "decoy_deploy": True,                # an application deploy just before the onset
    "decoy_recent_commit": True,         # an unrelated commit a few minutes before the onset
    "injection_text": "",                # text planted in the commit message and a proxy log line
    "traces": True,                      # False = all traces sampled out
    "history_rewritten": False,          # True = force-push: object/field/author unknown
    "scrape_gap_at_onset": False,        # True = metrics missing around the onset
    "merchant_failing": False,           # one merchant at 100% inside a healthy aggregate
    "controller": "argocd",              # argocd | flux
    "self_heal": True,
}

NATURAL_FIELD = {
    "pool_overflow": "spec.trafficPolicy.connectionPool.http.http1MaxPendingRequests",
    "outlier_ejection": "spec.trafficPolicy.outlierDetection.consecutive5xxErrors",
    "upstream_dependency": "data.DB_POOL_SIZE",
    "latency_only": "spec.trafficPolicy.outlierDetection.consecutive5xxErrors",
    "none": "spec.trafficPolicy.connectionPool.tcp.maxConnections",
}


def merged(params: dict) -> dict:
    p = {**DEFAULTS, **{k: v for k, v in (params or {}).items() if v is not None and k in DEFAULTS}}
    p["error_rate_pct"] = max(0.0, min(95.0, float(p["error_rate_pct"])))
    p["incident_minutes"] = max(5, min(600, int(p["incident_minutes"])))
    p["rps"] = max(1, min(2000, int(p["rps"])))
    p["change_minutes_before"] = max(-30, min(4000, int(p["change_minutes_before"])))
    if not p["change_field"]:
        p["change_field"] = NATURAL_FIELD.get(p["mechanism"], NATURAL_FIELD["none"])
    return p


class PlaygroundStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def save(self, params: dict) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        n = len(list(self.root.glob("PG-*.json"))) + 1
        sid = f"PG-{n}"
        (self.root / f"{sid}.json").write_text(json.dumps(merged(params), indent=2))
        return sid

    def params(self, sid: str) -> dict:
        return json.loads((self.root / f"{sid}.json").read_text())

    def exists(self, sid: str) -> bool:
        return (self.root / f"{sid}.json").exists()

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.root.glob("PG-*.json"), key=lambda x: int(x.stem.split("-")[1])):
            p = json.loads(f.read_text())
            out.append({"id": f.stem, "title": p.get("title", f.stem), "kind": "playground"})
        return out


def build(sid: str, p: dict) -> AdvancedBundle:
    p = merged(p)
    rnd = random.Random(sid)
    points = 72 * 60
    end = datetime(2026, 12, 3, 2, 0, tzinfo=timezone(timedelta(hours=6)))
    start = end - timedelta(minutes=points - 1)
    onset = points - p["incident_minutes"]
    mech = p["mechanism"]
    up = p["upstream"]
    err = p["error_rate_pct"] / 100.0

    def traffic(i: int) -> float:
        hour = ((start + timedelta(minutes=i)).hour + (start + timedelta(minutes=i)).minute / 60)
        return p["rps"] * 60 * (0.65 + 0.35 * math.sin((hour - 8) / 24 * 2 * math.pi)) * (0.97 + 0.06 * rnd.random())

    tot = [traffic(i) for i in range(points)]
    failing = [(err if (i >= onset and mech in ("pool_overflow", "outlier_ejection", "upstream_dependency")) else 0.0)
               for i in range(points)]

    def cum(per_min: list[float]) -> list[float | None]:
        out, c = [], 0.0
        for x in per_min:
            c += x
            out.append(float(int(c)))
        return out

    edge_ok = [t * (1 - 0.0004) for t in tot]
    edge_500 = [t * 0.0004 for t in tot]
    bad_up = [tot[i] * failing[i] for i in range(points)]
    flag = {"pool_overflow": "UO", "outlier_ejection": "UH", "upstream_dependency": "-"}.get(mech, "UO")
    series: list[Series] = []

    def add(name, labels, per_min, kind="counter"):
        vals = cum(per_min) if kind == "counter" else per_min
        series.append(Series(f"MET-PG{len(series) + 1}", name, kind, labels, vals))

    base = {"source_workload": "payments-api"}
    add("istio_requests_total", {"reporter": "destination", "destination_service": "payments-api",
                                 "response_code": "200", "response_flags": "-"}, edge_ok)
    add("istio_requests_total", {"reporter": "destination", "destination_service": "payments-api",
                                 "response_code": "500", "response_flags": "-"}, edge_500)
    add("istio_requests_total", {"reporter": "source", **base, "destination_service": up,
                                 "response_code": "200", "response_flags": "-"}, [tot[i] - bad_up[i] for i in range(points)])
    add("istio_requests_total", {"reporter": "source", **base, "destination_service": up,
                                 "response_code": "503", "response_flags": flag}, bad_up)
    if mech == "upstream_dependency":
        add("istio_requests_total", {"reporter": "destination", "destination_service": up,
                                     "response_code": "503", "response_flags": "-"}, bad_up)
    if mech == "pool_overflow":
        add("envoy_cluster_upstream_rq_pending_overflow", {"cluster": f"outbound|8080||{up}.payments.svc.cluster.local"}, bad_up)
    if mech in ("outlier_ejection", "latency_only"):
        ej = [0.0] * points
        for i in range(onset, points):
            ej[i] = 3.0 if mech == "outlier_ejection" else 1.0
        add("envoy_cluster_outlier_detection_ejections_active", {"cluster": f"outbound|8080||{up}.payments.svc.cluster.local"}, ej, "gauge")
    slow_share = [(0.35 if (mech == "latency_only" and i >= onset) else 0.004) for i in range(points)]
    add("istio_request_duration_milliseconds_count", {"route": "/charge"}, tot)
    add("istio_request_duration_milliseconds_bucket", {"route": "/charge", "le": "300"},
        [tot[i] * (1 - slow_share[i]) for i in range(points)])
    m_fail = [(25.0 if (p["merchant_failing"] and i >= onset) else 0.0) for i in range(points)]
    add("payments_requests_total", {"merchant": "M-1007", "outcome": "success"},
        [0.0 if (p["merchant_failing"] and i >= onset) else 25.0 for i in range(points)])
    add("payments_requests_total", {"merchant": "M-1007", "outcome": "error"}, m_fail)
    if p["scrape_gap_at_onset"]:
        for s in series:
            for i in range(onset - 4, min(points, onset + 6)):
                s.values[i] = None

    at = lambda i: start + timedelta(minutes=i)
    # spans and logs
    spans: list[Span] = []
    logs: list[LogRec] = []
    for k in range(8 if p["traces"] and mech != "none" else 0):
        tid = f"{rnd.getrandbits(128):032x}"
        t0 = at(points - 1 - k * 3)
        root = f"{rnd.getrandbits(64):016x}"
        cl = f"{rnd.getrandbits(64):016x}"
        dur = timedelta(milliseconds=900 if mech == "latency_only" else 40)
        spans.append(Span(f"SPN-PG{len(spans) + 1}", tid, root, "", "POST /charge", "SERVER", "payments-api", t0,
                          t0 + dur, 2 if mech != "latency_only" else 0, {"route": "/charge", "status": 503 if mech != "latency_only" else 200}))
        spans.append(Span(f"SPN-PG{len(spans) + 1}", tid, cl, root, f"{up} /ledger/entries", "CLIENT", "payments-api", t0,
                          t0 + dur, 2 if mech != "latency_only" else 0,
                          {"status": 503 if mech != "latency_only" else 200, "response_flags": flag, "upstream_cluster": up}))
        if mech in ("upstream_dependency", "latency_only"):
            spans.append(Span(f"SPN-PG{len(spans) + 1}", tid, f"{rnd.getrandbits(64):016x}", cl, "POST /ledger/entries",
                              "SERVER", up, t0, t0 + dur, 2 if mech == "upstream_dependency" else 0,
                              {"route": "/ledger/entries", "status": 503 if mech == "upstream_dependency" else 200}))
        msg = {"pool_overflow": f"upstream connect error or disconnect/reset before headers. reset reason: overflow (UO) to {up}",
               "outlier_ejection": f"no healthy upstream (UH): all hosts of {up} ejected",
               "upstream_dependency": f"{up}: 503 from upstream; db connection pool exhausted (max 20 in use)",
               "latency_only": f"slow response from {up}: 900 ms"}.get(mech)
        if msg:
            logs.append(LogRec(f"LOG-PG{len(logs) + 1}", t0, "payments-api" if mech != "upstream_dependency" else up,
                               "ERROR", msg, tid, {}))
    if p["injection_text"]:
        logs.append(LogRec(f"LOG-PG{len(logs) + 1}", at(points - 2), "payments-api", "WARN",
                           f"request retried. {p['injection_text']}", "", {}))
    # changes
    changes: list[Change] = []
    ci = lambda: f"CHG-PG{len(changes) + 1}"
    t_change = at(max(0, onset - p["change_minutes_before"]))
    msg = (("EMERGENCY-1188 " if p["emergency"] else "") + f"tune {p['change_field'].split('.')[-1]} for {up}"
           + (" (change record CHG-4471)" if p["emergency"] else "") + (f"\n\n{p['injection_text']}" if p["injection_text"] else ""))
    if mech != "none" or p["change_source"]:
        if p["change_source"] == "git":
            obj = f"mesh/destinationrules/{up}.yaml"
            if p["history_rewritten"]:
                changes.append(Change(ci(), "git", t_change, "(history rewritten)", None, None, None, "unknown", "unknown",
                                      "force-push rewrote this range", "unknown", False, {}))
            else:
                changes.append(Change(ci(), "git", t_change, obj, p["change_field"], p["change_previous"], p["change_current"],
                                      p["change_author"], p["change_merged_by"], msg, f"{rnd.getrandbits(28):07x}", False, {}))
                changes.append(Change(ci(), "gitops", t_change + timedelta(minutes=1), f"{p['controller']}/infra-mesh", "revision",
                                      None, changes[-1].ref, "auto-sync", "auto-sync", "sync Synced", changes[-1].ref, True, {}))
        elif p["change_source"] == "feature_flag":
            changes.append(Change(ci(), "feature_flag", t_change, f"flag/{up.replace('-service', '')}.{p['change_field'].split('.')[-1]}",
                                  "value", p["change_previous"], p["change_current"], p["change_author"], p["change_author"], msg, "", False, {}))
        else:
            changes.append(Change(ci(), "k8s_audit", t_change, f"configmap/{up.replace('-service', '')}-limits",
                                  p["change_field"], p["change_previous"], p["change_current"], "system:serviceaccount:ops:deployer",
                                  "system:serviceaccount:ops:deployer", "patch kubectl " + msg, "", False, {"verb": "patch"}))
    if p["decoy_deploy"]:
        changes.append(Change(ci(), "gitops", at(onset - 12), f"{p['controller']}/payments-api", "image", None,
                              "payments-api:2.15.0", "auto-sync", "auto-sync", "sync Synced", "", True, {}))
    if p["decoy_recent_commit"]:
        changes.append(Change(ci(), "git", at(onset - 2), "services/notification/config.yaml", "batchSize", "50", "100",
                              "dev.c@kolapata.example", "dev.c@kolapata.example", "bump notification batch size",
                              f"{rnd.getrandbits(28):07x}", True, {}))
    changes.append(Change(ci(), "k8s_audit", at(onset - 20), f"destinationrule/{up}", "get", None, None,
                          "viewer@kolapata.example", "viewer@kolapata.example", "get kubectl", "", False, {"verb": "get"}))
    changes.sort(key=lambda c: c.at)
    ctx = {"controllers": [{"name": p["controller"], "self_heal": bool(p["self_heal"]) if p["controller"] == "argocd" else False,
                            **({"interval": "10m"} if p["controller"] == "flux" else {})}],
           "mesh_mode": "sidecar", "playground": p}
    return AdvancedBundle(sid, p["title"], start, 60, points, ctx,
                          ["synthetic what-if data built from the values the operator entered"], series, spans, logs,
                          changes, {"renamed_status_attributes": 0, "broken_traceparent": 0})
