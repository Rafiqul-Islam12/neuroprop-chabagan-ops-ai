# ADR 0004: Event sourcing, CQRS and a transactional outbox in one shared store

Status: accepted · Date: 2026-12-04

## Context
History, audit and agent trajectories must be rebuilt from events (Section 19); actions must never be lost or applied twice, even when an API instance or the worker dies (R17, 14A).

## Decision
Every state change is an append-only `DomainEvent` in SQLite (WAL). Incident views, trajectories, sagas and dashboards are projections (`core/incidents.project`). Actions are written to an outbox in the same transaction as the state change; a separate worker drains it; idempotency keys live in the same store, so any instance can serve any request and a replay returns the first result.

## Consequences
* Restart loses nothing; two instances share one database file locally.
* SQLite is enough for a local demo; the AuditStore port allows PostgreSQL later without touching the core.
