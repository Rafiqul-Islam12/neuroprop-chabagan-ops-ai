"""R3: blast radius, internal vs user-visible split, retry amplification, severity.

Also the second lens on the Observe stage: excluded traffic is not forgotten.
Canary health, shed rate and single-replica health are watched as anomalies,
so a failing canary or one crashed pod still raises a (SEV-2) incident even
when the user-visible indicator is fine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.models import TelemetryBundle
from core.sli.engine import SLIResult

CANARY_FAIL_THRESHOLD = 0.05     # a canary failing more than 5% of its requests
SHED_THRESHOLD = 0.05            # more than 5% of edge requests shed by the limiter


@dataclass
class Anomaly:
    kind: str                    # canary_failing | shedding | pod_unready | upstream_down
    scope: str
    detail: str
    evidence: list[str]

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def detect_anomalies(bundle: TelemetryBundle, req: SLIResult) -> list[Anomaly]:
    out: list[Anomaly] = []
    eff = {e.rule_id: e for e in req.effects}
    can = eff.get("canary-route")
    if can and can.removed_total:
        rate = can.removed_errors / can.removed_total
        if rate >= CANARY_FAIL_THRESHOLD:
            routes = bundle.context.get("active_canary_routes", [])
            where = routes[0]["route"] if routes else "the canary route"
            out.append(Anomaly("canary_failing", f"canary subset ({where})",
                               f"canary fails {rate:.0%} of its {can.removed_total:,} requests "
                               f"({can.removed_errors:,} users affected), excluded from the SLO",
                               [m.id for m in bundle.metrics if m.labels.get("rollout") == "canary"]))
    shed = eff.get("mesh-local-rate-limit")
    if shed and req.raw_total and shed.removed_total / req.raw_total >= SHED_THRESHOLD:
        out.append(Anomaly("shedding", "gateway-edge local rate limiter",
                           f"shed rate {shed.removed_total / req.raw_total:.1%} "
                           f"({shed.removed_total:,} of {req.raw_total:,} requests answered 429)",
                           [m.id for m in bundle.metrics if "rate_limit" in m.name]))
    for m in bundle.metrics:
        if m.name == "kube_pod_status_ready" and m.value == 0:
            out.append(Anomaly("pod_unready", f"Pod/{m.labels.get('pod')}",
                               f"pod {m.labels.get('pod')} is not ready", [m.id]))
        if m.name == "kube_deployment_status_replicas_ready" and m.value == 0:
            out.append(Anomaly("upstream_down", f"Deployment/{m.labels.get('deployment')}",
                               f"{m.labels.get('deployment')} has 0 ready replicas", [m.id]))
        if m.name == "up" and m.value == 0:
            out.append(Anomaly("upstream_down", f"job/{m.labels.get('job')}",
                               f"{m.labels.get('job')} is not answering scrapes", [m.id]))
    return out


@dataclass
class Impact:
    scope: str
    services: list[str]
    routes: list[dict[str, Any]]
    user_visible: dict[str, Any]
    internal: dict[str, Any]
    amplification: dict[str, Any] | None
    side_lens: list[dict[str, Any]]
    not_included: list[str]

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _metric(bundle, suffix):
    return next((m for m in bundle.metrics if m.name.endswith(suffix)), None)


def blast_radius(bundle: TelemetryBundle, req: SLIResult, attribution: dict[str, Any] | None,
                 anomalies: list[Anomaly]) -> Impact:
    cause = (attribution or {}).get("cause") or {}
    mode = (attribution or {}).get("failure_mode")
    upstream = (attribution or {}).get("upstream")
    edge = [s for s in ("gateway-edge", "payments-api") if s in bundle.edge_services]

    if cause.get("kind") == "workload":
        scope, services = "pod", [cause["object"]]
    elif mode == "GENUINE" and "canary" in (cause.get("object", "") + cause.get("field", "")):
        scope, services = "subset:canary", [f"{upstream} (canary subset)"]
    elif mode == "RL":
        scope, services = "edge-limiter", ["gateway-edge"]
    else:
        scope = "edge"
        services = edge + ([upstream] if upstream and upstream not in edge else [])

    # Routes: user-visible failures per route at the edge
    edge_reqs = [r for r in bundle.requests if r.service in bundle.edge_services]
    per: dict[str, list[int]] = {}
    for r in edge_reqs:
        if r.attempt_number > 1 or r.is_canary or r.mesh_rejected:
            continue
        p = per.setdefault(r.route, [0, 0])
        p[0] += 1
        p[1] += int(r.failed)
    routes = [{"route": k, "requests": v[0], "errors": v[1], "error_rate": v[1] / v[0] if v[0] else 0}
              for k, v in sorted(per.items())]

    # Internal (attempt-level) vs user-visible
    attempts = len(edge_reqs)
    failed_attempts = sum(1 for r in edge_reqs if r.failed)
    internal = {"attempts": attempts, "failed_attempts": failed_attempts,
                "error_rate_over_attempts": failed_attempts / attempts if attempts else 0,
                "error_rate_over_requests": failed_attempts / req.total if req.total else 0}

    amp = None
    rq_total, rq_retry = _metric(bundle, "upstream_rq_total"), _metric(bundle, "upstream_rq_retry")
    retries_seen = sum(1 for r in edge_reqs if r.attempt_number > 1)
    if (rq_total and rq_retry) or retries_seen:
        total_c = rq_total.value if rq_total else attempts
        retry_c = rq_retry.value if rq_retry else retries_seen
        user_err = req.errors or 1
        amp = {
            "counters": {"upstream_rq_total": total_c, "upstream_rq_retry": retry_c,
                         "ids": [m.id for m in (rq_total, rq_retry) if m]},
            # Part I reading: ratio of the internal to the user-visible error rate
            "part1_factor": (failed_attempts / req.total) / req.error_rate if req.error_rate else None,
            # Section 17 item 4 (corrected) readings
            "attempts_per_failed_request": failed_attempts / user_err,
            "load_amplification": total_c / (total_c - retry_c) if total_c > retry_c else None,
            "budget_charged_on": "user-visible requests, not attempts",
        }

    side = [a.as_dict() for a in anomalies]
    not_inc = ["services that only share a namespace, team or reverse dependency",
               "off-edge services (settlement-service, notification-service, fx-rates-cache)"]
    return Impact(scope, services, routes,
                  {"requests": req.total, "errors": req.errors, "error_rate": req.error_rate},
                  internal, amp, side, not_inc)


def severity(burn, impact: Impact, attribution: dict[str, Any] | None,
             anomalies: list[Anomaly]) -> tuple[str, str]:
    """Explainable severity (statement Section 8 allows a formula if it respects
    the distinctions): never from how loud a service is, always from impact."""
    status = (attribution or {}).get("status")
    fast = (burn.seconds_to_page is not None and burn.seconds_to_page <= 300
            and burn.single_window_burn >= 14.4)
    if status == "declined":
        return "UNATTRIBUTED", (f"user-visible burn {burn.single_window_burn:.1f}x, but the evidence does not "
                                f"support a specific cause; human review requested")
    if impact.scope in ("pod", "subset:canary"):
        what = "one replica" if impact.scope == "pod" else "the canary subset"
        return "SEV-2", (f"degradation confined to {what} ({', '.join(impact.services)}); "
                         f"user-visible burn {burn.single_window_burn:.2f}x")
    if burn.pages:
        return "SEV-1", (f"user-visible requests burning {burn.single_window_burn:.1f}x, page tier(s) "
                         f"{', '.join(str(t.tier) for t in burn.tiers if t.fires and t.action == 'page')} "
                         f"fire (long AND short window)")
    if fast:
        return "SEV-1", (f"fast burn: short window {burn.single_window_burn:.0f}x and the long window "
                         f"crosses the page threshold in about {burn.seconds_to_page} s if it holds")
    if burn.single_window_burn >= 1 or any(t.fires for t in burn.tiers):
        return "SEV-2", (f"user-visible burn {burn.single_window_burn:.1f}x is below every page tier"
                         + ("; ticket tier fires" if any(t.fires for t in burn.tiers) else ""))
    return "SEV-3", "anomaly with no measured user-visible impact"
