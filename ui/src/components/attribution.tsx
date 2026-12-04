import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, FileDiff, GitCommit, HelpCircle, Layers, ShieldQuestion, UserCheck, XCircle } from "lucide-react";
import { api, ApiErr, bst, num, pct, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox } from "./ui";

const MODE_TONE: Record<string, string> = { UO: "amber", UH: "coral", UT: "amber", URX: "violet", RL: "sky", GENUINE: "coral", POD_CRASH: "amber", CONFIG_INVALID: "coral" };

function EvidenceItem({ incidentId, ev }: { incidentId: string; ev: any }) {
  const [open, setOpen] = useState(false);
  const [item, setItem] = useState<any>(null);
  async function toggle() {
    setOpen(!open);
    if (!item) { try { setItem((await api(`/incidents/${incidentId}/evidence/${ev.id}`)).item); } catch { setItem({ error: "not available" }); } }
  }
  return (
    <div className="rounded-md border border-line bg-surface2/50">
      <button onClick={toggle} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-xs">
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <span className="shrink-0 whitespace-nowrap font-mono text-leaf">{ev.id}</span>
        {ev.mode && <span className="shrink-0"><Badge tone={MODE_TONE[ev.mode] || "gray"}>{ev.mode}</Badge></span>}
        <span className="truncate text-muted">{ev.summary}</span>
      </button>
      {open && <pre className="max-h-56 overflow-auto border-t border-line px-2.5 py-2 font-mono text-[11px] text-muted">{JSON.stringify(item ?? "loading", null, 2)}</pre>}
    </div>
  );
}

export function AttributionCard({ inc }: { inc: any }) {
  const a = inc.attribution;
  if (!a) return null;
  const c = a.cause;
  const declined = a.status === "declined";
  return (
    <Card title={declined ? "Attribution declined" : "Attributed cause"}
      subtitle={declined ? "The evidence does not support a specific object, field and value, so the platform says so instead of guessing."
        : "Object, field, old value, new value and the change event, with the evidence it rests on."}
      right={<div className="flex items-center gap-1.5"><Badge tone="green">platform</Badge>
        {inc.attribution_review && <Badge tone="amber"><UserCheck size={12} /> {inc.attribution_review.decision} by {inc.attribution_review.by}</Badge>}</div>}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">Failure mode</span>
          {a.failure_mode && <Badge tone={MODE_TONE[a.failure_mode] || "gray"}>{a.failure_mode}</Badge>}
          <span>{a.failure_text}</span>
          {a.upstream && <><span className="text-faint">· constrained upstream</span><span className="font-mono">{a.upstream}</span></>}
        </div>

        {c && (
          <div className="rounded-lg border border-tea/40 bg-tea/5 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <FileDiff size={16} className="text-leaf" />
              <span className="font-mono text-[15px] font-semibold">{c.object}</span>
              {c.kind === "workload" && <Badge tone="amber">workload, not configuration</Badge>}
            </div>
            <div className="mt-2 font-mono text-sm">
              <span className="text-muted">{c.field}: </span>
              <span className="rounded bg-coral/15 px-1.5 text-coral line-through">{c.previous_value}</span>
              <span className="mx-1.5 text-faint">→</span>
              <span className="rounded bg-leaf/15 px-1.5 text-leaf">{c.current_value}</span>
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
              <GitCommit size={13} /> <span className="font-mono text-ink">{c.change_event}</span>
              {c.author && <span>· {c.author}</span>}
              {c.at && <span>· {bst(c.at)}</span>}
              {c.source && <Badge tone="gray">{c.source}</Badge>}
            </div>
            {c.message && <div className="mt-1 text-xs text-faint">“{c.message}”</div>}
            {c.times && Object.keys(c.times).length > 0 && (
              <div className="mt-1 text-xs text-faint">commit {bst(c.at)} · merged {bst(c.times.merged_at)} · synced {bst(c.times.synced_at)}</div>
            )}
          </div>
        )}

        <p className="text-sm leading-relaxed text-ink">{a.narrative}</p>
        {a.review_question && (
          <div className="flex gap-2 rounded-lg border border-amber/40 bg-amber/10 p-3 text-sm">
            <ShieldQuestion size={16} className="mt-0.5 shrink-0 text-amber" /><div><b>Question for the operator:</b> {a.review_question}</div>
          </div>
        )}

        {a.related_changes?.length > 0 && (
          <div className="text-sm"><div className="mb-1 text-xs text-muted">Same change event also set</div>
            {a.related_changes.map((r: any) => <div key={r.id} className="font-mono text-xs">{r.field}: {r.previous_value} → {r.current_value}</div>)}
          </div>
        )}

        {a.distinguishing_metric && (
          <div className="rounded-lg border border-line bg-surface2/50 p-3 text-sm">
            <div className="text-xs text-muted">Distinguishing metric · {a.distinguishing_metric.reading}</div>
            <div className="mt-1"><span className="font-mono">{a.distinguishing_metric.metric}</span> = <b>{num(a.distinguishing_metric.value)}</b> <span className="text-muted">({a.distinguishing_metric.role})</span></div>
            {a.distinguishing_metric.leading && (
              <div className="mt-0.5 text-xs text-muted">with <span className="font-mono">{a.distinguishing_metric.leading.metric}</span> = {num(a.distinguishing_metric.leading.value)} ({a.distinguishing_metric.leading.role})</div>
            )}
          </div>
        )}

        <div className="grid gap-3 md:grid-cols-3">
          {(["metric", "log", "span"] as const).map((k) => (
            <div key={k}>
              <div className="mb-1 flex items-center gap-1.5 text-xs text-muted">{k === "metric" ? "Metric series" : k === "log" ? "Log lines" : "Trace spans"}
                {a.evidence[k].length === 0 ? <Badge tone="amber">missing</Badge> : <Badge tone="green">{a.evidence[k].length}</Badge>}</div>
              <div className="space-y-1">{a.evidence[k].map((ev: any) => <EvidenceItem key={ev.id} incidentId={inc.id} ev={ev} />)}</div>
            </div>
          ))}
        </div>

        <div>
          <div className="mb-1 text-xs text-muted">Ruled out, with the evidence that rules each out</div>
          <ul className="space-y-1 text-sm">
            {a.ruled_out.map((r: string) => <li key={r} className="flex gap-2"><XCircle size={14} className="mt-0.5 shrink-0 text-faint" /><span className="text-muted">{r}</span></li>)}
          </ul>
        </div>

        {a.contributing?.length > 0 && (
          <div className="rounded-lg border border-violet/40 bg-violet/5 p-3 text-sm">
            <div className="text-xs text-muted">Contributing, not causing</div>
            {a.contributing.map((x: any) => (
              <div key={x.change.id} className="mt-1"><span className="font-mono">{x.change.object_ref} {x.change.field}: {x.change.previous_value} → {x.change.current_value}</span> <span className="text-muted">({x.change.change_id}) · {x.why}</span></div>
            ))}
          </div>
        )}

        {(a.missing?.length > 0 || a.notes?.length > 0) && (
          <div className="space-y-1 text-xs">
            {a.missing?.map((m: string) => <div key={m} className="flex gap-1.5 text-amber"><HelpCircle size={13} />missing: {m}</div>)}
            {a.notes?.map((n: string) => <div key={n} className="flex gap-1.5 text-muted"><AlertTriangle size={13} className="text-sky" />{n}</div>)}
          </div>
        )}
      </div>
    </Card>
  );
}

export function OwnershipCard({ inc }: { inc: any }) {
  const o = inc.attribution?.ownership;
  const ctl = inc.attribution?.controllers || [];
  if (!o && ctl.length === 0) return null;
  return (
    <Card title="Who owns this change" subtitle="Decision 3 input: was it a human, minutes ago, declared as an emergency? Does another controller own the object?">
      {o && (
        <div className="space-y-1.5 text-sm">
          <div className="flex justify-between"><span className="text-muted">Author</span><span className="font-mono">{o.author}</span></div>
          <div className="flex justify-between"><span className="text-muted">Human principal</span>{o.is_human ? <Badge tone="amber">yes</Badge> : <Badge tone="gray">no (bot or platform)</Badge>}</div>
          <div className="flex justify-between"><span className="text-muted">Age at decision time</span><b className={o.age_minutes <= 30 ? "text-amber" : ""}>{o.age_minutes} min</b></div>
          <div className="flex justify-between"><span className="text-muted">Declared emergency</span>{o.declared_emergency ? <Badge tone="coral">yes</Badge> : <Badge tone="gray">no</Badge>}</div>
          <div className="pt-1 text-muted">Intent reading: <span className="text-ink">{o.intent}</span></div>
          {o.intent_evidence.map((e: string) => <div key={e} className="text-xs text-faint">• {e}</div>)}
          {o.is_human && o.age_minutes <= 30 && <div className="mt-2 rounded-md border border-amber/40 bg-amber/10 p-2 text-xs">A human made this change {o.age_minutes} minutes ago: it will not be auto-reverted (safety chain, next step).</div>}
        </div>
      )}
      {ctl.length > 0 && (
        <div className="mt-3 space-y-1.5 text-sm">
          {ctl.map((c: any) => (
            <div key={c.name + c.app} className={cx("rounded-md border p-2", c.self_heal ? "border-coral/50 bg-coral/10" : "border-line")}>
              <div><b>{c.name}</b> · app {c.app} · path <span className="font-mono">{c.path}</span> {c.self_heal && <Badge tone="coral">self-heal on</Badge>}</div>
              {c.self_heal && <div className="text-xs text-muted">It reverts any out-of-band change to this path{c.revert_within_seconds ? ` within ${c.revert_within_seconds} s` : ""}. Evidence: {c.evidence?.join(", ")}</div>}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export function ImpactCard({ inc }: { inc: any }) {
  const im = inc.impact;
  if (!im) return null;
  const amp = im.amplification;
  return (
    <Card title="Blast radius" subtitle="What is actually affected. Not widened to services that only share a namespace, a team or a reverse dependency.">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Layers size={15} className="text-leaf" /><span className="text-muted">Scope</span><Badge tone={im.scope === "edge" ? "coral" : "amber"}>{im.scope}</Badge>
        {im.services.map((s: string) => <Badge key={s} tone="gray">{s}</Badge>)}
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-line bg-surface2/50 p-3 text-sm">
          <div className="text-xs text-muted">User-visible (charged to the budget)</div>
          <div className="mt-1 text-xl font-semibold text-amber">{pct(im.user_visible.error_rate)}</div>
          <div className="text-xs text-faint">{num(im.user_visible.errors)} / {num(im.user_visible.requests)} requests</div>
        </div>
        <div className="rounded-lg border border-line bg-surface2/50 p-3 text-sm">
          <div className="text-xs text-muted">Internal (every attempt)</div>
          <div className="mt-1 text-xl font-semibold text-muted">{pct(im.internal.error_rate_over_attempts)}</div>
          <div className="text-xs text-faint">{num(im.internal.failed_attempts)} failed of {num(im.internal.attempts)} attempts</div>
        </div>
      </div>
      {amp && (
        <div className="mt-3 rounded-lg border border-violet/40 bg-violet/5 p-3 text-sm">
          <div className="text-xs text-muted">Retry amplification · from {amp.counters.ids.join(", ") || "request attempts"}</div>
          <div className="mt-1 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div><div className="text-[11px] text-faint">upstream_rq_total</div><b>{num(amp.counters.upstream_rq_total)}</b></div>
            <div><div className="text-[11px] text-faint">upstream_rq_retry</div><b>{num(amp.counters.upstream_rq_retry)}</b></div>
            <div><div className="text-[11px] text-faint">Part I factor (internal ÷ user)</div><b>{amp.part1_factor ? amp.part1_factor.toFixed(2) + "×" : "–"}</b></div>
            <div><div className="text-[11px] text-faint">Load amplification</div><b>{amp.load_amplification ? amp.load_amplification.toFixed(2) + "×" : "–"}</b></div>
          </div>
          <div className="mt-1 text-xs text-muted">{amp.attempts_per_failed_request.toFixed(1)} attempts per failed request · budget charged on {amp.budget_charged_on}</div>
        </div>
      )}
      {im.routes?.length > 0 && (
        <div className="mt-3 text-sm">
          <div className="mb-1 text-xs text-muted">Routes</div>
          {im.routes.map((r: any) => <div key={r.route} className="flex justify-between font-mono text-xs"><span>{r.route}</span><span>{num(r.errors)} / {num(r.requests)} · {pct(r.error_rate)}</span></div>)}
        </div>
      )}
      {im.side_lens?.length > 0 && (
        <div className="mt-3 space-y-1 text-sm">
          <div className="text-xs text-muted">Second lens: traffic the SLO excludes is still watched</div>
          {im.side_lens.map((x: any) => <div key={x.kind + x.scope} className="flex gap-2"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber" />{x.detail}</div>)}
        </div>
      )}
    </Card>
  );
}

export function ReviewPanel({ inc, role, onDone }: { inc: any; role: any; onDone: (x: any) => void }) {
  const [note, setNote] = useState("");
  const [corr, setCorr] = useState({ object: "", field: "", previous_value: "", current_value: "" });
  const [showCorr, setShowCorr] = useState(inc.status === "NEEDS_REVIEW");
  const [err, setErr] = useState<ApiErr | null>(null);
  if (!["ATTRIBUTED", "NEEDS_REVIEW"].includes(inc.status)) return null;

  async function send(decision: string) {
    setErr(null);
    try {
      const body: any = { decision, actor: role.actor, role: role.id, note };
      if (decision === "correct") body.correction = corr;
      onDone(await post(`/incidents/${inc.id}/attribution`, body)); setNote("");
    } catch (e: any) { setErr(e); }
  }
  return (
    <Card title="Human review of the attribution" subtitle="A generated cause is not a confirmed cause. Confirm it, reject it with a reason, or correct it; corrections are kept for later decisions.">
      <div className="space-y-2">
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note or reason, kept in the history"
          className="w-full rounded-md border border-line bg-surface2 px-2 py-1.5 text-sm placeholder:text-faint" />
        <div className="flex flex-wrap gap-2">
          {inc.status === "ATTRIBUTED" && <Button variant="primary" onClick={() => send("confirm")}><CheckCircle2 size={14} /> Confirm cause</Button>}
          {inc.status === "ATTRIBUTED" && <Button variant="danger" onClick={() => send("reject")}><XCircle size={14} /> Reject</Button>}
          <Button onClick={() => setShowCorr(!showCorr)}>Correct the cause</Button>
        </div>
        {showCorr && (
          <div className="grid gap-2 rounded-lg border border-line bg-surface2/40 p-3 sm:grid-cols-2">
            {(["object", "field", "previous_value", "current_value"] as const).map((k) => (
              <input key={k} value={(corr as any)[k]} onChange={(e) => setCorr({ ...corr, [k]: e.target.value })} placeholder={k.replace("_", " ")}
                className="rounded-md border border-line bg-surface px-2 py-1.5 font-mono text-xs placeholder:text-faint" />
            ))}
            <div className="sm:col-span-2"><Button variant="primary" onClick={() => send("correct")}>Save correction</Button></div>
          </div>
        )}
        <ErrorBox err={err} />
      </div>
    </Card>
  );
}
