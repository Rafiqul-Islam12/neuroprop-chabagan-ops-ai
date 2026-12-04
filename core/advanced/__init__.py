"""Part II domain records (stdlib only). Adapters translate fixtures into these."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any


@dataclass
class Series:
    id: str
    name: str
    kind: str                      # counter | gauge
    labels: dict[str, str]
    values: list[float | None]     # cumulative counters at 1-minute resolution; None = scrape gap


@dataclass
class Span:
    id: str
    trace_id: str
    span_id: str
    parent: str
    name: str
    kind: str                      # SERVER | CLIENT | INTERNAL
    service: str
    start: datetime
    end: datetime
    status_code: int               # OTLP status: 2 = error
    attrs: dict[str, Any]
    valid_traceparent: bool = True

    @property
    def ms(self) -> float:
        return (self.end - self.start).total_seconds() * 1000


@dataclass
class LogRec:
    id: str
    at: datetime
    service: str
    severity: str
    body: str
    trace_id: str
    attrs: dict[str, Any]


@dataclass
class Change:
    id: str
    source: str                    # git | gitops | k8s_audit | feature_flag
    at: datetime
    object: str
    field: str | None
    previous: Any
    current: Any
    author: str
    merged_by: str
    message: str
    ref: str
    signed: bool
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class AdvancedBundle:
    scenario: str
    title: str
    start: datetime
    step: int
    points: int
    context: dict[str, Any]
    notes: list[str]
    series: list[Series]
    spans: list[Span]
    logs: list[LogRec]
    changes: list[Change]
    boundary: dict[str, int]

    def at(self, i: int) -> datetime:
        return self.start + timedelta(seconds=self.step * i)

    def index(self, t: datetime) -> int:
        return int((t - self.start).total_seconds() // self.step)
