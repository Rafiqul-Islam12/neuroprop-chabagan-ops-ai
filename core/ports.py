"""Ports owned by the domain core (statement Section 19, hexagonal architecture).

The core depends only on these interfaces. Adapters in adapters/ implement them
and are chosen by configuration (config/adapters.yaml), so a port can be swapped
live during judging without a code change. More ports arrive in later steps:
LogQuery, TraceQuery, ChangeEvent, Remediation, Reasoning, Notification,
AuditStore and IncidentCommand.
"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from core.events import DomainEvent
from core.models import TelemetryBundle


@runtime_checkable
class TelemetrySource(Protocol):
    """Driven port: gives the core one scenario window of telemetry."""

    name: str

    def list_scenarios(self) -> list[str]: ...

    def load(self, scenario: str) -> TelemetryBundle: ...


@runtime_checkable
class Clock(Protocol):
    """Driven port: time comes from here, never from datetime.now() in the core."""

    def now(self) -> datetime: ...


@runtime_checkable
class AuditStore(Protocol):
    """Driven port: append-only event store. History is never rewritten."""

    def append(self, event: "DomainEvent") -> "DomainEvent": ...

    def events(self, entity_id: str | None = None, event_type: str | None = None,
               limit: int | None = None) -> list["DomainEvent"]: ...

    def next_id(self, prefix: str) -> str: ...

    def ping(self) -> bool: ...
