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
| S3-S9 | attribution, blast radius, safety chain, execution, agent, guardrails, Part II | proposed (in progress) |

Evidence labels follow statement Section 14D: *implemented*, *simulated*, *measured*, *proposed*.

## Run the platform (API + web UI)

Two terminals, from the project folder:

```bash
# terminal 1: API on http://localhost:8000 (Swagger at /docs)
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.api:app --reload --port 8000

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
