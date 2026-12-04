"""R13: the platform's own telemetry (traces, metrics, logs), its own SLO, a
dead-man's switch and the three Section 14B alerts.

Spans are kept in a bounded ring buffer and, when OTEL_EXPORTER_OTLP_ENDPOINT
is set, exported as OTLP/JSON to a real Collector (best effort, behind a
circuit breaker so an exporter outage never blocks the platform).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.request
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone

SPANS: deque = deque(maxlen=3000)
LOGS: deque = deque(maxlen=1000)
REQS: deque = deque(maxlen=5000)          # (ts, route, status, ms, instance)
COUNTS = {"requests": 0, "errors": 0, "llm_calls": 0, "tool_calls": 0, "stage_runs": 0}
_export = {"failures": 0, "open_until": 0.0, "sent": 0, "last_error": ""}
INSTANCE = os.environ.get("INSTANCE_NAME", "api-1")


def now() -> datetime:
    return datetime.now(timezone.utc)


def log(level: str, msg: str, **attrs):
    LOGS.append({"ts": now().isoformat(), "level": level, "msg": msg, "instance": INSTANCE, **attrs})


def record_span(name: str, start: float, ms: float, trace_id: str | None = None, parent: str = "",
                kind: str = "INTERNAL", **attrs) -> dict:
    sp = {"trace_id": trace_id or secrets.token_hex(16), "span_id": secrets.token_hex(8), "parent": parent,
          "name": name, "kind": kind, "start": start, "ms": round(ms, 2), "attrs": {**attrs, "instance": INSTANCE}}
    SPANS.append(sp)
    return sp


@contextmanager
def span(name: str, trace_id: str | None = None, parent: str = "", **attrs):
    t0 = time.time()
    p0 = time.perf_counter()
    holder = {"trace_id": trace_id or secrets.token_hex(16), "span_id": ""}
    try:
        yield holder
    finally:
        sp = record_span(name, t0, (time.perf_counter() - p0) * 1000, holder["trace_id"], parent, **attrs)
        holder["span_id"] = sp["span_id"]


def spans_from_report(report: dict, trace_id: str):
    """One span per stage of the eight-stage chain."""
    root = record_span("chain " + report.get("scenario", "?"), time.time(), sum(s.get("ms", 0) for s in report.get("stages", [])),
                       trace_id, kind="SERVER", scenario=report.get("scenario"))
    for s in report.get("stages", []):
        record_span(f"stage {s['stage']}", time.time(), s.get("ms", 0), trace_id, root["span_id"],
                    stopped=bool(s.get("stopped")))
        COUNTS["stage_runs"] += 1


def spans_from_run(run: dict, trace_id: str | None = None):
    """One span per agent step (tool call) and per model call."""
    tid = trace_id or secrets.token_hex(16)
    root = record_span(f"agent {run.get('run_id', '?')}", time.time(), sum(s.get("latency_ms", 0) for s in run.get("steps", [])),
                       tid, kind="INTERNAL", stop=run.get("stop_reason"))
    for s in run.get("steps", []):
        record_span(f"tool {s.get('tool')}", time.time(), s.get("latency_ms", 0), tid, root["span_id"],
                    guard=s.get("guard"), source=s.get("source"), tokens=s.get("tokens", 0))
        COUNTS["tool_calls"] += 1
        if s.get("source") == "llm":
            record_span("llm call", time.time(), s.get("latency_ms", 0), tid, root["span_id"], kind="CLIENT",
                        model=s.get("model"), tokens=s.get("tokens", 0))
            COUNTS["llm_calls"] += 1


def observe_request(route: str, status: int, ms: float):
    REQS.append((time.time(), route, status, ms, INSTANCE))
    COUNTS["requests"] += 1
    if status >= 500:
        COUNTS["errors"] += 1


def own_slo(window_s: int = 600) -> dict:
    cut = time.time() - window_s
    rs = [r for r in REQS if r[0] >= cut]
    n = len(rs)
    bad = sum(1 for r in rs if r[2] >= 500)
    lat = sorted(r[3] for r in rs)
    p95 = lat[int(0.95 * (n - 1))] if n else 0
    rate = n / window_s
    return {"window_minutes": window_s // 60, "requests": n, "errors": bad,
            "availability": round(1 - bad / n, 4) if n else 1.0, "objective": 0.99,
            "p95_ms": round(p95, 1), "latency_objective_ms": 500, "rate_rps": round(rate, 3),
            "method": "every API request through the middleware, wall-clock latency in this process, last 10 minutes",
            "ok": (not n or (1 - bad / n) >= 0.99) and p95 <= 500}


def export_pending():
    """Best-effort OTLP/JSON export to a Collector, if configured."""
    ep = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not ep or time.time() < _export["open_until"]:
        return
    batch = list(SPANS)[-200:]
    body = {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "cha-bagan-ops"}},
                                                           {"key": "service.instance.id", "value": {"stringValue": INSTANCE}}]},
                               "scopeSpans": [{"scope": {"name": "cha-bagan-ops"}, "spans": [
                                   {"traceId": s["trace_id"], "spanId": s["span_id"], "parentSpanId": s["parent"],
                                    "name": s["name"], "kind": 1, "startTimeUnixNano": str(int(s["start"] * 1e9)),
                                    "endTimeUnixNano": str(int((s["start"] + s["ms"] / 1000) * 1e9)),
                                    "attributes": [{"key": k, "value": {"stringValue": str(v)}} for k, v in s["attrs"].items()]}
                                   for s in batch]}]}]}
    try:
        req = urllib.request.Request(ep.rstrip("/") + "/v1/traces", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2).read()
        _export.update(failures=0, sent=_export["sent"] + len(batch), last_error="")
    except Exception as exc:  # noqa: BLE001 - exporter must never break the platform
        _export["failures"] += 1
        _export["last_error"] = str(exc)[:120]
        if _export["failures"] >= 2:
            _export["open_until"] = time.time() + 60


def exporter_status() -> dict:
    ep = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    return {"endpoint": ep or None, "mode": "OTLP/JSON to Collector" if ep else "in-process buffer (no Collector configured)",
            "sent": _export["sent"], "breaker": "open" if time.time() < _export["open_until"] else "closed",
            "last_error": _export["last_error"]}


def start_exporter():
    def loop():
        while True:
            time.sleep(10)
            export_pending()
    threading.Thread(target=loop, daemon=True).start()
