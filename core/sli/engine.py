"""R1: the user-visible service level indicator, computed two independent ways.

Path 1 (requests): walk every request observation at the edge and apply the
exclusion rules. Path 2 (metrics): use the labelled counters only. The two
paths must agree; a platform that can read only one is not finished
(statement Appendix A.3).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.models import MetricSeries, TelemetryBundle
from core.sli.exclusions import ExclusionRule


@dataclass
class ExclusionEffect:
    rule_id: str
    enabled: bool
    removed_total: int
    removed_errors: int
    explanation: str
    # The indicator the platform would report if this one rule were switched off.
    error_rate_without: float | None = None
    note: str = ""


@dataclass
class SLIResult:
    path: str                       # "requests" | "metrics"
    raw_total: int
    raw_errors: int
    total: int
    errors: int
    effects: list[ExclusionEffect] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)

    @property
    def raw_error_rate(self) -> float:
        return self.raw_errors / self.raw_total if self.raw_total else 0.0

    @property
    def error_rate(self) -> float:
        return self.errors / self.total if self.total else 0.0

    @property
    def sli(self) -> float:
        return 1.0 - self.error_rate

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "raw": {"total": self.raw_total, "errors": self.raw_errors,
                    "error_rate": self.raw_error_rate},
            "user_visible": {"total": self.total, "errors": self.errors,
                             "error_rate": self.error_rate, "sli": self.sli},
            "exclusions": [e.__dict__ for e in self.effects],
            "notes": self.notes,
            "evidence_ids": self.evidence_ids,
        }


# --------------------------------------------------------------------------
# Path 1: request observations
# --------------------------------------------------------------------------

def _count(requests, rules: list[ExclusionRule]) -> tuple[int, int, dict[str, tuple[int, int]]]:
    """Apply enabled rules in order. A request removed by an earlier rule is
    not counted again by a later one, so per-rule counts never double-count."""
    total = errors = 0
    removed: dict[str, list[int]] = {r.id: [0, 0] for r in rules}
    active = [r for r in rules if r.enabled]
    for req in requests:
        hit = next((r for r in active if r.matches(req)), None)
        if hit is not None:
            removed[hit.id][0] += 1
            removed[hit.id][1] += int(req.failed)
            continue
        total += 1
        errors += int(req.failed)
    return total, errors, {k: (v[0], v[1]) for k, v in removed.items()}


def compute_from_requests(bundle: TelemetryBundle, rules: list[ExclusionRule]) -> SLIResult:
    edge = bundle.edge_services
    requests = [r for r in bundle.requests if r.service in edge]
    unknown = sorted({r.service for r in bundle.requests} - {s.id for s in bundle.services})
    raw_total = len(requests)
    raw_errors = sum(1 for r in requests if r.failed)
    total, errors, removed = _count(requests, rules)

    result = SLIResult("requests", raw_total, raw_errors, total, errors)
    if unknown:
        result.notes.append(f"unknown services left out and sent to review: {', '.join(unknown)}")
    for rule in rules:
        n_total, n_err = removed[rule.id]
        if rule.enabled:
            # Counterfactual: same rules, this one switched off.
            others = [r if r.id != rule.id else _disabled(r) for r in rules]
            t2, e2, _ = _count(requests, others)
            without = e2 / t2 if t2 else 0.0
            explanation = rule.explain(n_total)
        else:
            without = None
            # Show what it would remove, so a reviewer sees the consequence.
            would = sum(1 for r in requests if rule.matches(r))
            explanation = f"disabled (would remove {would:,} requests: {rule.condition_text})"
        result.effects.append(ExclusionEffect(rule.id, rule.enabled, n_total, n_err,
                                              explanation, without))
    return result


def _disabled(rule: ExclusionRule) -> ExclusionRule:
    return ExclusionRule(rule.id, False, rule.predicate, rule.condition_text,
                         rule.description, rule.metric)


# --------------------------------------------------------------------------
# Path 2: metric series
# --------------------------------------------------------------------------

def _select(series: list[MetricSeries], name: str, source: str) -> list[MetricSeries]:
    return [s for s in series if s.name == name and s.labels.get("source", source) == source]


def _granular(series: list[MetricSeries], base_keys: set[str]) -> list[MetricSeries]:
    """Prefer the labelled breakdown (rollout=…, status=…) over the aggregate."""
    detailed = [s for s in series if set(s.labels) - base_keys]
    return detailed or series


def compute_from_metrics(bundle: TelemetryBundle, rules: list[ExclusionRule],
                         metric_names: dict[str, str], source: str = "gateway-edge") -> SLIResult:
    total_name = metric_names.get("requests_total", "http_requests_total")
    error_name = metric_names.get("requests_errors", "http_requests_errors_total")
    base = {"service", "source"}
    t_all = _select(bundle.metrics, total_name, source)
    e_all = _select(bundle.metrics, error_name, source)
    if not t_all:
        r = SLIResult("metrics", 0, 0, 0, 0)
        r.notes.append(f"evidence unavailable: no {total_name} series at {source}")
        return r

    t_agg = [s for s in t_all if not set(s.labels) - base]
    e_agg = [s for s in e_all if not set(s.labels) - base]
    t_g = _granular(t_all, base)
    e_g = _granular(e_all, base)
    raw_total = int(sum(s.value for s in (t_agg or t_g)))
    raw_errors = int(sum(s.value for s in (e_agg or e_g)))

    total, errors = raw_total, raw_errors
    result = SLIResult("metrics", raw_total, raw_errors, 0, 0,
                       evidence_ids=[s.id for s in t_all + e_all])
    removals: dict[str, tuple[int, int]] = {}
    for rule in rules:
        spec = rule.metric
        if not spec or "label" not in spec:
            removals[rule.id] = (0, 0)
            continue
        key, value = spec["label"], str(spec["value"])
        rm_err = int(sum(s.value for s in e_g if str(s.labels.get(key)) == value))
        t_has_label = any(key in s.labels for s in t_g)
        if t_has_label:
            rm_tot = int(sum(s.value for s in t_g if str(s.labels.get(key)) == value))
        else:
            # Rejected requests appear in the error counter only (for example
            # status=429 from the local limiter); they are also part of total.
            rm_tot = rm_err if spec.get("counts_in_total", True) else 0
        removals[rule.id] = (rm_tot, rm_err)

    for rule in rules:
        rm_tot, rm_err = removals[rule.id]
        if rule.enabled:
            total -= rm_tot
            errors -= rm_err
    for rule in rules:
        rm_tot, rm_err = removals[rule.id]
        note = ""
        if not rule.metric:
            note = "edge counters count user requests, not attempts; nothing to remove on this path"
        if rule.enabled:
            t2, e2 = total + rm_tot, errors + rm_err
            without = e2 / t2 if t2 else 0.0
            spec = rule.metric
            expl = (f"removed {rm_tot:,} requests: label {spec['label']} = {spec['value']}"
                    if spec.get("label") else "removed 0 requests on the metric path")
        else:
            without = None
            expl = f"disabled (would remove {rm_tot:,} requests)"
        result.effects.append(ExclusionEffect(rule.id, rule.enabled, rm_tot, rm_err, expl,
                                              without, note))
    result.total, result.errors = total, errors
    return result


@dataclass
class DualPathSLI:
    requests: SLIResult
    metrics: SLIResult

    @property
    def agree(self) -> bool:
        if not self.metrics.total:
            return False
        return (self.requests.total == self.metrics.total
                and self.requests.errors == self.metrics.errors)

    @property
    def primary(self) -> SLIResult:
        return self.requests

    def as_dict(self) -> dict[str, Any]:
        return {"requests": self.requests.as_dict(), "metrics": self.metrics.as_dict(),
                "paths_agree": self.agree}


def compute_sli(bundle: TelemetryBundle, rules: list[ExclusionRule],
                metric_names: dict[str, str]) -> DualPathSLI:
    return DualPathSLI(compute_from_requests(bundle, rules),
                       compute_from_metrics(bundle, rules, metric_names))
