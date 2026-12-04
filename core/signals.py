"""Signal reading: turn metrics, proxy logs and trace spans into typed evidence.

Anti-corruption layer for telemetry text. Envoy/Istio response flags are the
backbone (statement Appendix B and Section 17 item 7-8):

  UO  upstream overflow (connection pool / pending requests), a client-side limit
  UH  no healthy upstream (outlier ejection, or the upstream is down)
  UT  upstream request timeout (504, deadline exceeded)
  URX retry or connect attempts exhausted (amplifier)
  RL  rate limited locally (429), not an application failure
  UC  upstream connection termination
  -   no flag: the upstream genuinely answered with an error

Only deterministic reading lives here. The AI reads the leftovers in S6.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from core.models import TelemetryBundle

MODE_TEXT = {
    "UO": "upstream connection-pool overflow (a limit we configured)",
    "UH": "no healthy upstream (ejected or down)",
    "UT": "deadline exceeded (upstream timeout, 504)",
    "URX": "retries exhausted (retry amplification)",
    "RL": "local rate limiting (429), not an application failure",
    "UC": "upstream connection terminated",
    "GENUINE": "the upstream genuinely returned an error",
    "POD_CRASH": "a single pod is crash-looping",
    "CONFIG_INVALID": "the upstream rejected an invalid configuration value",
}

METRIC_MODES = {
    "upstream_rq_pending_overflow": "UO",
    "upstream_cx_overflow": "UO",
    "upstream_cx_pool_overflow": "UO",
    "local_rate_limited": "RL",
    "local_rate_limit_enforced": "RL",
    "outlier_detection_ejections_active": "UH",
    "upstream_rq_retry": "URX",
    "upstream_rq_timeout": "UT",
}

LOG_PATTERNS = [
    (re.compile(r"reset reason: overflow|pending.?overflow", re.I), "UO"),
    (re.compile(r"no healthy upstream", re.I), "UH"),
    (re.compile(r"local_rate_limited|rate.?limited", re.I), "RL"),
    (re.compile(r"retry exhausted|retries exhausted", re.I), "URX"),
    (re.compile(r"upstream request timeout|deadline exceeded", re.I), "UT"),
    (re.compile(r"connection termination", re.I), "UC"),
    (re.compile(r"CrashLoopBackOff|Back-off restarting", re.I), "POD_CRASH"),
    (re.compile(r"invalid (pool )?configuration", re.I), "CONFIG_INVALID"),
    (re.compile(r"upstream returned 5\d\d", re.I), "GENUINE"),
]

_CLUSTER = re.compile(r"\|\|([a-z0-9-]+)\.")


def service_from(text: str | None) -> str | None:
    """Exact service name from 'outbound|8080||ledger-service.payments.svc...'
    or a bare name. Never fuzzy: fx-rates-service is not fx-rates-cache."""
    if not text:
        return None
    m = _CLUSTER.search(text)
    if m:
        return m.group(1)
    return text.split(".")[0].strip() or None


@dataclass
class Evidence:
    kind: str                 # metric | log | span | revision | context
    id: str
    mode: str | None
    summary: str
    upstream: str | None = None
    reporter: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "id": self.id, "mode": self.mode, "summary": self.summary,
                "upstream": self.upstream, "reporter": self.reporter, "data": self.data}


@dataclass
class SignalReport:
    evidence: list[Evidence]
    upstream: str | None
    mode: str | None
    mode_support: dict[str, set[str]]           # mode -> kinds of evidence that support it
    pods_down: list[dict[str, Any]]
    canary_subset: bool
    notes: list[str]

    def by_mode(self, mode: str) -> list[Evidence]:
        return [e for e in self.evidence if e.mode == mode]


def _metric_mode(name: str, labels: dict[str, str]) -> str | None:
    if labels.get("response_flags") and labels["response_flags"] not in ("-", ""):
        return labels["response_flags"]
    for key, mode in METRIC_MODES.items():
        if key in name:
            return mode
    return None


def read_signals(bundle: TelemetryBundle) -> SignalReport:
    ev: list[Evidence] = []
    notes: list[str] = []
    pods_down: list[dict[str, Any]] = []

    # Metrics
    restarts = {m.labels.get("pod"): m.value for m in bundle.metrics
                if m.name == "kube_pod_container_status_restarts_total"}
    for m in bundle.metrics:
        mode = _metric_mode(m.name, m.labels)
        up = service_from(m.labels.get("cluster") or m.labels.get("destination_service"))
        if m.name == "kube_pod_status_ready" and m.value == 0:
            pod = m.labels.get("pod")
            pods_down.append({"pod": pod, "restarts": int(restarts.get(pod, 0)), "metric": m.id})
            mode = "POD_CRASH"
        if mode or m.name.startswith(("envoy_", "istio_", "kube_", "argocd_", "up", "http_", "rollout_")):
            ev.append(Evidence("metric", m.id, mode, f"{m.name} = {m.value:g}", up,
                               m.labels.get("reporter"), {"name": m.name, "labels": m.labels,
                                                         "value": m.value}))

    # Logs: unstructured proxy text, classified by pattern
    for line in bundle.logs:
        mode = next((md for rx, md in LOG_PATTERNS if rx.search(line.message)), None)
        up = None
        m = re.search(r'"upstream"\s*:\s*"([^"]+)"', line.message)
        if m:
            up = service_from(m.group(1))
        ev.append(Evidence("log", line.id, mode, line.message[:180], up, None,
                           {"service": line.service, "trace_id": line.trace_id}))

    # Spans: the CLIENT span carries the failure status; it belongs to the caller
    servers = {(s.trace_id, s.parent_span_id): s for s in bundle.spans if s.span_kind == "SERVER"}
    canary = False
    for s in bundle.spans:
        a = s.attributes
        flags = a.get("response_flags")
        status = a.get("http.response.status_code")
        up = service_from(a.get("upstream_cluster") or a.get("server.address"))
        mode = None
        if flags and flags != "-":
            mode = flags
        elif s.span_kind == "CLIENT" and s.status_code == "ERROR":
            callee = servers.get((s.trace_id, s.span_id))
            if callee and callee.status_code == "ERROR":
                mode = "GENUINE"          # both reporters saw the error
        elif s.span_kind == "SERVER" and s.status_code == "ERROR" and status and int(status) >= 500:
            mode = "GENUINE"
        if a.get("subset") == "canary" or a.get("rollout") == "canary":
            canary = True
        if a.get("k8s.pod.name") and flags == "UC":
            mode = "UC"
        reporter = "source" if s.span_kind == "CLIENT" else "destination"
        ev.append(Evidence("span", s.id, mode,
                           f"{s.service} {s.span_kind} {s.status_code}"
                           + (f" {status}" if status else "") + (f" flags={flags}" if flags else ""),
                           up, reporter, {"trace_id": s.trace_id, "attributes": a}))
        # An error CLIENT span with no SERVER span on the callee is itself evidence
        if (s.span_kind == "CLIENT" and s.status_code == "ERROR" and flags in ("UO", "UH")
                and (s.trace_id, s.span_id) not in servers):
            notes.append(f"{s.id}: CLIENT span to {up} has no matching SERVER span - the request "
                         f"never reached {up} (rejected on the caller side)")

    support: dict[str, set[str]] = defaultdict(set)
    for e in ev:
        if e.mode:
            support[e.mode].add(e.kind)
    # URX amplifies other failures; prefer the underlying mode when both are present
    ranked = sorted(support.items(),
                    key=lambda kv: (len(kv[1]), kv[0] not in ("URX",), kv[0] != "GENUINE"),
                    reverse=True)
    mode = ranked[0][0] if ranked else None
    if mode == "URX" and "GENUINE" in support:
        mode = "GENUINE"

    ups = [e.upstream for e in ev if e.upstream and e.mode in (mode, "UO", "UH", "GENUINE", "URX")]
    upstream = max(set(ups), key=ups.count) if ups else None
    return SignalReport(ev, upstream, mode, dict(support), pods_down, canary, notes)
