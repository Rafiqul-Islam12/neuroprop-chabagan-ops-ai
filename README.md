# Cha-bagan Ops AI

**Agentic AI incident commander for Kolapata Pay's service mesh** · AI Builders Hackathon 2026 · Team NeuroProp (Comilla University)

Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn, run by a bounded AI agent under human control.

* Measures the user-visible SLI honestly (exclusions explained, two independent paths, four burn tiers over 72 h).
* Attributes the failure to the exact object, field and change **by mechanism**, ranking candidates from Git, GitOps, Kubernetes audit and feature flags.
* Remediates through **Git as a Saga** (field-level revert PR, human approval + CI, merge, sync, verify, compensations), never fighting the GitOps controller.
* Proves it: cause removed vs symptom resolved, with the R8 evaluator and a hold period.
* The AI reads logs, judges intent, investigates with typed tools and explains; **rules decide the arithmetic and every safety guard; humans approve, edit, take over or stop it.**

## Run it locally (no Docker, no deployment)

Needs Python 3.11+, Node 18+ and Git. Optional: a free Groq or Gemini key, or Ollama.

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cd ui && npm install && cd ..
copy .env.example .env             # Linux/macOS: cp .env.example .env
```

**Full platform (R17: two API instances, balancer, separate worker, UI):**
```
python run_local.py
```
Open http://localhost:5173. Balancer status: http://localhost:8080/lb/status. Ctrl+C stops everything.

**Simple mode (one API):**
```
uvicorn app.api:app --reload --port 8000
cd ui && npm run dev
```

Tests: `python -m pytest -q` (102 tests: architecture, SLI, lifecycle, attribution, remediation, agent, Part II, API).

## Status

| Step | Scope | Label |
|---|---|---|
| R1-R6 | SLI, attribution, blast radius, ladder, idempotent actions, verification, closure | implemented (cluster simulated) |
| R7 | OpenTelemetry pipeline, injected faults, Collector outage in degraded mode | simulated in-process; real Collector config in `stack/` |
| R8 | 72 h evaluator: 4 tiers, counter resets, scrape gaps, latency and per-merchant SLIs, low-traffic guard, Occurrences vs Timeslices, OpenSLO + Prometheus export | implemented |
| R9 | Evidence by query (PromQL, LogQL, TraceQL strings), trace / log / label joins, orphan CLIENT spans, gaps, bounded query load | implemented |
| R10 | flags × reporter, four change sources, ranking by mechanism, author / merger / bot / service account | implemented |
| R11 | Git saga on a real local repository with compensations | implemented |
| R12 | cause removed vs symptom resolved, held load-shedding (scenario M) | implemented |
| R13 | own spans (request, stage, tool, LLM call), own SLO, dead-man's switch, three alerts | implemented |
| R14 | calibration, post-incident review, operator corrections reused | implemented |
| R15 | bounded agent, typed tools, trajectory, L0-L3, take over, kill switch, critic | implemented |
| R16 | five guardrail layers, scenarios Q and R | implemented |
| R17 | two API instances behind nginx or `tools/lb.py`, separate worker, shared store | implemented |

Scenario lab result in the sandbox: **28 / 28** (A-H, I-Q, 10 variants, R). See `docs/EVIDENCE.md`.

## Where to see each requirement in the UI

Home lists R1-R17 with links. **Judge tour** walks through every "judges should be able to see" item in checkpoint order.

| Page | Shows |
|---|---|
| Command center, SLI lab | R1-R3 on A-H, objective slider, exclusions |
| Forensics lab | the eight-stage chain on I-Q and variants: R7-R12 |
| Incidents | lifecycle, attribution, Git saga, critic, post-incident review |
| AI agent | trajectory replay, agent team, take over, R drill |
| Guardrails | five layers with counts, scenario Q and R |
| Scenario lab | run all A-R, acceptance matrix |
| Learn | calibration, corrections, reviews |
| Platform health | own SLO, alerts, worker, balancer, chaos panel |
| Control panel | objective, exclusions, adapter swap, autonomy, kill switch |

## AI approach (statement Section 7)

**Where AI is used.** One bounded agent per incident (`core/agent/`). It cannot touch anything directly: it chooses the next typed tool, the platform runs it, and every step is stored as an `agent_step` event (tool, arguments, why, input digest, result digest, guardrail verdict, latency, tokens).

| AI task | Tool | Input | Output (checked) |
|---|---|---|---|
| Read unstructured proxy logs | `interpret_logs` | Envoy log lines | failure mode from a fixed set + evidence IDs that must exist |
| Judge the intent of a change | `judge_intent` | diff, commit message, ownership | deliberate_emergency / likely_mistake / automated_rollout / routine / unclear + reasons |
| Correlate evidence into a claim | `propose_attribution` | the tools' findings | a claim the rules engine re-checks; disagreement goes to a human |
| Explain, or ask | narration, `ask_operator` | facts the rules produced | plain explanation with "what is not known", or one specific question |

**Where rules decide, never the model.** SLI, burn, budget arithmetic; attribution scoring; all eight safety guards; the incident State machine; approvals and closure.

**Bounds, enforced in code.** Tool allowlist by kind (read, reason, propose, write) and autonomy level (L0 observe, L1 suggest, L2 act with approval, L3 act within guardrails); budgets for steps, tool calls, tokens and seconds; loop detection; kill switch (every incident to L0 within one step); a human can take over an incident and hand it back.

**Output guardrail.** A model answer is used only if it is valid JSON of the right shape, cites evidence IDs that exist, uses the fixed vocabularies, and states no invented probability. A rejected answer is shown as rejected and the rules result stands.

**Model and adapters.** `config/agent.yaml` or the Control panel selects `rules` (deterministic, default, no key), `llm` (a chain of free models: Groq `llama-3.3-70b-versatile` -> Gemini `gemini-flash-latest` -> local Ollama `llama3.2:3b`, over stdlib HTTP, each with its own circuit breaker; the first that answers is used and every step records which model answered), or `fault` (replays `fixtures/agentic/llm-faults.json`). Without a key the llm adapter falls back to rules, labels every step `rules-fallback`, and `/ready` reports `degraded`.

**Limitations.** The model never sees secrets; log and commit text is passed inside `<untrusted>` tags. A free-tier model can be slow or rate limited; the platform keeps working on rules. Intent from text alone is often `unclear`, and the agent says so.

### Use a real model (optional)

Copy `.env.example` to `.env` and set any of: `GROQ_API_KEY` (console.groq.com), `GEMINI_API_KEY` (aistudio.google.com), or install Ollama and run `ollama pull llama3.2:3b` for an offline model. All three are free. Restart the API, then choose **LLM** in Control panel; it shows which model in the chain is answering. Never commit `.env`.

## What-if playground: test with your own values

Besides the 18 scenarios, **What-if playground** (menu: Prove it) lets anyone enter their own values: the failure mechanism (pool overflow, outlier ejection, upstream database, slow only, nothing wrong), how many payments fail and for how long, the change (Git commit, feature flag or kubectl patch; field, old and new value, minutes before the onset, author and merger, declared emergency), decoys (an app deploy, an unrelated recent commit), and hard cases (injected text in a commit and a log line, traces missing, Git history rewritten, a scrape gap, a merchant failing inside a healthy aggregate, Argo CD or Flux). `adapters/telemetry_synthetic.py` builds 72 h of telemetry and change events from those values in the same shape as the fixtures; the core does not know the data is synthetic. "Open incident + run the agent" then runs the full platform: incident, agent with hypothesis board and hooks, guardrails, critic and the Git saga. API: `GET /playground/defaults`, `POST /playground/run`.

## Agent: plan → act → reflect, hooks, workers

* **Plan → act → reflect** (`core/agent/reflect.py`): before the first tool the agent writes four competing hypotheses (config change, application deploy, upstream dependency, load shedding). After every tool it reflects: each hypothesis is supported, weakened, confirmed or ruled out, with the reason. The AI agent page shows the Hypothesis board changing step by step.
* **Lifecycle hooks** (`core/agent/hooks.py`): six hook points in every run — `run_start`, `pre_model`, `pre_tool`, `post_tool`, `on_reject`, `run_end`. Built-in hooks: secret-redaction, injection-watch, write-gate (blocks write tools inside the loop), budget-watch, evidence-index, audit, audit-reject, notify (Notification port: `data/notifications.jsonl`, optional Slack/Discord webhook via `NOTIFY_WEBHOOK_URL`). Turn them on or off in `config/hooks.yaml`; add your own in `hooks/` with a `register(bus)` function (example: `hooks/example_change_freeze.py`, enabled with `CHANGE_FREEZE=1`). A `pre_tool` hook can block a step; the trajectory records which hooks ran and what they said.
* **Workers**: `python run_local.py` starts two workers by default (`--workers N`). Each claims outbox items with `BEGIN IMMEDIATE` and a conditional update, so two workers never take the same action; each has its own heartbeat (dead-man's switch) shown on Platform health.

## Architecture

Hexagonal (ports and adapters). `core/` is stdlib-only; `tests/test_architecture.py` enforces it. Patterns: Pipes and Filters (`core/advanced/pipeline.py`), Strategy + Specification (exclusions, ladder policy, autonomy), Chain of Responsibility (`core/safety.py`), State (`core/lifecycle.py`), Command + Saga (`core/saga.py`), Transactional Outbox, Event Sourcing + CQRS (`core/incidents.py`), Anti-Corruption Layer (`adapters/telemetry_advanced.py`), Circuit Breaker (LLM chain, OTLP exporter), Observer (domain events).

Docs: `docs/adr/` (five ADRs), `docs/C4.md`, `docs/EVIDENCE.md`, `docs/DEMO.md`.

## Data and limitations

* Fixtures, acceptance cases and the telemetry stack come from `LotifurShabbir/pset_final`. All identities are synthetic; no secrets are committed (`.env.example` has placeholders only).
* No live cluster: Part I actions run on a simulated cluster; Part II Git remediation runs on a real local repository per incident (`data/gitops/`).
* The Collector is simulated in-process unless you run `stack/` with Docker and set `OTEL_EXPORTER_OTLP_ENDPOINT`.
* Part II ground truth is withheld by the organisers; calibration is measured against operator reviews.
