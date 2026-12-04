# ADR 0001: Hexagonal core with ports and adapters

Status: accepted · Date: 2026-12-04

## Context
The statement (Section 19) requires the domain core (SLO arithmetic, exclusions, attribution, safety chain, guardrails, lifecycle, audit model) to import no framework, database driver, HTTP client, LLM SDK, telemetry client, Git or Kubernetes library, and requires a live adapter swap during judging.

## Decision
`core/` is stdlib-only. Ports live in `core/ports.py` and `core/saga.py` (TelemetrySource, Clock, AuditStore, Reasoning, GitRemediation). Adapters live in `adapters/` and are chosen in `app/runtime.py` from `config/*.yaml`, `.env` and the Control panel. `tests/test_architecture.py` fails the build if the core imports an adapter or a third-party package.

## Consequences
* Swapping Reasoning (rules ↔ LLM chain ↔ fault) or Remediation (simulated cluster ↔ Git PR) is configuration only.
* Fixture adapters and live adapters share one contract, so replay tests and live runs exercise the same core.
* The core cannot "just call" a library; boundary translation (Anti-Corruption Layer) lives in `adapters/telemetry_advanced.py`.
