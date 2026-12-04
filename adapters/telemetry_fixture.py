"""Fixture adapter for the TelemetrySource port (Appendix A).

Reads the organizer's scenario files and translates them into domain records
(anti-corruption layer: the compact columnar form, offset timestamps and
string labels never leak into the core).
"""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.models import (ConfigRevision, LogLine, MetricSeries, RequestObservation, Service,
                         TelemetryBundle, TraceSpan, parse_ts)

READINGS = {"part1": "", "corrected": "corrected"}


class FixtureTelemetry:
    """TelemetrySource backed by fixtures/ (Part I) or fixtures/corrected/."""

    def __init__(self, root: str | Path = "fixtures", reading: str = "part1"):
        if reading not in READINGS:
            raise ValueError(f"reading must be one of {sorted(READINGS)}")
        self.root = Path(root)
        self.reading = reading
        self.name = f"fixture:{reading}"
        self.dir = self.root / READINGS[reading] if READINGS[reading] else self.root

    def list_scenarios(self) -> list[str]:
        return sorted(p.name.split("-")[1].split(".")[0]
                      for p in self.dir.glob("scenario-*.compact.json"))

    def path_for(self, scenario: str) -> Path:
        p = self.dir / f"scenario-{scenario.upper()}.compact.json"
        if not p.exists():
            # Unknown identifiers are reported, never substituted (Section 8).
            raise KeyError(f"unknown scenario {scenario!r}; available: {', '.join(self.list_scenarios())}")
        return p

    def load(self, scenario: str) -> TelemetryBundle:
        with self.path_for(scenario).open(encoding="utf-8") as fh:
            data = json.load(fh)
        return to_bundle(data, source=f"{self.name}:{scenario.upper()}")


def _requests(block: dict[str, Any], start) -> list[RequestObservation]:
    cols = block["columns"]
    idx = {c: i for i, c in enumerate(cols)}
    required = ["timestamp", "route", "service", "outcome", "attempt_number",
                "is_canary", "mesh_rejected", "latency_ms"]
    missing = [c for c in required if c not in idx]
    if missing:
        raise ValueError(f"request_observations missing columns: {missing}")
    out = []
    for n, row in enumerate(block["rows"], start=1):
        out.append(RequestObservation(
            id=f"REQ-{n:05d}",
            timestamp=start + timedelta(seconds=row[idx["timestamp"]]),
            route=row[idx["route"]],
            service=row[idx["service"]],
            outcome=row[idx["outcome"]],
            attempt_number=int(row[idx["attempt_number"]]),
            is_canary=bool(row[idx["is_canary"]]),
            mesh_rejected=bool(row[idx["mesh_rejected"]]),
            latency_ms=int(row[idx["latency_ms"]]),
        ))
    return out


_REV_FIELDS = set(ConfigRevision.__dataclass_fields__) - {"extra"}


def to_bundle(data: dict[str, Any], source: str = "") -> TelemetryBundle:
    window = data["window"]
    start, end = parse_ts(window["start"]), parse_ts(window["end"])
    ctx = data.get("context", {})
    services = [Service(s["id"], s.get("owner", "UNKNOWN"), bool(s.get("edge_path")))
                for s in ctx.get("services", [])]
    metrics = [MetricSeries(m["id"], m["name"], {k: str(v) for k, v in m.get("labels", {}).items()},
                            parse_ts(m["window_start"]), parse_ts(m["window_end"]), float(m["value"]))
               for m in data.get("metric_series", [])]
    logs = [LogLine(l["id"], parse_ts(l["timestamp"]), l["service"], l.get("level", ""),
                    l.get("message", ""), l.get("trace_id"))
            for l in data.get("log_lines", [])]
    spans = [TraceSpan(s["id"], s["trace_id"], s["span_id"], s.get("parent_span_id"), s["service"],
                       s.get("span_kind", ""), s.get("status_code", ""), dict(s.get("attributes", {})))
             for s in data.get("trace_spans", [])]
    revisions = []
    for r in data.get("config_revisions", []):
        known = {k: r[k] for k in _REV_FIELDS if k in r}
        known["committed_at"] = parse_ts(r["committed_at"])
        known["is_emergency"] = bool(r.get("is_emergency", False))
        revisions.append(ConfigRevision(**known, extra={k: v for k, v in r.items() if k not in _REV_FIELDS}))
    return TelemetryBundle(
        scenario=data.get("scenario", "?"),
        title=data.get("title", ""),
        window_start=start,
        window_end=end,
        requests_per_second=float(window.get("requests_per_second", 0)),
        services=services,
        context=ctx,
        requests=_requests(data["request_observations"], start),
        metrics=metrics,
        logs=logs,
        spans=spans,
        revisions=revisions,
        errata=data.get("errata"),
        source=source,
    )
