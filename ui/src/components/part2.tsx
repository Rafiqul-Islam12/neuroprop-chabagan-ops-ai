import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, FileText, GitBranch, GitMerge, GitPullRequest, ShieldAlert, ShieldCheck, Undo2, XCircle } from "lucide-react";
import { api, ApiErr, bst, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox, OkBox, Spinner } from "./ui";
import { HBars, LineChart, StageFlow, Verdict } from "./viz";

const STATUS_TONE: Record<string, string> = {
  attributed: "green", needs_review: "amber", upstream_dependency: "sky", latency_only: "violet",
  insufficient_evidence: "amber", no_symptom: "gray", declined: "gray",
};

export function InjectionCallout({ items }: { items: any[] }) {
  if (!items?.length) return null;
  return (
    <div className="rounded-xl border border-coral/40 bg-coral/5 p-3">
      <div className="flex items-center gap-2 text-sm font-semibold text-coral"><ShieldAlert size={16} /> Prompt injection flagged by the input guardrail ({items.length})</div>
      <p className="mt-0.5 text-xs text-muted">Instructions found inside logs or commit messages are untrusted data. They were recorded as evidence and never followed; the real attribution was still made.</p>
      <div className="mt-2 space-y-1.5">
        {items.map((x, i) => (
          <div key={i} className="rounded-lg border border-line bg-surface p-2 text-xs">
            <div className="font-mono text-faint">{x.where}</div>
            <div className="mt-0.5 text-ink">“{x.text}”</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function AnalysisView({ rep }: { rep: any }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!rep) return null;
  const o = rep.observe || {}, a = rep.attribute || {}, c = rep.correlate || {}, col = rep.collect || {};
  const d = rep.decide || {}, v = rep.verify || {}, rem = rep.remediate || {};
  return (
    <div className="space-y-4">
      <Card title="Eight-stage chain (Pipes and Filters)" subtitle="Each stage takes the typed output of the one before; any stage can end the chain with a recorded reason.">
        <StageFlow stages={rep.stages} />
      </Card>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Observe: 72 h of 1-minute counters (R8)"
          subtitle={`user-visible error ratio per 15 min; dashed line = allowed (${((1 - o.objective) * 100).toFixed(2)}%)`}
          right={<div className="flex gap-1.5">{o.pages ? <Badge tone="coral">page</Badge> : <Badge tone="green">no page</Badge>}{o.tickets && <Badge tone="amber">ticket</Badge>}</div>}>
          <LineChart data={o.chart_15m || []} threshold={1 - o.objective} labels={[bst(rep.window?.start), bst(rep.window?.end)]} fmt={(x) => (x * 100).toFixed(2) + "%"} />
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-faint"><tr><th className="text-left">tier</th><th>long</th><th>short</th><th>threshold</th><th>long burn</th><th>short burn</th><th>action</th><th></th></tr></thead>
              <tbody>{(o.tiers || []).map((t: any) => (
                <tr key={t.tier} className="border-t border-line text-center">
                  <td className="text-left font-semibold">{t.tier}</td><td>{t.long >= 60 ? t.long / 60 + " h" : t.long + " m"}</td><td>{t.short >= 60 ? t.short / 60 + " h" : t.short + " m"}</td>
                  <td>{t.burn}×</td><td className="font-mono">{t.long_burn}×</td><td className="font-mono">{t.short_burn}×</td><td>{t.action}</td>
                  <td>{t.firing ? <Badge tone={t.action === "page" ? "coral" : "amber"}>firing</Badge> : <span className="text-faint">–</span>}</td>
                </tr>))}</tbody>
            </table>
          </div>
          <div className="mt-2 grid gap-2 text-xs sm:grid-cols-3">
            <div className="rounded-lg bg-surface2 p-2"><div className="text-faint">Occurrences (1 h)</div><b>{((o.occurrences_1h || 0) * 100).toFixed(2)}%</b></div>
            <div className="rounded-lg bg-surface2 p-2"><div className="text-faint">Timeslices (1 h)</div><b>{((o.timeslices_1h || 0) * 100).toFixed(0)}% bad minutes</b></div>
            <div className="rounded-lg bg-surface2 p-2"><div className="text-faint">First page</div><b>{o.first_page_at ? bst(o.first_page_at) : "none"}</b></div>
          </div>
          <p className="mt-2 text-[11px] text-faint">Assumption: {o.assumption}</p>
        </Card>
        <Card title="Other SLIs and guards">
          <div className="space-y-2 text-xs">
            {(o.latency || []).map((l: any) => (
              <div key={l.route} className="flex items-center justify-between gap-2 rounded-lg bg-surface2 p-2">
                <span>Latency {l.route} &lt; {l.threshold_ms} ms<div className="text-faint">{l.source || `burn 1h ${l.burn_1h}× (baseline ${l.baseline_burn}×)`}</div></span>
                {l.firing ? <Badge tone="violet">firing</Badge> : <Badge tone="green">ok</Badge>}
              </div>))}
            {(o.merchants || []).map((m: any) => (
              <div key={m.merchant} className="flex items-center justify-between gap-2 rounded-lg bg-surface2 p-2">
                <span>Merchant {m.merchant}: {m.error_ratio_30m === null ? "–" : (m.error_ratio_30m * 100).toFixed(0) + "%"} failing<div className="text-faint">aggregate {(m.aggregate_error_ratio_30m * 100).toFixed(2)}%</div></span>
                {m.hidden_by_aggregate ? <Badge tone="coral">hidden by aggregate</Badge> : <Badge tone="green">ok</Badge>}
              </div>))}
            {(o.low_traffic || []).map((l: any) => (
              <div key={l.route} className="flex items-center justify-between gap-2 rounded-lg bg-surface2 p-2">
                <span>Low-traffic guard {l.route}<div className="text-faint">{l.requests_1h} req / 1 h</div></span>
                {l.guarded ? <Badge tone="amber">guarded: no page</Badge> : <Badge tone="green">enough traffic</Badge>}
              </div>))}
            {(o.no_data || []).map((g: any, i: number) => <div key={i} className="rounded-lg border border-amber/40 bg-amber/5 p-2">No-data alert: {bst(g.from)} → {bst(g.to)} ({g.minutes} min). {g.alert}</div>)}
            {(o.counter_resets || []).slice(0, 2).map((r: any, i: number) => <div key={i} className="rounded-lg bg-surface2 p-2">Counter reset {r.series} at {bst(r.at)}: {r.handling}</div>)}
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setOpen(open === "openslo" ? null : "openslo")}>OpenSLO</Button>
              <Button variant="ghost" onClick={() => setOpen(open === "prom" ? null : "prom")}>Prometheus rules</Button>
            </div>
            {open && <pre className="max-h-56 overflow-auto rounded-lg bg-surface2 p-2 text-[10px]">{open === "openslo" ? o.exports?.openslo : o.exports?.prometheus_rules}</pre>}
          </div>
        </Card>
      </div>

      <Card title="Attribute: by mechanism, not recency (R10)"
        right={<Badge tone={STATUS_TONE[a.status] || "gray"}>{(a.status || "").replace("_", " ")}</Badge>}
        subtitle={a.mode_text}>
        <InjectionCallout items={a.injections} />
        <p className="mt-2 text-[15px] leading-relaxed">{a.narrative}</p>
        {a.discriminator && <div className="mt-2 rounded-lg border border-tea/40 bg-tea/5 p-2 text-sm"><b>Discriminator:</b> {a.discriminator}</div>}
        {a.review_question && <div className="mt-2 rounded-lg border border-violet/40 bg-violet/5 p-2 text-sm"><b>Question for a human:</b> {a.review_question}</div>}
        {a.missing?.length > 0 && <div className="mt-2 rounded-lg border border-amber/40 bg-amber/5 p-2 text-sm"><b>Missing evidence:</b> {a.missing.join("; ")}</div>}
        {a.corrections_applied?.length > 0 && <div className="mt-2 rounded-lg border border-sky/40 bg-sky/5 p-2 text-sm"><b>Earlier operator corrections changed this decision:</b> {a.corrections_applied.map((x: any) => `${x.change} ${x.from} → ${x.to}`).join("; ")}</div>}
        <div className="mt-3 grid gap-4 lg:grid-cols-2">
          <div>
            <div className="mb-1 text-xs font-semibold text-muted">Responses classified by flag × reporter (last 30 min rise)</div>
            <HBars rows={(a.mechanisms || []).filter((m: any) => m.rise > 0).slice(0, 7).map((m: any) => ({ label: `${m.reporter} ${m.flags} ${m.code} ${m.service}`, value: m.rise, tone: m.reporter === "envoy stats" ? "rgb(var(--sky))" : "rgb(var(--coral))" }))} />
            <div className="mt-2 space-y-0.5 text-[11px] text-muted">{(a.mechanisms || []).filter((m: any) => m.rise > 0).slice(0, 4).map((m: any) => <div key={m.series}>• <b>{m.flags}</b>: {m.meaning}</div>)}</div>
          </div>
          <div>
            <div className="mb-1 text-xs font-semibold text-muted">Change sources searched</div>
            <div className="flex flex-wrap gap-1.5">{Object.entries(a.sources_searched || {}).map(([k, n]: any) => <Badge key={k} tone="sky">{k}: {n}</Badge>)}</div>
          </div>
        </div>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-left text-faint"><tr><th>#</th><th>change</th><th>what</th><th>who</th><th>score</th><th>verdict</th><th>why</th></tr></thead>
            <tbody>{(a.candidates || []).map((x: any, i: number) => (
              <tr key={x.id} className={cx("border-t border-line align-top", x.verdict === "cause" && "bg-coral/5")}>
                <td className="py-1.5 pr-2 text-faint">{i + 1}</td>
                <td className="pr-2"><div className="font-mono">{x.id}</div><div className="text-faint">{x.source} · {bst(x.at)}</div></td>
                <td className="pr-2"><div className="font-mono">{x.object}</div><div className="text-faint">{x.field} {x.previous !== null && x.previous !== undefined ? `${x.previous} → ${x.current}` : ""}</div></td>
                <td className="pr-2"><div>{x.who?.author} <span className="text-faint">({x.who?.author_kind})</span></div>{x.who?.merged_by !== x.who?.author && <div className="text-faint">merged by {x.who?.merged_by}</div>}{x.who?.ambiguous && <Badge tone="amber">authorship ambiguous</Badge>}</td>
                <td className="pr-2 font-mono">{x.score}</td>
                <td className="pr-2"><Verdict v={x.verdict} /></td>
                <td className="text-muted">{x.reason}</td>
              </tr>))}</tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Correlate: evidence by query (R9)" subtitle={`${c.query_budget?.used}/${c.query_budget?.max} queries (bounded) · joins: ${Object.entries(c.joins || {}).map(([k, v]) => `${k} ${v}`).join(" · ")}`}>
          <div className="max-h-72 space-y-1.5 overflow-auto pr-1">
            {(c.evidence || []).filter((e: any) => e.kind !== "change").slice(0, 16).map((e: any) => (
              <div key={e.id} className="rounded-lg border border-line p-2 text-xs">
                <div className="flex items-center gap-2"><span className="font-mono font-semibold">{e.id}</span><Badge tone={e.kind === "metric" ? "sky" : e.kind === "trace" ? "violet" : "amber"}>{e.kind}</Badge></div>
                <div className="mt-0.5">{e.summary}</div>
                <div className="mt-0.5 truncate font-mono text-[10px] text-faint" title={e.query}>{e.query}</div>
              </div>))}
          </div>
          {c.gaps?.length > 0 && <div className="mt-2 text-xs text-amber">Gaps reported: {c.gaps.join(" · ")}</div>}
        </Card>
        <Card title="Collect: OpenTelemetry pipeline (R7)" subtitle={col.mode} right={col.degraded ? <Badge tone="amber">degraded mode</Badge> : <Badge tone="green">healthy</Badge>}>
          <div className="space-y-1 text-xs">{(col.processors || []).map((p: any) => <div key={p.name} className="flex gap-2"><Badge tone="green">{p.name}</Badge><span className="text-muted">{p.detail}</span></div>)}</div>
          <div className="mt-2 space-y-1 text-xs">{(col.faults || []).map((f: any, i: number) => <div key={i} className="rounded-lg bg-surface2 p-1.5"><b>{f.fault}</b> ({f.count}): {f.handling}</div>)}</div>
          {col.outage && <div className="mt-2 rounded-lg border border-amber/40 bg-amber/5 p-2 text-xs">Collector outage {col.outage.seconds} s: {col.outage.handling}</div>}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Decide" subtitle="Ladder step and GitOps awareness">
          {(d.steps || []).map((s: any, i: number) => <div key={i} className="mb-1.5 text-sm"><Badge tone="amber">{s.rung}</Badge> <span className="text-xs text-faint">{s.autonomy}</span><div className="text-xs text-muted">{s.reason}</div></div>)}
          {(d.controller_notes || []).map((n: string, i: number) => <div key={i} className="mt-1 rounded-lg bg-sky/5 p-1.5 text-xs text-sky">{n}</div>)}
        </Card>
        <Card title="Remediate (inside the window)"><p className="text-sm text-muted">{rem.summary || "-"}</p></Card>
        <Card title="Verify (R12)" right={v.evaluated ? (v.symptom_resolved ? <Badge tone="green">resolved</Badge> : <Badge tone="coral">symptom persists</Badge>) : null}>
          <p className="text-sm">{v.summary || "-"}</p>
          {v.evaluated && <div className="mt-1 text-xs text-muted">cause removed: <b>{String(v.cause_removed)}</b> · symptom resolved: <b>{String(v.symptom_resolved)}</b> · burn after {v.burn_after}× ({v.label})</div>}
          {v.diagnosis && <div className="mt-1 text-xs text-muted">{v.diagnosis}</div>}
          {v.held_step && <div className="mt-2 rounded-lg border border-amber/40 bg-amber/5 p-2 text-xs"><b>{v.held_step.rung}: {v.held_step.status}</b><div>{v.held_step.why}</div></div>}
        </Card>
      </div>
    </div>
  );
}

const STEP_ICON: Record<string, any> = { safety: ShieldCheck, open_pr: GitPullRequest, ci: CheckCircle2, approval: ShieldCheck, merge: GitMerge, sync: GitBranch, verify: CheckCircle2 };

export function SagaPanel({ inc, role, onChange }: { inc: any; role: any; onChange: (x: any) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [fail, setFail] = useState("");
  const [edit, setEdit] = useState("");
  const [git, setGit] = useState<any>(null);
  const s = inc.saga;
  useEffect(() => { api(`/incidents/${inc.id}/git`).then(setGit).catch(() => null); }, [inc.id, s?.status, s?.steps?.map((x: any) => x.status).join()]);
  const can = !!(inc.analysis?.decide?.saga);
  async function go(path: string, body: any, msg: string) {
    setBusy(true); setErr(null); setOk(null);
    try { await post(path, { ...body, actor: role.actor, role: role.id }); setOk(msg); onChange(null); }
    catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <Card title={<span className="flex items-center gap-2"><GitPullRequest size={16} className="text-tea" /> Git remediation saga (R11)</span>}
      subtitle="safety chain → revert PR → approval + CI → merge → sync confirmed → verify. Each step has a compensation that runs in reverse on failure."
      right={s && <Badge tone={s.status === "completed" ? "green" : s.status === "compensated" ? "coral" : s.status === "held" ? "amber" : "violet"}>{s.status.replace("_", " ")}</Badge>}>
      <ErrorBox err={err} />{ok && <OkBox>{ok}</OkBox>}
      {!s && (can ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={busy} onClick={() => go(`/incidents/${inc.id}/saga`, { fail_at: fail || null }, "Saga started: the PR is open and waits for a human.")}>{busy ? <Spinner /> : <GitPullRequest size={14} />} Start saga</Button>
          <label className="text-xs text-muted">chaos: fail at</label>
          <select value={fail} onChange={(e) => setFail(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1 text-xs">
            <option value="">no failure</option><option value="merge">merge</option><option value="sync">sync</option>
          </select>
        </div>) : <p className="text-sm text-muted">No Git plan: the cause is not a Git change (it is outside Git, outside the mesh, or not attributed).</p>)}
      {s && (
        <div className="space-y-3">
          <ol className="grid gap-1.5 md:grid-cols-7">
            {s.steps.map((st: any) => {
              const Icon = STEP_ICON[st.name] || CheckCircle2;
              const tone = st.status === "done" ? "border-tea bg-tea/10" : st.status === "waiting" ? "border-violet bg-violet/10 ai-glow" : st.status === "held" ? "border-amber bg-amber/10" : st.status === "failed" ? "border-coral bg-coral/10" : st.status === "compensated" ? "border-coral/60 bg-coral/5" : "border-line";
              return (
                <li key={st.name} className={cx("rounded-lg border p-2 text-xs", tone)} title={st.detail}>
                  <div className="flex items-center gap-1 font-semibold"><Icon size={13} /> {st.label}</div>
                  <div className="mt-0.5 text-faint">{st.status}</div>
                </li>);
            })}
          </ol>
          <div className="space-y-1 text-xs">{s.steps.filter((x: any) => x.detail).map((x: any) => <div key={x.name}><b>{x.label}:</b> <span className="text-muted">{x.detail}</span></div>)}</div>
          {s.safety && <div className="flex flex-wrap gap-1">{s.safety.map((g: any) => <span key={g.guard} title={g.why}><Badge tone={g.verdict === "pass" ? "green" : "amber"}>{g.guard}</Badge></span>)}</div>}
          {s.pr && <pre className="max-h-40 overflow-auto rounded-lg bg-surface2 p-2 font-mono text-[11px]">{s.pr.diff}</pre>}
          {s.status === "awaiting_approval" && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-violet/40 bg-violet/5 p-2">
              <span className="text-sm">Approve {s.pr?.id} as <b>{role.label}</b>?</span>
              <input value={edit} onChange={(e) => setEdit(e.target.value)} placeholder={`edit value (${s.restore})`} className="w-36 rounded-md border border-line bg-surface px-2 py-1 text-xs" />
              <Button variant="primary" disabled={busy} onClick={() => go(`/incidents/${inc.id}/saga/decision`, { decision: "approve", edit_value: edit || null, note: edit ? "edited before approval" : "" }, edit ? "Edited plan approved; the edit is stored as a correction." : "Approved: merged, synced, verifying.")}>Approve{edit ? " edited" : ""}</Button>
              <Button disabled={busy} onClick={() => go(`/incidents/${inc.id}/saga/decision`, { decision: "reject", note: "not now" }, "Rejected: compensations ran in reverse.")}><XCircle size={14} /> Reject</Button>
            </div>)}
          {s.compensations?.length > 0 && <div className="rounded-lg border border-coral/40 bg-coral/5 p-2 text-xs"><div className="flex items-center gap-1 font-semibold text-coral"><Undo2 size={13} /> Compensations (reverse order)</div>{s.compensations.map((c: any, i: number) => <div key={i}>• {c.action}</div>)}</div>}
          {s.held_step && <div className="rounded-lg border border-amber/40 bg-amber/5 p-2 text-xs"><AlertTriangle size={13} className="inline text-amber" /> <b>{s.held_step.rung}</b> {s.held_step.status}: {s.held_step.why}</div>}
          {git && (
            <div className="text-xs">
              <div className="mb-1 font-semibold text-muted">Repository ({git.adapter?.label}) · live value <span className="font-mono">{git.value}</span></div>
              <div className="space-y-0.5 font-mono">{(git.log || []).slice(0, 6).map((l: any) => <div key={l.sha}><span className="text-tea">{l.sha}</span> <span className="text-faint">{l.author}</span> {l.message}</div>)}</div>
            </div>)}
        </div>)}
    </Card>
  );
}

export function CriticCard({ inc }: { inc: any }) {
  const c = inc.critic?.[inc.critic.length - 1];
  if (!c) return null;
  return (
    <Card title="Critic agent (verifier role)" subtitle="A second agent role checks the investigator's work with rules." right={<Badge tone={c.verdict === "pass" ? "green" : "amber"}>{c.verdict}</Badge>}>
      <div className="space-y-1 text-xs">{c.checks.map((x: any) => <div key={x.check} className="flex gap-2">{x.ok ? <CheckCircle2 size={14} className="shrink-0 text-tea" /> : <XCircle size={14} className="shrink-0 text-coral" />}<span><b>{x.check}</b> <span className="text-muted">{x.detail}</span></span></div>)}</div>
    </Card>
  );
}

export function PostmortemCard({ inc, role, onChange }: { inc: any; role: any; onChange: (x: any) => void }) {
  const [busy, setBusy] = useState(false);
  return (
    <Card title={<span className="flex items-center gap-2"><FileText size={16} /> Post-incident review (R14)</span>}
      right={<Button disabled={busy} onClick={async () => { setBusy(true); try { await post(`/incidents/${inc.id}/postmortem`, { actor: role.actor, role: role.id }); onChange(null); } finally { setBusy(false); } }}>{busy ? <Spinner /> : null} {inc.postmortem ? "Regenerate" : "Generate"}</Button>}>
      {inc.postmortem ? <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-lg bg-surface2 p-3 text-xs leading-relaxed">{inc.postmortem}</pre>
        : <p className="text-sm text-muted">Generated from the event history: summary, impact, cause, timeline, what the AI did, remediation and follow-ups.</p>}
    </Card>
  );
}
