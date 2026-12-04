# Rules of evidence (statement Section 14D)

| Result | Label | Environment | How to reproduce | Expected | Observed |
|---|---|---|---|---|---|
| A-H attribution matches the acceptance cases | measured | Windows/Linux, Python 3.11+, fixtures seed 20261203 | Scenario lab → Run all | object, field, old → new as in cases-part1.json | 8/8 (sandbox run, 4 Dec 23:40 BST) |
| I-Q and 10 variants behave as Section 21 says | measured | same | Scenario lab → Run all | see cases-part2.json | 19/19 plus R |
| Faulty model outputs rejected by the named layer, loop stopped | measured | fault adapter | Guardrails → Run the drill | F1-F4 rejected by output/output/tool/policy; loop at the 3rd identical plan | as expected |
| Field-level Git revert keeps an EMERGENCY- commit | implemented | local git | Part II → gitops-revert-conflict → saga | PR touches one field | as expected |
| Saga compensations run in reverse | implemented | local git | saga with "fail at sync" | revert merge, then close PR | as expected |
| Killed API instance: the balancer routes around it | measured | run_local.py | Platform → kill instance | traffic moves within the 2 s check interval | as expected (tools/lb.py test) |
| Collector outage | simulated | in-process pipeline | Platform → chaos → collector | labelled degraded mode, no double counting | as expected |
| Cluster actions (Part I) | simulated | simulated cluster adapter | Approvals | applied once, verified | as expected |

Limitations: telemetry comes from the organisers' fixtures (no live cluster); the OpenTelemetry Collector is simulated in-process unless `stack/` runs with Docker and `OTEL_EXPORTER_OTLP_ENDPOINT` is set; Part II ground truth is withheld, so calibration is measured against operator reviews. Freeze commit, seed and dependency versions are recorded in the submission form.
