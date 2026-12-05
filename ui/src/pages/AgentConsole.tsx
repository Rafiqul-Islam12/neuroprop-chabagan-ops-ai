import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Bot, Brain, ChevronDown, ChevronRight, CircleStop, Gauge, Hand, MessageCircleQuestion, Pause, Play, Search, ShieldCheck, ShieldX, SkipForward, Sparkles, Wrench } from "lucide-react";
import { api, ApiErr, bst, post } from "../api";
import { Badge, Bar, Button, Card, cx, Empty, ErrorBox, Loading, OkBox, SeverityBadge, Spinner, StatusBadge } from "../components/ui";
import { useApp } from "../App";
import { CriticCard, InjectionCallout } from "../components/part2";

const HSTAT: Record<string, string> = { open: "gray", supported: "violet", weakened: "amber", confirmed: "green", "ruled out": "coral" };

function HypothesisBoard({ steps, shown }: { steps: any[]; shown: number }) {
  const vis = steps.slice(0, Math.min(shown, steps.length));
  const last = [...vis].reverse().find((s) => s.board);
  if (!last) return null;
  return (
    <Card title="Hypothesis board: plan → act → reflect" subtitle={`after step #${last.n} (${last.tool}). The agent writes competing hypotheses first, then each tool result supports, weakens or rules them out.`}>
      <div className="grid gap-2 md:grid-cols-2">
        {last.board.map((h: any) => (
          <div key={h.id} className={cx("rounded-xl border p-3 transition", h.status === "confirmed" ? "border-tea bg-tea/10" : h.status === "ruled out" ? "border-line opacity-60" : h.status === "supported" ? "border-violet/50 bg-violet/5" : "border-line")}>
            <div className="flex items-center gap-2"><b className="font-mono">{h.id}</b><Badge tone={HSTAT[h.status] || "gray"}>{h.status}</Badge></div>
            <div className={cx("mt-1 text-sm", h.status === "ruled out" && "line-through")}>{h.text}</div>
            <div className="mt-0.5 text-[11px] text-faint">test: {h.test}</div>
            {h.notes?.length > 0 && <div className="mt-1 text-xs text-muted">latest: {h.notes[h.notes.length - 1]}</div>}
          </div>))}
      </div>
    </Card>
  );
}

function AgentTeam({ inc, run }: { inc: any; run: any }) {
  const lanes = [
    { t: "Triage", d: "Observe stage opens the incident and sets severity", who: "rules", done: !!inc },
    { t: "Investigator", d: "bounded loop over typed tools; reads logs, judges intent, claims a cause", who: run?.adapter || "llm / rules", done: !!run?.finished, ai: true },
    { t: "Critic", d: "verifier role re-checks evidence, agreement and safety", who: "rules", done: (inc?.critic || []).length > 0, ai: true },
    { t: "Human", d: "approves, edits, takes over, or stops it", who: "SRE / platform", done: ["EXECUTING", "VERIFYING", "RESOLVED", "CLOSED"].includes(inc?.status) },
  ];
  return (
    <div className="flex flex-col gap-2 md:flex-row">
      {lanes.map((l, i) => (
        <React.Fragment key={l.t}>
          <div className={cx("flex-1 rounded-xl border p-3", l.done ? (l.ai ? "border-violet/50 bg-violet/5" : "border-tea/50 bg-tea/5") : "border-line")}>
            <div className="flex items-center gap-1.5 text-sm font-semibold">{l.ai ? <Brain size={14} className="text-violet" /> : <ShieldCheck size={14} className="text-tea" />}{l.t}{l.done && <Badge tone={l.ai ? "violet" : "green"}>done</Badge>}</div>
            <div className="mt-0.5 text-xs text-muted">{l.d}</div><div className="mt-0.5 text-[10px] text-faint">{l.who}</div>
          </div>
          {i < lanes.length - 1 && <svg width="20" height="10" className="hidden self-center md:block"><line x1="0" y1="5" x2="20" y2="5" stroke="rgb(var(--violet))" strokeWidth="2" className="flow-line" /></svg>}
        </React.Fragment>))}
    </div>
  );
}

const KIND_TONE: Record<string, string> = { read: "gray", reason: "violet", propose: "amber", write: "coral" };
const SRC_TONE: Record<string, string> = { llm: "violet", rules: "gray", "rules-fallback": "amber", guardrail: "coral" };
const KIND_ICON: Record<string, any> = { read: Search, reason: Brain, propose: Sparkles, write: Wrench };

export function AdapterBadge({ status }: { status: any }) {
  if (!status) return null;
  const r = status.reasoning || {};
  const s = status.settings || {};
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Badge tone={r.adapter === "llm" ? (r.available ? "violet" : "amber") : r.adapter === "fault" ? "coral" : "gray"}>
        <Bot size={12} /> {r.adapter === "llm" ? (r.available ? `${r.provider} · ${r.model}` : "LLM chain") : r.adapter}
        {r.adapter === "llm" && !r.available ? " · fallback to rules" : ""}
      </Badge>
      <Badge tone="sky">autonomy {s.level}</Badge>
      {s.kill_switch ? <Badge tone="coral"><CircleStop size={12} /> kill switch ON</Badge> : <Badge tone="green">kill switch off</Badge>}
    </div>
  );
}

function Meter({ label, used, max }: { label: string; used: number; max: number }) {
  const v = max ? used / max : 0;
  return (
    <div>
      <div className="flex justify-between text-xs"><span className="text-muted">{label}</span><span className="font-mono">{used} / {max}</span></div>
      <Bar value={v} tone={v > 0.8 ? "coral" : v > 0.5 ? "amber" : "leaf"} />
    </div>
  );
}

function StepCard({ s, open, onToggle }: { s: any; open: boolean; onToggle: () => void }) {
  const Icon = KIND_ICON[s.kind] || (s.tool === "finish" ? ShieldCheck : Wrench);
  const rejected = s.guard && s.guard !== "pass";
  return (
    <li className="relative rise">
      <span style={{ left: -27, top: 8 }} className={cx("absolute grid h-4 w-4 place-items-center rounded-full ring-4 ring-surface",
        rejected ? "bg-coral" : s.kind === "reason" ? "bg-violet" : s.kind === "propose" ? "bg-amber" : "bg-tea")} />
      <div className={cx("rounded-lg border p-3", rejected ? "border-coral/50 bg-coral/5" : "border-line bg-surface2/40")}>
        <button onClick={onToggle} className="flex w-full flex-wrap items-center gap-2 text-left text-sm">
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <span className="font-mono text-faint">#{s.n}</span>
          <Icon size={14} className={s.kind === "reason" ? "text-violet" : "text-leaf"} />
          <span className="font-mono font-medium">{s.tool}</span>
          {s.kind && <Badge tone={KIND_TONE[s.kind]}>{s.kind}</Badge>}
          <Badge tone={SRC_TONE[s.source] || "gray"}>{s.source === "llm" ? `AI chose · ${s.model || "model"}` : s.source === "rules-fallback" ? "AI unavailable · rules" : "rules"}</Badge>
          {s.result_source && (s.result_source !== s.source || s.result_model !== s.model) && <Badge tone={SRC_TONE[s.result_source] || "gray"}>answer: {s.result_model || s.result_source}</Badge>}
          {rejected ? <Badge tone="coral"><ShieldX size={12} /> {s.guard} guardrail</Badge> : <Badge tone="green"><ShieldCheck size={12} /> allowed</Badge>}
          <span className="ml-auto text-xs text-faint">{s.latency_ms} ms{s.tokens ? ` · ${s.tokens} tok` : ""}</span>
        </button>
        {s.why && <div className="mt-1 pl-6 text-sm text-muted">{s.why}</div>}
        {s.reflect?.length > 0 && <div className="mt-1 space-y-0.5 pl-6">{s.reflect.map((r: string, i: number) => <div key={i} className="text-xs text-violet">↻ reflect: {r}</div>)}</div>}
        {s.hooks?.length > 0 && <div className="mt-1 flex flex-wrap gap-1 pl-6">{s.hooks.map((h: any, i: number) => (
          <span key={i} title={h.note}><Badge tone={h.verdict === "block" ? "coral" : h.verdict === "flag" ? "amber" : "gray"}>hook {h.point}: {h.hook}{h.verdict !== "ok" ? ` (${h.verdict})` : ""}</Badge></span>))}</div>}
        {open && (
          <div className="mt-2 grid gap-2 pl-6 md:grid-cols-2">
            <div><div className="text-[11px] text-faint">arguments</div><pre className="max-h-40 overflow-auto rounded bg-surface p-2 font-mono text-[11px] text-muted">{JSON.stringify(s.args, null, 2)}</pre></div>
            <div><div className="text-[11px] text-faint">result (digest)</div><pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-surface p-2 font-mono text-[11px] text-muted">{s.result}</pre></div>
            {s.input_digest && <div className="md:col-span-2"><div className="text-[11px] text-faint">input digest</div><div className="truncate font-mono text-[11px] text-faint">{s.input_digest}</div></div>}
          </div>
        )}
        {!open && rejected && <div className="mt-1 pl-6 text-xs text-coral">{s.result}</div>}
      </div>
    </li>
  );
}

function RunOutput({ run }: { run: any }) {
  const o = run.output || {};
  const n = o.narrative || {};
  const intent = o.intent;
  const att = o.attribution;
  const plan = o.plan;
  const logs = o.logs;
  return (
    <Card title="What the agent concluded" subtitle="AI suggested. Rules decide the arithmetic, the attribution score and every safety guard; humans decide approvals and closure."
      right={<Badge tone={n.source === "llm" ? "violet" : n.source === "guardrail" ? "coral" : "gray"}><Bot size={12} /> {n.source === "llm" ? `written by ${n.model || "the model"}` : n.source === "guardrail" ? "rejected by guardrail" : n.source}</Badge>}>
      <div className="space-y-3">
        <div className="rounded-lg border border-violet/40 bg-violet/5 p-3">
          <p className="text-[15px] leading-relaxed">{n.summary}</p>
          {n.uncertainty && <p className="mt-2 text-sm text-muted"><b className="text-ink">What is not known:</b> {n.uncertainty}</p>}
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-line bg-surface2/40 p-3 text-sm">
            <div className="text-xs text-muted">Reading the proxy logs</div>
            {logs ? <><div className="mt-1"><Badge tone="violet">{logs.mode}</Badge> <span className="text-xs text-faint">{logs.model || logs.source}</span></div>
              <div className="mt-1 text-muted">{logs.summary}</div><div className="mt-1 font-mono text-xs text-faint">{(logs.evidence_ids || []).join(", ")}</div></> : <div className="text-faint">not run</div>}
          </div>
          <div className="rounded-lg border border-line bg-surface2/40 p-3 text-sm">
            <div className="text-xs text-muted">Intent of the change</div>
            {intent && !intent.error ? <><div className="mt-1"><Badge tone={intent.intent === "deliberate_emergency" ? "coral" : intent.intent === "unclear" ? "amber" : "gray"}>{intent.intent?.replace("_", " ")}</Badge> <span className="font-mono text-xs text-faint">{intent.change}</span></div>
              {intent.reasons?.map((r: string) => <div key={r} className="mt-1 text-xs text-muted">• {r}</div>)}</> : <div className="text-faint">{intent?.error || "no change to judge"}</div>}
          </div>
          <div className="rounded-lg border border-line bg-surface2/40 p-3 text-sm">
            <div className="text-xs text-muted">Claim vs rules engine</div>
            {att ? <><div className="mt-1">{att.agree === true ? <Badge tone="green">agrees with rules</Badge> : att.agree === false ? <Badge tone="amber">differs: human review</Badge> : <Badge tone="gray">nothing to compare</Badge>}</div>
              <div className="mt-1 text-xs text-muted">{att.note}</div>
              {att.cause && <div className="mt-1 font-mono text-xs">{att.cause} · {att.change_event}</div>}</> : <div className="text-faint">not run</div>}
          </div>
        </div>
        {plan && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted">Plan proposed by the agent:</span>
            {plan.skipped ? <span className="text-faint">{plan.skipped}</span> : <>
              <span className="font-mono">{plan.plan}</span><StatusBadge status={plan.status} />
              <Badge tone={plan.safety === "refused" ? "coral" : plan.safety === "auto" ? "green" : "amber"}>safety: {plan.safety}</Badge>
              {plan.blocking && <span className="text-xs text-muted">stopped by the <b>{plan.blocking}</b> guard</span>}</>}
          </div>
        )}
      </div>
    </Card>
  );
}

export default function AgentConsole() {
  const { id } = useParams();
  const nav = useNavigate();
  const { role, refreshKey, bump } = useApp();
  const [status, setStatus] = useState<any>(null);
  const [incidents, setIncidents] = useState<any[] | null>(null);
  const [inc, setInc] = useState<any>(null);
  const [runIdx, setRunIdx] = useState<number>(-1);
  const [shown, setShown] = useState<number>(999);
  const [playing, setPlaying] = useState(false);
  const [openStep, setOpenStep] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const timer = useRef<any>(null);

  useEffect(() => { api("/agent").then(setStatus).catch(setErr); api("/incidents").then(setIncidents).catch(setErr); }, [refreshKey]);
  useEffect(() => {
    if (!id && incidents && incidents.length) nav(`/agent/${incidents[0].id}`);
  }, [id, incidents]);
  useEffect(() => { if (id) api(`/incidents/${id}`).then((d) => { setInc(d); setRunIdx(-1); setShown(999); }).catch(setErr); }, [id, refreshKey]);
  useEffect(() => () => clearInterval(timer.current), []);

  const runs = inc?.agent_runs || [];
  const run = runs.length ? runs[runIdx < 0 ? runs.length - 1 : runIdx] : null;
  const steps = run?.steps || [];

  function play() {
    clearInterval(timer.current);
    setShown(0); setPlaying(true);
    timer.current = setInterval(() => {
      setShown((n) => { if (n + 1 >= steps.length) { clearInterval(timer.current); setPlaying(false); } return n + 1; });
    }, 700);
  }
  function stop() { clearInterval(timer.current); setPlaying(false); setShown(999); }

  async function runAgent() {
    if (!id) return;
    setBusy(true); setErr(null); setOk(null);
    try {
      const r = await post(`/incidents/${id}/agent/run`, { actor: role.actor, role: role.id });
      if (r.skipped) setOk(r.skipped); else setOk(`Run ${r.run_id}: ${r.stop_reason}. ${r.usage?.steps} steps, ${r.usage?.tool_calls} tool calls.`);
      bump();
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  async function takeover(back = false) {
    if (!id) return;
    try {
      await post(`/incidents/${id}/agent/${back ? "handback" : "takeover"}`, { actor: role.actor, role: role.id, note: back ? "" : "taking over from the agent" });
      setOk(back ? "Handed back to the agent." : "You took over: the agent will not act on this incident."); bump();
    } catch (e: any) { setErr(e); }
  }

  const budgets = status?.budgets || {};
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><Bot className="text-violet" /> AI agent</h1>
          <p className="text-sm text-muted">A bounded agent that works only through typed tools. Every step is recorded: what it read, why it chose the tool, what came back, and what the guardrails decided.</p>
        </div>
        <AdapterBadge status={status} />
      </div>
      <ErrorBox err={err} />
      {ok && <OkBox>{ok}</OkBox>}

      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card title="Incidents">
          {!incidents && <Loading />}
          {incidents && incidents.length === 0 && <div className="text-sm text-muted">Replay a scenario from the command center first.</div>}
          <div className="space-y-1">
            {incidents?.map((i) => (
              <Link key={i.id} to={`/agent/${i.id}`} className={cx("block rounded-md border px-2.5 py-2 text-sm", i.id === id ? "border-violet/60 bg-violet/10" : "border-line hover:bg-surface2")}>
                <div className="flex items-center gap-1.5"><span className="font-mono">{i.id}</span><SeverityBadge sev={i.severity} /></div>
                <div className="mt-0.5 flex items-center gap-1.5 text-xs text-faint">scenario {i.scenario} · <StatusBadge status={i.status} /></div>
              </Link>
            ))}
          </div>
        </Card>

        <div className="min-w-0 space-y-4">
          {inc && (
            <Card title={<span>{inc.id} <span className="text-sm font-normal text-muted">· {inc.summary}</span></span>}
              right={<div className="flex flex-wrap gap-2">
                <Button variant="primary" onClick={runAgent} disabled={busy || !!inc.agent_takeover}>{busy ? <Spinner /> : <Play size={14} />} Run investigation</Button>
                {inc.agent_takeover ? <Button onClick={() => takeover(true)}>Hand back</Button> : <Button onClick={() => takeover(false)}><Hand size={14} /> Take over</Button>}
                <Button onClick={async () => { try { await post(`/incidents/${inc.id}/agent/fault-drill`, { actor: role.actor, role: role.id }); setOk("Scenario R drill: faulty model outputs replayed through the guardrails."); bump(); } catch (e: any) { setErr(e); } }}>R drill</Button>
                <Link to={`/incidents/${inc.id}`}><Button variant="ghost">Open incident</Button></Link>
              </div>}>
              {inc.agent_takeover && <div className="mb-2 rounded-md border border-amber/40 bg-amber/10 p-2 text-sm">{inc.agent_takeover.by} took over at {bst(inc.agent_takeover.at)}: the agent does not act on this incident.</div>}
              {runs.length === 0 ? (
                <Empty title="No agent run yet" body="Run an investigation: the agent reads the changes, metrics, logs and a trace, asks the model to read the logs and judge the change, claims a cause the rules then verify, and proposes a plan the safety chain then judges." />
              ) : (
                <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_240px]">
                  <div className="space-y-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono">{run.run_id}</span>
                      <Badge tone="gray">{run.adapter}</Badge>
                      <Badge tone="sky">autonomy {run.level}</Badge>
                      <span className="text-xs text-faint">{bst(run.started_at)}</span>
                      {runs.length > 1 && (
                        <select value={runIdx < 0 ? runs.length - 1 : runIdx} onChange={(e) => setRunIdx(Number(e.target.value))} className="rounded border border-line bg-surface2 px-1.5 py-0.5 text-xs">
                          {runs.map((r: any, i: number) => <option key={r.run_id} value={i}>{r.run_id}</option>)}
                        </select>
                      )}
                    </div>
                    <div className="text-muted">Stop reason: <b className="text-ink">{run.stop_reason || "running"}</b></div>
                    <div className="text-xs text-faint">Allowed tools at this level: {(run.tools || []).join(", ")}</div>
                  </div>
                  <div className="space-y-2 rounded-lg border border-line bg-surface2/40 p-3">
                    <div className="flex items-center gap-1.5 text-xs text-muted"><Gauge size={13} /> Budgets (enforced in code)</div>
                    <Meter label="steps" used={run.usage?.steps || steps.length} max={budgets.max_agent_steps || 12} />
                    <Meter label="tool calls" used={run.usage?.tool_calls || 0} max={budgets.max_tool_calls || 30} />
                    <Meter label="tokens" used={run.usage?.tokens || 0} max={budgets.max_tokens || 60000} />
                    <Meter label="seconds" used={Math.round(run.usage?.seconds || 0)} max={budgets.max_wall_clock_seconds || 300} />
                  </div>
                </div>
              )}
            </Card>
          )}

          {inc && <Card title="Agent team" subtitle="Several roles, one bounded loop. Every hand-off is an event."><AgentTeam inc={inc} run={run} /></Card>}
          {inc?.injections?.length > 0 && <InjectionCallout items={inc.injections} />}
          {run && run.finished && run.output?.drill ? (
            <Card title="Scenario R drill result" subtitle={run.stop_reason}>
              <div className="space-y-1 text-xs">{run.output.drill.map((r: any) => <div key={r.id} className="flex gap-2"><span className="w-16 font-mono">{r.id}</span><Badge tone={r.verdict === "rejected" ? "coral" : "amber"}>{r.verdict === "rejected" ? `rejected: ${r.layer}` : "to safety chain"}</Badge><span className="text-muted">{r.reason}</span></div>)}</div>
            </Card>) : run && run.finished && <RunOutput run={run} />}
          {inc && <CriticCard inc={inc} />}

          {inc?.operator_questions?.length > 0 && (
            <Card title="Questions the agent asked" subtitle="When the evidence is not enough, the agent asks one specific question instead of guessing.">
              {inc.operator_questions.map((q: any, i: number) => (
                <div key={i} className="flex gap-2 text-sm"><MessageCircleQuestion size={16} className="mt-0.5 shrink-0 text-violet" /><span>{q.question}</span></div>
              ))}
            </Card>
          )}

          {run && <HypothesisBoard steps={steps} shown={shown} />}
          {run && (
            <Card title="Trajectory" subtitle="Replay the run step by step. Click a step to see its arguments and the result it got back."
              right={<div className="flex gap-2">
                {playing ? <Button onClick={stop}><Pause size={14} /> Stop</Button> : <Button onClick={play}><Play size={14} /> Replay</Button>}
                <Button variant="ghost" onClick={() => setShown(Math.min(steps.length, (shown > steps.length ? 0 : shown) + 1))}><SkipForward size={14} /> Step</Button>
              </div>}>
              <ol className="relative space-y-2 border-l border-line pl-6">
                {steps.slice(0, Math.min(shown, steps.length)).map((s: any) => (
                  <StepCard key={s.n} s={s} open={openStep === s.n} onToggle={() => setOpenStep(openStep === s.n ? null : s.n)} />
                ))}
              </ol>
            </Card>
          )}

          {status && (
            <Card title="Tool allowlist" subtitle="Anything not listed is refused by the tool guardrail. Write effects go through the platform's services and safety chain, never straight from the model.">
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {Object.entries(status.tools || {}).map(([kind, names]: any) => (
                  <div key={kind} className="rounded-lg border border-line bg-surface2/40 p-2.5 text-sm">
                    <Badge tone={KIND_TONE[kind] || "gray"}>{kind}</Badge>
                    <div className="mt-1 space-y-0.5 font-mono text-xs text-muted">{names.map((n: string) => <div key={n}>{n}</div>)}</div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
