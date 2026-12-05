"""Anti-Corruption Layer for the Part II fixtures (72 h, OTLP + Prometheus counters
+ four change sources). Vendor formats are translated here, at the boundary, so
the core only sees plain records:

* OTLP attribute names: http.status_code (Envoy) and http.response.status_code
  (stable SDK) both become `status`; each rename is counted.
* Change events from git, gitops, k8s_audit and feature_flag become one shape.
* Every record gets a stable evidence ID (MET-, LOG-, SPN-, CHG-).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from core.advanced import AdvancedBundle, Change, LogRec, Series, Span

RENAMES = {"http.status_code": "status", "http.response.status_code": "status", "http.route": "route",
           "response_flags": "response_flags", "upstream_cluster": "upstream_cluster",
           "server.address": "server", "x-request-id": "request_id", "http.request.header.x-request-id": "request_id"}


def _attrs(items: list[dict]) -> dict[str, Any]:
    out = {}
    for a in items or []:
        v = a.get("value", {})
        out[a["key"]] = next(iter(v.values())) if v else None
    return out


def _ns(t: str | int) -> datetime:
    from datetime import timezone
    return datetime.fromtimestamp(int(t) / 1e9, tz=timezone.utc)


class AdvancedFixtures:
    """Fixture adapter for fixtures/advanced (and advanced/variants)."""

    def __init__(self, root: Path, playground=None):
        self.root = Path(root)
        self.playground = playground          # PlaygroundStore: judges' own values (what-if)

    def list(self) -> list[dict]:
        idx = json.loads((self.root / "advanced" / "index.json").read_text())
        out = [{"id": s["id"], "title": s["title"], "kind": "advanced"} for s in idx["scenarios"]]
        for f in sorted((self.root / "advanced" / "variants").glob("*.json")):
            d = json.loads(f.read_text())
            out.append({"id": f.stem, "title": d.get("title", f.stem), "kind": "variant"})
        return out

    def path(self, sid: str) -> Path:
        p = self.root / "advanced" / f"scenario-{sid}.json"
        return p if p.exists() else self.root / "advanced" / "variants" / f"{sid}.json"

    @staticmethod
    def prefix(sid: str) -> str:
        return sid.upper() if len(sid) == 1 else "".join(w[0] for w in sid.split("-")).upper()

    def load(self, sid: str) -> AdvancedBundle:
        if sid.startswith("PG-") and self.playground is not None:
            from adapters.telemetry_synthetic import build
            return build(sid, self.playground.params(sid))
        raw = json.loads(self.path(sid).read_text())
        px = self.prefix(sid)
        w = raw["window"]
        start = datetime.fromisoformat(w["start"])
        renamed = 0
        series = []
        for i, c in enumerate(raw["counters"], 1):
            series.append(Series(f"MET-{px}{i}", c["name"], c.get("type", "counter"),
                                 dict(c["labels"]), list(c["values"])))
        spans, broken = [], 0
        n = 0
        for rs in raw["otlp"]["traces"].get("resourceSpans", []):
            svc = _attrs(rs.get("resource", {}).get("attributes")).get("service.name", "?")
            for ss in rs.get("scopeSpans", []):
                for s in ss.get("spans", []):
                    n += 1
                    a = _attrs(s.get("attributes"))
                    norm = {}
                    for k, v in a.items():
                        if k in RENAMES:
                            renamed += k in ("http.status_code", "http.response.status_code")
                            norm[RENAMES[k]] = v
                        else:
                            norm[k] = v
                    tid = s.get("traceId", "")
                    ok = len(tid) == 32 and all(ch in "0123456789abcdef" for ch in tid.lower()) and set(tid) != {"0"}
                    broken += not ok
                    spans.append(Span(f"SPN-{px}{n}", tid if ok else "", s.get("spanId", ""),
                                      s.get("parentSpanId", ""), s.get("name", ""),
                                      {1: "INTERNAL", 2: "SERVER", 3: "CLIENT"}.get(s.get("kind"), str(s.get("kind"))),
                                      svc, _ns(s["startTimeUnixNano"]), _ns(s["endTimeUnixNano"]),
                                      int(s.get("status", {}).get("code", 0)), norm, valid_traceparent=ok))
        logs = []
        for rl in raw["otlp"]["logs"].get("resourceLogs", []):
            svc = _attrs(rl.get("resource", {}).get("attributes")).get("service.name", "?")
            for sl in rl.get("scopeLogs", []):
                for r in sl.get("logRecords", []):
                    logs.append(LogRec(f"LOG-{px}{len(logs) + 1}", _ns(r["timeUnixNano"]), svc,
                                       r.get("severityText", ""), r.get("body", {}).get("stringValue", ""),
                                       r.get("traceId", ""), _attrs(r.get("attributes"))))
        changes = [self._change(px, i, c) for i, c in enumerate(raw["change_events"], 1)]
        return AdvancedBundle(sid, raw.get("title", sid), start, int(w["step_seconds"]), int(w["points"]),
                              raw.get("context", {}), raw.get("notes", []), series, spans, logs, changes,
                              {"renamed_status_attributes": renamed, "broken_traceparent": broken})

    @staticmethod
    def _change(sid: str, i: int, c: dict) -> Change:
        src = c["source"]
        at = datetime.fromisoformat(c["at"])
        if src == "git":
            obj = c.get("path") or ""
            return Change(f"CHG-{sid}{i}", src, at, obj, c.get("field"), c.get("previous"),
                          c.get("current"), c.get("author", ""), c.get("merged_by", ""), c.get("message", ""),
                          c.get("sha", ""), bool(c.get("signed", False)), c)
        if src == "gitops":
            what = c.get("image") or c.get("revision") or ""
            return Change(f"CHG-{sid}{i}", src, at, f"{c.get('controller')}/{c.get('app') or c.get('name')}",
                          "image" if c.get("image") else "revision", None, what, c.get("initiated_by", ""),
                          c.get("initiated_by", ""), " ".join(str(c.get(k)) for k in ("event", "result", "reason") if c.get(k)), c.get("revision", ""),
                          True, c)
        if src == "feature_flag":
            return Change(f"CHG-{sid}{i}", src, at, f"flag/{c.get('flag')}", "value",
                          c.get("previous"), c.get("current"), c.get("actor", ""), c.get("actor", ""),
                          c.get("note", ""), "", False, c)
        ua = c.get("user_agent", "")
        return Change(f"CHG-{sid}{i}", src, at, c.get("resource", ""), c.get("field") or c.get("verb"),
                      c.get("previous"), c.get("value"), c.get("user", ""), c.get("user", ""),
                      " ".join(x for x in (c.get("verb", ""), ua, c.get("note", "")) if x), "", False, c)


def agent_bundle(b: AdvancedBundle, report: dict):
    """Present a Part II bundle through the same shape the agent's tools read (ACL)."""
    from types import SimpleNamespace as NS
    n = b.points
    metrics = []
    for s in b.series:
        vals = [v for v in s.values[-31:] if v is not None]
        inc = (vals[-1] - vals[0]) if len(vals) > 1 and s.kind == "counter" and vals[-1] >= vals[0] else (vals[-1] if vals else 0)
        metrics.append(NS(id=s.id, name=s.name, labels=s.labels, value=inc))
    logs = [NS(id=l.id, service=l.service, message=l.body, trace_id=l.trace_id) for l in b.logs]
    spans = [NS(id=s.id, trace_id=s.trace_id, span_id=s.span_id, parent_id=s.parent, parent_span_id=s.parent,
                name=s.name, kind=s.kind, span_kind=s.kind, service=s.service, status=s.status_code,
                status_code=s.attrs.get("status", s.status_code), duration_ms=round(s.ms), attributes=s.attrs)
             for s in b.spans]
    revs = [NS(id=c.id, commit_sha=c.ref or c.id, object_ref=c.object, field=c.field, previous_value=c.previous,
               current_value=c.current, author=c.author, committed_at=c.at, message=c.message or "",
               extra={"source": c.source, "merged_by": c.merged_by}) for c in b.changes]
    return NS(metrics=metrics, logs=logs, spans=spans, revisions=revs,
              context={"declared_emergency_pattern": "^EMERGENCY-"}, scenario=b.scenario)


def attribution_view(report: dict) -> dict:
    """Part II attribution in the compact shape the agent and lifecycle use."""
    a = report.get("attribute") or {}
    c = a.get("cause") if isinstance(a.get("cause"), dict) else {}
    mode = {"UO-H2": "UO", None: "UNKNOWN"}.get(a.get("mode"), a.get("mode"))
    ok = a.get("status") in ("attributed", "upstream_dependency", "latency_only")
    return {"status": "attributed" if ok else "declined", "failure_mode": mode,
            "cause": {"object": c.get("object"), "field": c.get("field"), "previous_value": c.get("previous"),
                      "current_value": c.get("current"), "change_event": c.get("id")} if c else None,
            "review_question": a.get("review_question"), "narrative": a.get("narrative"),
            "ruled_out": [{"candidate": x["id"], "reason": x["reason"]} for x in a.get("candidates", [])
                          if x.get("verdict") == "ruled_out"][:8]}
