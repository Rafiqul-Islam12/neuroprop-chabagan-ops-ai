"""Observe stage: one call that answers "is the SLO actually burning?".

Pipes and Filters: this stage takes a TelemetryBundle and an SLOConfig and
returns a typed ObserveReport. It can end the chain with a recorded reason
(nothing user-visible is wrong).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.impact import Anomaly, detect_anomalies
from core.models import TelemetryBundle
from core.sli.burn import BurnEvaluation, evaluate_burn
from core.sli.config import SLOConfig
from core.sli.engine import DualPathSLI, compute_sli
from core.sli.exclusions import build_rules


@dataclass
class ObserveReport:
    scenario: str
    service: str
    sli: DualPathSLI
    burn: BurnEvaluation
    naive_burn: float
    continue_chain: bool
    stop_reason: str | None
    notes: list[str] = field(default_factory=list)
    anomalies: list[Anomaly] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "service": self.service,
            "sli": self.sli.as_dict(),
            "burn": self.burn.as_dict(),
            "naive_burn": self.naive_burn,
            "continue_chain": self.continue_chain,
            "stop_reason": self.stop_reason,
            "notes": self.notes,
            "anomalies": [a.as_dict() for a in self.anomalies],
        }


def observe(bundle: TelemetryBundle, cfg: SLOConfig, service: str = "payments-api") -> ObserveReport:
    if service not in cfg.services:
        raise KeyError(f"no SLO configured for service {service!r}")
    slo = cfg.services[service]
    rules = build_rules(cfg.exclusions)
    sli = compute_sli(bundle, rules, cfg.metric_names)
    main = sli.primary
    burn = evaluate_burn(main.errors, main.total, bundle.window_seconds, slo, cfg.ladder,
                         cfg.long_window_fill, bundle.requests_per_second)
    naive = main.raw_error_rate / slo.allowed_error_rate
    notes = list(burn.notes)
    if sli.metrics.total and not sli.agree:
        notes.append(
            f"request path and metric path disagree: {main.errors}/{main.total} vs "
            f"{sli.metrics.errors}/{sli.metrics.total}; review the exclusion labels")
    if bundle.errata:
        notes.append(f"errata: {bundle.errata}")

    anomalies = detect_anomalies(bundle, main)
    if burn.pages or burn.tickets:
        cont, reason = True, None
        top = cfg.ladder[0]
        if burn.pages and burn.single_window_burn < top.factor:
            fired = ", ".join(str(t) for t in burn.fired_tiers)
            days = slo.window_days / burn.single_window_burn if burn.single_window_burn else 0
            notes.append(
                f"pages on a slower tier ({fired}), not tier {top.tier}: a {burn.single_window_burn:.1f}x "
                f"burn would empty the {slo.window_days}-day budget in about {days:.1f} days")
    elif main.errors and burn.single_window_burn >= 1:
        cont = True
        reason = None
        if burn.seconds_to_page is not None:
            notes.append(f"no tier pages yet; if the current rate holds, tier paging in about "
                         f"{burn.seconds_to_page} s")
    elif anomalies:
        cont = True
        reason = None
        notes.append("the user-visible indicator is inside the objective, but excluded or partial "
                     "traffic is unhealthy: " + "; ".join(a.detail for a in anomalies))
    else:
        cont = False
        reason = (f"user-visible error rate {main.error_rate:.2%} is inside the "
                  f"{slo.objective:.2%} objective (burn {burn.single_window_burn:.2f}x); "
                  f"nothing user-visible to page on")
        if naive >= cfg.ladder[0].factor:
            reason += f" - the naive dashboard reading would have paged at {naive:.0f}x"
    if burn.tickets and not burn.pages:
        notes.append("ticket tier(s) " + ", ".join(str(t.tier) for t in burn.tiers if t.fires) +
                     " fire: recorded as a ticket, not a page")
    return ObserveReport(bundle.scenario, service, sli, burn, naive, cont, reason, notes, anomalies)
