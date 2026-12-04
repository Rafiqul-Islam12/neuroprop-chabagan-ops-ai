# CHA-BAGAN OPS AI

**An agentic AI incident commander for a service mesh.** Team **NeuroProp** (Comilla University), AI Builders Hackathon 2026 Grand Finale.

> In a Sylhet tea garden the *sardar* runs the daily work, but the owner makes the big decisions. This platform does the same: a bounded AI agent operates inside code-enforced guardrails, and humans own every decision that matters.

`Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn`

Kolapata Pay and every service, person and record here are fictional (from the challenge statement).

---

## Status

| Step | Scope | State |
|---|---|---|
| S0 | Hexagonal skeleton, configuration, fixture loader, architecture test | implemented |
| S1 | R1: honest SLI with visible exclusions, two independent paths, multi-window burn ladder, error budget, Seed Shuffle | implemented, tested |
| S2 | HTTP API, event-sourced history (SQLite), incident State machine, persisted configuration, web UI (command center, observe lab, incidents, control panel, audit log) | implemented, tested |
| S3 | R2 attribution by mechanism with evidence, ruled-out alternatives and honest decline; R3 blast radius, retry amplification, severity; second lens on excluded traffic; human confirm, reject or correct | implemented, tested |
| S4 | R4-R6: recovery ladder, eight-guard safety chain, approvals with roles, idempotent actions through a transactional outbox and worker, simulated cluster, verification over a hold period, closure with budget, escalation with an evidence bundle | implemented (cluster and recovery simulated), tested |
| S5-S9 | scenario lab, agent, guardrails, Part II | proposed (in progress) |

Evidence labels follow statement Section 14D: *implemented*, *simulated*, *measured*, *proposed*.

## Run the platform (API + web UI)

Two terminals, from the project folder:

```bash
# terminal 1: API on http://localhost:8000 (Swagger at /docs)
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.api:app --reload --port 8000

# optional: a separate worker (start the API with WORKER_MODE=external)
python -m worker.run

# terminal 2: web UI on http://localhost:5173
cd ui
npm install
npm run dev
```

Data lives in `data/platform.db` (SQLite, WAL mode) and survives refresh and restart. Reset it from the Control panel ("Reset demo data") or with `POST /admin/reset`.

**Demo roles:** pick *SRE on call*, *Platform engineer*, *Service owner* or *Engineering manager* in the top bar; every human decision is recorded with that actor and role.

## Command line (S0-S1, Python only)

Requires Python 3.11+ (3.10 works). No database or Docker is needed yet.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m app.cli load A                     # what a scenario fixture holds
python -m app.cli sli A                      # honest SLI, exclusions, both paths, burn ladder, budget
python -m app.cli sli B                      # canary: naive 14.2% vs honest 0.7%
python -m app.cli sli B --reading corrected  # Section 17 reading: 0.07%, 0.7x
python -m app.cli sli A --objective 0.99     # change the objective, same stored data
python -m app.cli sli C --disable mesh-local-rate-limit   # see the consequence of a rule
python -m app.cli all                        # A-H against the organizer's acceptance cases
python -m app.cli shuffle                    # Seed Shuffle: new random data, same answers
python -m app.cli why A                      # cause, evidence, ruled out, blast radius, severity
pytest                                       # core, lifecycle and API tests
```

## How R1 is met

* **The indicator is computed, not copied.** Every request observation at the edge is read, and the exclusion rules from `config/slo.yaml` are applied in order (Strategy + Specification). Each rule explains itself, for example `removed 4,080 requests: is_canary = true`, and the platform shows the indicator it would report without that rule.
* **Two independent paths.** The same indicator is computed from the request observations and from the labelled metric counters (`rollout=canary`, `status=429`). The platform shows whether they agree.
* **Multi-window, multi-burn-rate ladder.** Four fixed tiers (1h/5m at 14.4x, 6h/30m at 6x, 1d/2h at 3x, 3d/6h at 1x); a tier fires only when its long and short windows both burn. The single-window burn is shown beside it.
* **Configuration, not constants.** Objective, budget window, ladder, exclusions and the long-window assumption live in `config/slo.yaml`. Changing the objective recomputes from the same stored data with no re-ingest (`--objective` shows it from the command line).

### Readings and assumptions we state (statement Section 17)

| Topic | `part1` reading | `corrected` reading |
|---|---|---|
| Data | `fixtures/` | `fixtures/corrected/` |
| Scenario B edge error rate | 181 / 25,920 = 0.70% (7x) | 18 / 25,758 = 0.07% (0.7x) |
| Windows longer than the 5-minute fixture | **sustained**: the observed rate held | **clean prior**: the same traffic before the window, no errors |
| Scenario A, tier 1 (1h) | 142x, pages | 11.8x, does not page yet; projected to page in about 66 s if the rate holds |

The default reading is set in `config/slo.yaml` (`reading:`) and can be overridden per run with `--reading`.

Under the `part1` reading, scenario B's 7x burn clears the slower tiers (6x, 3x, 1x), so the platform pages on tier 2 and says why: a 7x burn would empty the 30-day budget in about 4.3 days. Part I's text calls 0.7% "inside a 99.9% objective"; Section 17 item 1 corrects this, and the platform follows the arithmetic rather than the sentence.

## Architecture (hexagonal, statement Section 19)

```
core/        domain only: models, SLI engine, exclusions, burn ladder, ports   (stdlib only)
adapters/    plugs for the ports: fixture telemetry, SQLite event store, clock; live telemetry, LLM, Git later
app/         configuration, wiring (runtime.py), HTTP API (api.py), command line (cli.py)
ui/          React + Vite + Tailwind web UI (tea-garden theme, light and dark)
config/      slo.yaml, agent.yaml, adapters.yaml
fixtures/    organizer fixtures (copied from LotifurShabbir/pset_final)
tools/       organizer fixture generator and checker
stack/       organizer telemetry stack (Part II)
tests/       architecture test, R1 unit tests, acceptance cases, new-seed test
```

`tests/test_architecture.py` fails the build if anything in `core/` imports a module that is not in the standard library.

## How R2 and R3 are met (Attribute stage)

**Attribution by mechanism, not recency** (`core/signals.py`, `core/attribution.py`).

1. Metrics, unstructured proxy logs and trace spans are read into typed evidence by their Envoy response flag: `UO` pool overflow, `UH` no healthy upstream, `UT` deadline (504), `URX` retries exhausted, `RL` local rate limit (429), `UC` connection termination, and *genuine* errors seen by both reporters. The constrained upstream comes from the CLIENT span and the cluster name, matched exactly (`fx-rates-service` is never `fx-rates-cache`).
2. Only changes whose field can produce that failure mode and that target the constrained upstream are candidates (a pool limit for `UO`, a token bucket for `RL`, a canary subset for genuine canary errors). Lowering a limit counts for it; raising one counts against it. A later change to the same field supersedes an earlier one, which is ruled out with that reason.
3. The cause names object, field, old value, new value and the change event, with metric, log and span evidence that each open from the UI. At least one alternative is ruled out, each with the evidence that rules it out, including the reflex move from the story: restarting or scaling `payments-api`.
4. If the evidence does not support a specific object, field and value, the platform declines, says what is missing and asks the operator one specific question (scenario D: `ledger-service` returns genuine 503s and no change explains them; the retry change is shown as contributing, not causing).
5. A generated attribution is not a confirmed one: a human confirms, rejects (with a reason) or corrects it. Corrections are stored for reuse (R14).

**Blast radius, amplification and severity** (`core/impact.py`). Scope is `edge`, `subset:canary`, `pod` or `edge-limiter`, never widened to services that only share a namespace or team. Internal (per-attempt) and user-visible error rates are shown side by side; retry amplification is reported both ways (Part I: internal ÷ user-visible = 3; Section 17: 3 attempts per failed request, load amplification 1.08x), and the budget is charged on user-visible requests only. Severity follows an explainable rule: a declined cause is `UNATTRIBUTED`; a pod or canary subset is `SEV-2`; a page tier, or a fast burn projected to page within five minutes, is `SEV-1`; a ticket tier or slower burn is `SEV-2`; otherwise `SEV-3`. Report count never sets severity.

**Second lens.** Excluding canary and rate-limited traffic keeps the page decision honest, but those are still real users (Section 17 item 9). Canary health, shed rate and replica health are watched as anomalies, so scenario B (corrected) raises a SEV-2 canary incident while the SLO stays inside its objective, and scenario E raises a SEV-2 for the one crashed pod.

**Tiers 3-4 raise tickets, not pages** (Section 17 item 11; the FAQ accepts this as long as every firing tier is a visible, recorded decision).

## How R4-R6 are met (Decide, Remediate, Verify)

**Recovery ladder** (`core/plan.py`): retry with backoff, refresh, circuit-break, fall back, roll back, quarantine, escalate. Every rung carries its idempotency class, reversibility and blast radius, and whether it would help for this cause, with the reason (for a pool overflow, retries add attempts against the same limit). The recommendation is the least invasive rung that would help; the first step is never "restart the broken-looking service".

**Safety chain** (`core/safety.py`, Chain of Responsibility): human-recency, emergency, self-heal, sync window, idempotency, blast radius, autonomy, approval. Each guard passes, asks for a human, or refuses, and names itself. Autonomy levels and per-action ceilings come from `config/agent.yaml` (`roll_back` L2, `circuit_break_single_route` L3...); the kill switch drops everything to L0. Guards are plain code: no model can override them.

| Scenario | What the chain does |
|---|---|
| A | Roll back 20 -> 200 needs approval: an identified human changed it 4 minutes earlier |
| B | Halting the canary runs at L3 on its own: reversible, canary subset only, changed by a bot |
| E | Quarantining the crash-looping pod needs approval (L2) |
| F | A declared emergency by a human 22 minutes ago: proposed, never auto-reverted |
| G | Refused: argocd self-heal owns `infra/mesh`; escalated, with a flap prediction of what an out-of-band fix would do |
| H | The previous value is broken too: no rollback loop, escalation with the evidence bundle |

**Approvals and actions.** Only `sre` or `platform` may approve (`403` otherwise), for exactly the action and arguments shown; an approval that waits past `approvals.timeout_minutes` escalates and is never auto-approved. `POST /incidents/{id}/actions` follows Section 12's order: fields, identifiers, idempotency, approval, state. The three 409s are distinct: `APPROVAL_REQUIRED`, `RECENT_HUMAN_CHANGE` (with the person and the age of the change) and `INVALID_TRANSITION`, plus `CONTROLLER_CONFLICT` for self-heal. Every refusal is written to the history. Replaying an idempotency key returns the original outcome with `200` and records `action_replayed`; the side effect is applied once.

**Outbox and worker.** An accepted action is written to a transactional outbox and applied by a worker that claims each item atomically, so two workers or two API instances never apply it twice. By default the API drains the outbox inline; run `WORKER_MODE=external` and `python -m worker.run` for a separate worker (R17).

**Simulated cluster** (`adapters/cluster_sim.py`). Statement Section 1 says configuration changes are simulated. The stand-in holds the live value of each mesh object per incident, seeded from the scenario's history, records every change with its actor and action, and keeps the old value for undo. All its output is labelled *simulated*.

**Verification** (`core/verify.py`). An applied action is not a recovery. Cause removed (the field is back at its last healthy value) and symptom resolved (the indicator is below 1x burn for `verify_hold_windows` consecutive simulated windows) are recorded separately. A failed verification returns the incident to PLANNING with the reason; a second failure, or the same plan proposed more than `max_identical_plans` times, escalates instead of looping. Closure is a human act, refused without a recorded verification, and records the budget consumed.

## Lifecycle and history (statement Section 9)

* The incident lifecycle is an explicit State machine (`core/lifecycle.py`). An invalid move is refused with `409 INVALID_TRANSITION`, a return path without a reason with `409 REASON_REQUIRED`, and a closure without a recorded verification with `409 VERIFICATION_REQUIRED`; each refusal is itself recorded.
* History is append-only (Event Sourcing). The incident view is a projection rebuilt from its events (`core/incidents.py: project`), so nothing is rewritten, re-timestamped or removed.
* Replaying the same window while its incident is open links to that incident instead of opening a duplicate (Section 8). A healthy window opens no incident and records why.
* Severity is set from the measured burn, never from how many errors a service logged; the blast radius refines it in S3.
* Extra event types beyond Section 9's list: `status_changed`, `transition_refused`, `closure_refused`, `observation_no_incident`, `config_changed`, `incident_reopened`.

## AI approach

Proposed (S6): a bounded agent that works only through typed tools, with an LLM adapter (Groq or Gemini free tier), a local Ollama adapter, a deterministic rules adapter and a fault adapter. Arithmetic (SLI, burn, budget) is never done by the model.

## Data and attribution

* Fixtures, acceptance cases, tools and the telemetry stack come from the organizer repository `LotifurShabbir/pset_final`.
* All identities are synthetic. No secrets are committed; see `.env.example`.

## Known limitations (S1)

* Only Part I scenarios A-H are analysed so far; the 72-hour Part II fixtures (I-Q) arrive with R8 in S7.
* Long windows on a 5-minute fixture need an assumption; both are implemented and stated above.
