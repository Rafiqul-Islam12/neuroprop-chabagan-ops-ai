"""R1: error budget and the multi-window, multi-burn-rate ladder.

burn rate = observed error rate / (1 - objective)   (statement Appendix C)

A fixture holds only a short data window (5 minutes in Part I). Windows longer
than the data need an assumption, and the statement asks us to state it
(Section 17, item 5). Two are supported, chosen in configuration:

  sustained    the observed error rate held for the whole window
               (Part I reading: 1h burn = 142x, tier 1 pages)
  clean_prior  traffic before the data window was healthy at the same rate
               (corrected reading: 1h burn = 11.8x, below 14.4x)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from core.sli.config import LadderTier, ServiceSLO


@dataclass
class WindowBurn:
    window: str
    seconds: float
    error_rate: float
    burn: float
    covered_by_data: bool


@dataclass
class TierDecision:
    tier: int
    factor: float
    action: str
    long: WindowBurn
    short: WindowBurn

    @property
    def fires(self) -> bool:
        return self.long.burn >= self.factor and self.short.burn >= self.factor

    @property
    def reason(self) -> str:
        lo = "≥" if self.long.burn >= self.factor else "<"
        sh = "≥" if self.short.burn >= self.factor else "<"
        return (f"tier {self.tier}: long {self.long.window} {self.long.burn:.1f}x {lo} {self.factor}x, "
                f"short {self.short.window} {self.short.burn:.1f}x {sh} {self.factor}x")


@dataclass
class BudgetStatus:
    objective: float
    window_days: int
    budget_requests: float
    consumed_requests: int
    consumed_fraction: float
    remaining_fraction: float


@dataclass
class BurnEvaluation:
    objective: float
    fill: str
    data_window_seconds: float
    single_window_burn: float
    tiers: list[TierDecision]
    budget: BudgetStatus
    seconds_to_page: float | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def pages(self) -> bool:
        return any(t.fires and t.action == "page" for t in self.tiers)

    @property
    def tickets(self) -> bool:
        return any(t.fires and t.action != "page" for t in self.tiers)

    @property
    def fired_tiers(self) -> list[int]:
        return [t.tier for t in self.tiers if t.fires]

    def as_dict(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "long_window_fill": self.fill,
            "single_window_burn": self.single_window_burn,
            "pages": self.pages,
            "tickets": self.tickets,
            "fired_tiers": self.fired_tiers,
            "seconds_to_page": self.seconds_to_page,
            "tiers": [{"tier": t.tier, "factor": t.factor, "fires": t.fires, "reason": t.reason, "action": t.action,
                       "long": t.long.__dict__, "short": t.short.__dict__} for t in self.tiers],
            "budget": self.budget.__dict__,
            "notes": self.notes,
        }


def _window(errors: int, total: int, data_s: float, win_s: float, fill: str,
            allowed: float, label: str) -> WindowBurn:
    if total == 0:
        return WindowBurn(label, win_s, 0.0, 0.0, win_s <= data_s)
    if win_s <= data_s or fill == "sustained":
        rate = errors / total
    else:
        # clean_prior: the same traffic rate before the data window, no errors.
        window_total = total * (win_s / data_s)
        rate = errors / window_total
    return WindowBurn(label, win_s, rate, rate / allowed, win_s <= data_s)


def evaluate_burn(errors: int, total: int, data_window_seconds: float,
                  slo: ServiceSLO, ladder: list[LadderTier], fill: str,
                  requests_per_second: float | None = None) -> BurnEvaluation:
    allowed = slo.allowed_error_rate
    observed = errors / total if total else 0.0
    tiers = [
        TierDecision(
            t.tier, t.factor, t.action,
            _window(errors, total, data_window_seconds, t.long_seconds, fill, allowed, t.long),
            _window(errors, total, data_window_seconds, t.short_seconds, fill, allowed, t.short),
        )
        for t in ladder
    ]
    # Error budget for the SLO window (occurrences method).
    rps = requests_per_second or (total / data_window_seconds if data_window_seconds else 0)
    budget_requests = allowed * slo.window_days * 86400 * rps
    consumed = errors / budget_requests if budget_requests else 0.0
    budget = BudgetStatus(slo.objective, slo.window_days, budget_requests, errors,
                          consumed, max(0.0, 1.0 - consumed))

    ev = BurnEvaluation(slo.objective, fill, data_window_seconds, observed / allowed,
                        tiers, budget)
    if fill == "clean_prior" and not ev.pages and observed > 0:
        ev.seconds_to_page = _seconds_to_first_page(errors, total, data_window_seconds,
                                                    ladder, allowed)
    for t in tiers:
        if not t.long.covered_by_data:
            ev.notes.append(
                f"{t.long.window} window is longer than the {int(data_window_seconds)} s of data; "
                f"assumption: {fill.replace('_', ' ')}")
            break
    return ev


def _seconds_to_first_page(errors, total, data_s, ladder, allowed) -> float | None:
    """If the current error rate continues, how long until a tier pages?"""
    if not errors or not total:
        return None
    rate_err = errors / data_s          # errors per second
    rate_tot = total / data_s           # requests per second
    observed_burn = (errors / total) / allowed
    best: float | None = None
    for t in ladder:
        if observed_burn < t.factor:    # the short window would never fire
            continue
        lw = t.long_seconds
        target_errors = t.factor * allowed * rate_tot * lw
        x = max(0.0, (target_errors - errors) / rate_err)
        x = min(x, max(0.0, lw - data_s))
        best = x if best is None else min(best, x)
    return None if best is None else math.ceil(best)
