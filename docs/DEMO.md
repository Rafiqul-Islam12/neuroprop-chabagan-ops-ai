# Demo script (about 6 minutes)

1. **Home** (20 s): the eight stages, where the AI works and where code and humans decide, R1-R17 with links.
2. **Command center → replay A** (60 s): 14.2% user-visible vs the dashboard, exclusions, burn 142×; the agent runs automatically; open the incident: DestinationRule/ledger-service maxConnections 200 → 20, evidence, ruled-out alternatives.
3. **AI agent** (60 s): Replay the trajectory; point at "AI chose · groq:…", guardrail verdicts, budgets, the critic; press Take over, then Hand back.
4. **Control panel** (30 s): swap rules ↔ LLM (live adapter swap), L2 → L3 (same action held, then executed), kill switch.
5. **Part II lab → Q** (45 s): injected instructions flagged in red; attribution still made. Then **M**: cause removed, symptom persists, load shedding HELD.
6. **Part II → gitops-revert-conflict → open incident → saga** (60 s): the PR diff touches one field and keeps EMERGENCY-1142; edit the value, approve, merge, sync, verify; git log shows the real commits.
7. **Guardrails → R drill** (30 s): each faulty output rejected by the named layer; loop stopped and escalated.
8. **Platform health** (45 s): own SLO, three alerts, kill an API instance; the page keeps refreshing from the other one.
9. **Scenario lab → Run all** (30 s): 28/28 as expected. **Learn**: store a correction, replay K, the ranking changes.
