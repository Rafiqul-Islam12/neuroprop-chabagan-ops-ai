# ADR 0005: A bounded agent with a free model chain and a rules fallback

Status: accepted · Date: 2026-12-04

## Context
The AI must be an agent, not a chatbot (R15), but a free hosted model can be slow, rate limited or down, and a demo cannot depend on it.

## Decision
One agent loop (`core/agent/runner.py`) chooses typed tools; roles are triage (rules), investigator (model), critic (rules verifier) and human. Reasoning is a port with three adapters: rules (deterministic), LLM (Groq → Gemini → local Ollama, each with its own circuit breaker, stdlib HTTP) and fault (replays llm-faults.json). If every model fails, rules answer and every step is labelled `rules-fallback`; `/ready` and the UI show degraded mode. Autonomy L0-L3 and the kill switch are enforced in code.

## Consequences
* The demo always works; the AI contribution is visible and explainable per step.
* Rules decide arithmetic, attribution scoring and safety, so a wrong model answer cannot cause an action.
