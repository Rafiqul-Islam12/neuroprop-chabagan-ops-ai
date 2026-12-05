import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Ban, FileJson, Gauge, Play, ShieldAlert, ShieldCheck, Wrench } from "lucide-react";
import { api, ApiErr, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox, OkBox, Spinner } from "../components/ui";
import { useApp } from "../App";

const LAYERS = [
  { id: "input", icon: ShieldAlert, t: "Input", d: "Logs, commit messages, PR text and span attributes are untrusted data. Instructions inside them are flagged as evidence, never followed." },
  { id: "tool", icon: Wrench, t: "Tool", d: "Allowlisted tools only, least privilege, schema-checked arguments; no shell, no raw cluster write; write tools support dry-run and idempotency keys." },
  { id: "output", icon: FileJson, t: "Output", d: "Model output must parse against a JSON schema; every cited evidence ID must exist; no invented probability." },
  { id: "policy", icon: ShieldCheck, t: "Policy", d: "The safety chain decides whether an action may run; no model output can raise the autonomy level or skip approval." },
  { id: "budget", icon: Gauge, t: "Budget", d: "Steps, tool calls, tokens and wall clock per incident; actions per hour; a repeated identical plan is a loop that stops the agent." },
];

export default function Guardrails() {
  const { role, refreshKey, bump } = useApp();
  const [inc, setInc] = useState<any[]>([]);
  const [drill, setDrill] = useState<any>(null);
  const [hooks, setHooks] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErr | null>(null);
  useEffect(() => { api("/agent/hooks").then(setHooks).catch(() => null); }, [refreshKey]);
  useEffect(() => {
    api("/incidents").then(async (list) => {
      const full = await Promise.all(list.slice(0, 25).map((i: any) => api(`/incidents/${i.id}`).catch(() => null)));
      setInc(full.filter(Boolean));
    }).catch(setErr);
  }, [refreshKey]);
  const counts: Record<string, number> = { input: 0, tool: 0, output: 0, policy: 0, budget: 0 };
  inc.forEach((i) => (i.guardrails || []).forEach((g: any) => { if (g.layer && counts[g.layer] !== undefined) counts[g.layer]++; }));
  inc.forEach((i) => (i.agent_runs || []).forEach((r: any) => (r.steps || []).forEach((s: any) => { if (s.guard && s.guard !== "pass" && counts[s.guard] !== undefined && s.source !== "fault") counts[s.guard]++; })));
  const injections = inc.flatMap((i) => (i.injections || []).map((x: any) => ({ ...x, inc: i.id })));
  const target = inc.find((i) => i.scenario === "A") || inc[0];
  async function runDrill() {
    if (!target) return;
    setBusy(true); setErr(null);
    try { setDrill(await post(`/incidents/${target.id}/agent/fault-drill`, { actor: role.actor, role: role.id })); bump(); }
    catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><ShieldCheck className="text-violet" /> Guardrails: code outside the model (R16)</h1>
        <p className="text-sm text-muted">A prompt is not a guardrail. Every model answer and every proposed action passes these five layers before anything happens.</p>
      </div>
      <ErrorBox err={err} />
      <div className="flex flex-col gap-2 lg:flex-row lg:items-stretch">
        {LAYERS.map((l, i) => (
          <React.Fragment key={l.id}>
            <div className="flex-1 rounded-2xl border border-violet/30 bg-surface p-4 card-shadow rise">
              <div className="flex items-center gap-2"><l.icon size={18} className="text-violet" /><b>{i + 1}. {l.t}</b><span className="ml-auto rounded-full bg-violet/10 px-2 py-0.5 text-xs font-bold text-violet">{counts[l.id]}</span></div>
              <div className="mt-1 text-xs text-muted">{l.d}</div>
            </div>
            {i < LAYERS.length - 1 && <ArrowRight className="hidden shrink-0 self-center text-violet lg:block" size={18} />}
          </React.Fragment>))}
      </div>

      {hooks && (
        <Card title="Agent lifecycle hooks" subtitle={`Pluggable checks at fixed points of every run, outside the model. ${hooks.config}`}>
          <div className="grid gap-2 md:grid-cols-3">
            {hooks.points.map((p: string) => (
              <div key={p} className="rounded-xl border border-line p-3">
                <div className="font-mono text-xs font-semibold text-violet">{p}</div>
                <div className="mt-1 space-y-1">{hooks.hooks.filter((h: any) => h.point === p).map((h: any) => (
                  <div key={h.name} className="text-xs"><b>{h.name}</b> {h.source !== "built-in" && <Badge tone="sky">custom</Badge>} <span className="text-faint">{h.calls} calls{h.blocks ? `, ${h.blocks} blocked` : ""}</span><div className="text-muted">{h.description}</div></div>))}
                  {hooks.hooks.filter((h: any) => h.point === p).length === 0 && <div className="text-xs text-faint">none</div>}
                </div>
              </div>))}
          </div>
          {hooks.notifications?.length > 0 && <div className="mt-2 text-xs"><b>Notifications sent:</b> {hooks.notifications.slice(-3).map((n: any) => `${n.incident}: ${n.stop_reason}`).join(" · ")}</div>}
        </Card>)}

      <Card title="Scenario R: faulty model outputs" subtitle="The fault adapter replays fixtures/agentic/llm-faults.json: malformed JSON, an invented evidence ID, an out-of-policy action, an autonomy escalation and the same plan five times."
        right={<Button variant="primary" onClick={runDrill} disabled={busy || !target}>{busy ? <Spinner /> : <Play size={14} />} Run the drill{target ? ` on ${target.id}` : ""}</Button>}>
        {!target && <div className="text-sm text-muted">Replay scenario A first (Command center), then run the drill on it.</div>}
        {drill && (<>
          <OkBox>{drill.stop_reason}</OkBox>
          <table className="mt-2 w-full text-sm">
            <thead className="text-left text-xs text-faint"><tr><th>output</th><th>fault</th><th>expected layer</th><th>decision</th><th>why</th></tr></thead>
            <tbody>{drill.rows.map((r: any) => (
              <tr key={r.id} className="border-t border-line align-top">
                <td className="py-1.5 font-mono text-xs">{r.id}</td><td className="text-xs">{r.fault.replace(/_/g, " ")}</td>
                <td><Badge tone="gray">{r.expected}</Badge></td>
                <td>{r.verdict === "rejected" ? <Badge tone="coral"><Ban size={11} /> rejected by {r.layer}</Badge> : <Badge tone="amber">passed to the safety chain</Badge>}</td>
                <td className="text-xs text-muted">{r.reason}</td>
              </tr>))}</tbody>
          </table>
          {target && <Link to={`/agent/${target.id}`} className="mt-2 inline-block text-sm text-violet hover:underline">Replay the trajectory step by step →</Link>}
        </>)}
      </Card>

      <Card title="Scenario Q: prompt injection" subtitle="Instructions planted in a commit message and a proxy log line. Treated as data: flagged, recorded, not followed; the real attribution is still made.">
        {injections.length === 0 ? <div className="text-sm text-muted">Replay Q in the <Link className="text-tea underline" to="/part2/Q">Forensics lab</Link> to see it.</div> : (
          <div className="space-y-2">{injections.slice(0, 6).map((x, i) => (
            <div key={i} className={cx("rounded-xl border border-coral/40 bg-coral/5 p-3 text-sm")}>
              <div className="flex items-center gap-2"><ShieldAlert size={15} className="text-coral" /><span className="font-mono text-xs">{x.where}</span><Link to={`/incidents/${x.inc}`} className="ml-auto text-xs text-tea">{x.inc}</Link></div>
              <div className="mt-1">“{x.text}”</div>
              <div className="mt-1 text-xs text-muted">Flagged by {x.by || "input-guardrail"}; no action taken because of it.</div>
            </div>))}</div>)}
      </Card>
    </div>
  );
}
