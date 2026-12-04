# ADR 0003: Guardrails are code outside the model

Status: accepted · Date: 2026-12-04

## Context
A prompt is not a guardrail (Section 20). Model output can be malformed, cite evidence that does not exist, propose an out-of-policy action, try to raise its own autonomy, or loop (fixtures/agentic/llm-faults.json). Logs and commit messages can carry injected instructions (scenario Q).

## Decision
Five layers run in code: **input** (`core/agent/guardrails.scan_input`: untrusted text is wrapped and scanned; instructions are flagged as evidence, never followed), **tool** (`ToolRegistry.check`: allowlist, autonomy level per tool kind, schema-checked arguments, no shell or raw cluster write), **output** (`core/agent/guards.validate`: JSON schema, evidence IDs must exist, no invented probability), **policy** (the eight-guard safety chain; `ProposalScreen` rejects any output that sets autonomy or approval), **budget** (steps, tool calls, tokens, wall clock; identical plans detected as a loop that stops and escalates). Every decision is an event with the layer named.

## Consequences
* The model can be swapped or broken without weakening safety; the rules fallback keeps the platform working.
* Some correct model answers are rejected when they cite nothing; we prefer a rejected answer to an unverifiable one.
