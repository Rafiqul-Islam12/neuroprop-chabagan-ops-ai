"""SLO configuration as domain objects (R1: values live in configuration).

The core receives plain dicts; reading YAML happens in the app layer, so the
core stays free of file and parser libraries.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_DURATION = re.compile(r"^(\d+(?:\.\d+)?)([smhd])$")
_UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> float:
    m = _DURATION.match(str(text).strip())
    if not m:
        raise ValueError(f"bad duration {text!r}; use forms like 5m, 1h, 3d")
    return float(m.group(1)) * _UNIT[m.group(2)]


@dataclass(frozen=True)
class LadderTier:
    tier: int
    long: str
    short: str
    factor: float
    action: str = "page"

    @property
    def long_seconds(self) -> float:
        return parse_duration(self.long)

    @property
    def short_seconds(self) -> float:
        return parse_duration(self.short)


@dataclass(frozen=True)
class ExclusionConfig:
    id: str
    enabled: bool
    match: dict[str, Any]
    metric: dict[str, Any] = field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True)
class ServiceSLO:
    service: str
    objective: float
    window_days: int
    edge_path: bool = True
    measured_at: str = "gateway-edge"
    budgeting_method: str = "occurrences"

    @property
    def allowed_error_rate(self) -> float:
        return 1.0 - self.objective


@dataclass(frozen=True)
class SLOConfig:
    services: dict[str, ServiceSLO]
    exclusions: list[ExclusionConfig]
    ladder: list[LadderTier]
    long_window_fill: str          # "clean_prior" | "sustained"
    metric_names: dict[str, str]
    safety: dict[str, Any]

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "SLOConfig":
        services = {
            name: ServiceSLO(
                service=name,
                objective=float(s["objective"]),
                window_days=int(s.get("window_days", 30)),
                edge_path=bool(s.get("edge_path", True)),
                measured_at=s.get("measured_at", "gateway-edge"),
                budgeting_method=s.get("budgeting_method", "occurrences"),
            )
            for name, s in d["services"].items()
        }
        for s in services.values():
            if not 0 < s.objective < 1:
                raise ValueError(f"objective for {s.service} must be between 0 and 1, got {s.objective}")
        exclusions = [
            ExclusionConfig(
                id=e["id"],
                enabled=bool(e.get("enabled", True)),
                match=dict(e.get("match", {})),
                metric=dict(e.get("metric", {})),
                description=e.get("description", ""),
            )
            for e in d.get("exclusions", [])
        ]
        ladder = sorted(
            (LadderTier(**t) for t in d["burn_rate_ladder"]), key=lambda t: t.tier
        )
        fill = d.get("long_window_fill", "clean_prior")
        if fill not in ("clean_prior", "sustained"):
            raise ValueError("long_window_fill must be clean_prior or sustained")
        return SLOConfig(
            services=services,
            exclusions=exclusions,
            ladder=ladder,
            long_window_fill=fill,
            metric_names=dict(d.get("metric_names", {})),
            safety=dict(d.get("safety", {})),
        )

    def with_overrides(self, *, objective: float | None = None,
                       long_window_fill: str | None = None,
                       disabled_exclusions: set[str] | None = None) -> "SLOConfig":
        """Return a copy with judge-style changes applied (no re-ingest needed)."""
        services = self.services
        if objective is not None:
            services = {
                k: ServiceSLO(v.service, objective, v.window_days, v.edge_path,
                              v.measured_at, v.budgeting_method)
                for k, v in services.items()
            }
        exclusions = self.exclusions
        if disabled_exclusions:
            exclusions = [
                ExclusionConfig(e.id, e.enabled and e.id not in disabled_exclusions,
                                e.match, e.metric, e.description)
                for e in exclusions
            ]
        return SLOConfig(services, exclusions, self.ladder,
                         long_window_fill or self.long_window_fill,
                         self.metric_names, self.safety)
