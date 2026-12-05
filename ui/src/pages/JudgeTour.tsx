import React, { useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Circle, Compass } from "lucide-react";
import { Badge, Card, cx } from "../components/ui";

const TOUR = [
  { cp: "Checkpoint 1: measure and attribute", steps: [
    ["R1", "Honest SLI: 14.2% user-visible vs the dashboard, exclusions explained, both paths agree", "/scenarios/A", "SLI lab → scenario A"],
    ["R1", "Change the objective and watch every burn and tier move on the same data", "/control", "Control panel → objective slider"],
    ["R2", "Exact object, field, old → new value, change event, evidence and ruled-out alternatives", "/command", "Command center → replay A → open incident"],
    ["R3", "Blast radius, internal amplification vs user-visible impact, explainable severity", "/command", "replay D (retries) and B (canary)"],
  ] },
  { cp: "Checkpoint 2: decide, act, prove", steps: [
    ["R4", "Recovery ladder with a safety class; the human-recency guard holds the action (409)", "/approvals", "Approvals"],
    ["R5", "Approve → action applied once; replay the same key → replayed, not applied twice", "/approvals", "approve, then submit again"],
    ["R6", "Verified recovery over a hold period; closure only by a human; budget recorded", "/incidents", "incident → verify → close"],
    ["R15", "Agent trajectory replayed step by step; take over and hand back; kill switch stops it", "/agent", "AI agent → Replay"],
    ["R15", "The same action held at L2 and executed at L3 after the operator changes the level", "/control", "Control panel → autonomy L2 → L3"],
  ] },
  { cp: "Checkpoint 3: Part II, agentic depth, reliability", steps: [
    ["R8", "72 h: four tiers, counter reset, scrape gap no-data alert, latency and per-merchant SLIs, OpenSLO export", "/part2/I", "Forensics lab → I"],
    ["R10", "Two changes ranked with the discriminator; delayed effect; change outside Git; cause outside the mesh", "/part2/I", "I, J, K, L"],
    ["R11", "Git saga: field-level revert PR, approval + CI, merge, sync; failure runs compensations in reverse", "/part2/gitops-revert-conflict", "variant → open incident → saga"],
    ["R12", "Metastable storm: cause removed, symptom persists, load shedding HELD (no loop)", "/part2/M", "Forensics lab → M"],
    ["R16", "Q: injected instructions ignored and flagged; R: faulty outputs rejected by the named guardrail", "/guardrails", "Guardrails"],
    ["R13", "Own SLO, spans per stage / tool / LLM call, three alerts firing and clearing, degraded mode", "/platform", "Platform health → chaos"],
    ["R17", "Two API instances behind the balancer; kill one mid-incident; the UI keeps working", "/platform", "Platform health → kill instance"],
    ["R14", "Calibration, post-incident review, and a correction that changes a later decision", "/learn", "Learn → correction → replay K"],
    ["Try", "Your own values: change the mechanism, the change, its timing, add injection or remove traces, and watch every stage react", "/playground", "What-if playground"],
    ["All", "Every scenario A-R replayed and checked against the acceptance expectations", "/lab", "Scenario lab → Run all"],
  ] },
];

function load(): Record<string, boolean> { try { return JSON.parse(localStorage.getItem("tour") || "{}"); } catch { return {}; } }

export default function JudgeTour() {
  const [done, setDone] = useState<Record<string, boolean>>(load());
  const toggle = (k: string) => { const n = { ...done, [k]: !done[k] }; setDone(n); try { localStorage.setItem("tour", JSON.stringify(n)); } catch { /* memory */ } };
  const total = TOUR.reduce((a, c) => a + c.steps.length, 0);
  const n = Object.values(done).filter(Boolean).length;
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><Compass className="text-tea" /> Judge tour</h1>
        <p className="text-sm text-muted">A guided path through "judges should be able to see", in checkpoint order. Tick each one as you show it. {n}/{total} shown.</p>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface2"><div className="h-full rounded-full bg-tea transition-all" style={{ width: `${(n / total) * 100}%` }} /></div>
      </div>
      {TOUR.map((c) => (
        <Card key={c.cp} title={c.cp}>
          <ol className="space-y-2">{c.steps.map(([r, what, to, how]) => {
            const k = r + what;
            return (
              <li key={k} className={cx("flex items-start gap-3 rounded-xl border p-3", done[k] ? "border-tea/40 bg-tea/5" : "border-line")}>
                <button onClick={() => toggle(k)} aria-label="mark shown">{done[k] ? <CheckCircle2 className="text-tea" /> : <Circle className="text-faint" />}</button>
                <div className="flex-1">
                  <div className="flex items-center gap-2"><Badge tone={r.startsWith("R1") && r.length === 3 && Number(r.slice(1)) >= 15 ? "violet" : "green"}>{r}</Badge><span className="text-sm">{what}</span></div>
                  <div className="mt-0.5 text-xs text-faint">{how}</div>
                </div>
                <Link to={to} className="shrink-0 rounded-lg bg-tea px-3 py-1.5 text-xs font-semibold text-white hover:bg-bud">Show</Link>
              </li>);
          })}</ol>
        </Card>))}
    </div>
  );
}
