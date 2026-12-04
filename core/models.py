"""Domain records (statement Section 10).

Pure Python: this module must not import any framework, database driver,
HTTP client, LLM SDK or telemetry client (statement Section 19).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

BST = timezone(timedelta(hours=6), name="BST")


def parse_ts(value: str) -> datetime:
    """Parse an offset-aware ISO 8601 timestamp and normalise it to UTC."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp without UTC offset is ambiguous: {value!r}")
    return dt.astimezone(timezone.utc)


def to_bst(dt: datetime) -> str:
    """Display helper: Bangladesh Standard Time, UTC+6."""
    return dt.astimezone(BST).strftime("%Y-%m-%d %H:%M:%S BST")


@dataclass(frozen=True)
class Service:
    id: str
    owner: str
    edge_path: bool


@dataclass(frozen=True)
class RequestObservation:
    id: str
    timestamp: datetime
    route: str
    service: str
    outcome: str
    attempt_number: int
    is_canary: bool
    mesh_rejected: bool
    latency_ms: int

    @property
    def failed(self) -> bool:
        return self.outcome != "success"


@dataclass(frozen=True)
class MetricSeries:
    id: str
    name: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value: float


@dataclass(frozen=True)
class LogLine:
    id: str
    timestamp: datetime
    service: str
    level: str
    message: str
    trace_id: str | None


@dataclass(frozen=True)
class TraceSpan:
    id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    span_kind: str
    status_code: str
    attributes: dict[str, Any]


@dataclass(frozen=True)
class ConfigRevision:
    id: str
    repository: str
    path: str
    object_kind: str
    object_name: str
    field: str
    previous_value: str
    current_value: str
    commit_sha: str
    author: str
    committed_at: datetime
    message: str
    is_emergency: bool
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def object_ref(self) -> str:
        return f"{self.object_kind}/{self.object_name}"


@dataclass
class TelemetryBundle:
    """Everything one scenario window holds. Built by a telemetry adapter."""
    scenario: str
    title: str
    window_start: datetime
    window_end: datetime
    requests_per_second: float
    services: list[Service]
    context: dict[str, Any]
    requests: list[RequestObservation]
    metrics: list[MetricSeries]
    logs: list[LogLine]
    spans: list[TraceSpan]
    revisions: list[ConfigRevision]
    errata: str | None = None
    source: str = ""

    @property
    def window_seconds(self) -> float:
        return (self.window_end - self.window_start).total_seconds()

    def service(self, service_id: str) -> Service | None:
        return next((s for s in self.services if s.id == service_id), None)

    @property
    def edge_services(self) -> set[str]:
        return {s.id for s in self.services if s.edge_path}
