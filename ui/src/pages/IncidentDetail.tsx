import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Check, CircleDot, Lock, ShieldX } from "lucide-react";
import { api, ApiErr, bst, burnX, num, pct, post } from "../api";
import { ActorBadge, Badge, Button, Card, cx, ErrorBox, Loading, OkBox, SeverityBadge, Spinner, StatusBadge } from "../components/ui";
import { useApp } from "../App";
import { AttributionCard, ImpactCard, OwnershipCard, ReviewPanel } from "../components/attribution";
import { DecidePanel } from "../components/decide";
import { Bot } from "lucide-react";
import { AnalysisView, CriticCard, InjectionCallout, PostmortemCard, SagaPanel } from "../components/part2";

const ALL = ["DETECTED", "ATTRIBUTING", "ATTRIBUTED", "NEEDS_REVIEW", "PLANNING", "AWAITING_APPROVAL", "EXECUTING", "VERIFYING", "RESOLVED", "ESCALATED"];

const EVENT_LABEL: Record<string, string> = {
  incident_detected: "Incident detected",
  indicator_computed: "Indicator computed",
  severity_changed: "Severity set",
  status_changed: "Status changed",
  transition_refused: "Transition refused",
  closure_refused: "Closure refused",
  incident_resolved: "Incident closed",
  recovery_verified: "Recovery verified",
  config_changed: "Configuration changed",
  cause_attributed: "Cause attributed",
  plan_proposed: "Plan proposed",
  approval_requested: "Approval requested",
  approval_granted: "Approval granted",
  approval_rejected: "Approval rejected",
  action_executed: "Action executed",
  action_replayed: "Action replayed",
  action_refused: "Action refused",
  verification_failed: "Verification failed",
  incident_escalated: "Incident escalated",
  agent_run_started: "Agent run started",
  agent_step: "Agent step",
  agent_run_finished: "Agent run finished",
  agent_proposal: "Agent claim checked",
  operator_question: "Agent asked the operator",
  agent_takeover: "Human took over",
  agent_handback: "Handed back to the agent",
  cause_declined: "Attribution declined",
  blast_radius_measured: "Blast radius measured",
  attribution_confirmed: "Attribution confirmed",
  attribution_corrected: "Attribution corrected",
};

function Pipeline({ status, pipeline }: { status: string; pipeline: string[] }) {
  const idx = pipeline.indexOf(status);
  const side = idx === -1;              // NEEDS_REVIEW or ESCALATED sit beside the forward path
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {pipeline.map((s, i) => {
        const done = !side && i < idx;
        const cur = !side && i === idx;
        return (
          <React.Fragment key={s}>
            <div className={cx("flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium",
              cur ? "border-tea bg-tea text-onTea" : done ? "border-tea/50 bg-tea/15 text-bud" : "border-line bg-surface2 text-faint")}>
              {done ? <Check size={12} /> : cur ? <CircleDot size={12} className="leaf-pulse" /> : null}
              {s.replace("_", " ").toLowerCase()}
            </div>
            {i < pipeline.length - 1 && <div className={cx("h-px w-3", done ? "bg-tea" : "bg-line")} />}
          </React.Fragment>
        );
      })}
      {side && <Badge tone={status === "ESCALATED" ? "coral" : "amber"}>{status.replace("_", " ").toLowerCase()}: a human owns this now</Badge>}
    </div>
  );
}

export default function IncidentDetail() {
  const { id = "" } = useParams();
  const { role, bump, refreshKey } = useApp();
  const [inc, setInc] = useState<any>(null);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [actErr, setActErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [target, setTarget] = useState("ATTRIBUTING");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api(`/incidents/${id}`).then((d) => { setInc(d); setErr(null); }).catch(setErr);
  useEffect(() => { load(); }, [id, refreshKey]);

  async function move() {
    setBusy(true); setActErr(null); setOk(null);
    try {
      const r = await post(`/incidents/${id}/transition`, { to: target, actor: role.actor, role: role.id, reason });
      setInc(r); setOk(`Moved to ${r.status}.`); setReason(""); bump();
    } catch (e: any) { setActErr(e); load(); } finally { setBusy(false); }
  }

  async function close() {
    setBusy(true); setActErr(null); setOk(null);
    try {
      const r = await post(`/incidents/${id}/closure`, { actor: role.actor, role: role.id, note: "closed from the incident page" });
      setInc(r); setOk("Incident closed."); bump();
    } catch (e: any) { setActErr(e); load(); } finally { setBusy(false); }
  }

  if (err) return <div className="mx-auto max-w-6xl"><ErrorBox err={err} /></div>;
  if (!inc) return <Loading />;
  const ind = inc.indicator || {};

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <Link to="/incidents" className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink"><ArrowLeft size={14} /> Incidents</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="font-mono text-2xl font-semibold">{inc.id}</h1>
            <SeverityBadge sev={inc.severity} />
            <StatusBadge status={inc.status} />
          </div>
          <p className="mt-1 text-sm text-muted">{inc.summary}</p>
          <p className="text-xs text-faint">Opened {bst(inc.opened_at)} · scenario {inc.scenario} · reading {inc.reading} · service {inc.service}</p>
        </div>
      </div>

      <Card title="Where this incident is" subtitle="Observe → Attribute → Decide → Remediate → Verify. Every status below is rebuilt from the decision history.">
        <Pipeline status={inc.status} pipeline={inc.pipeline} />
      </Card>

      {inc.agent_runs?.length > 0 && (() => {
        const run = inc.agent_runs[inc.agent_runs.length - 1];
        const n = run.output?.narrative || {};
        return (
          <Card title={<span className="flex items-center gap-2"><Bot size={16} className="text-violet" /> AI investigator</span>}
            subtitle={`${run.run_id} · ${run.adapter} · ${run.usage?.steps || 0} steps · ${run.stop_reason || "running"}`}
            right={<Link to={`/agent/${inc.id}`} className="text-sm text-violet hover:underline">Open trajectory</Link>}>
            <div className="rounded-lg border border-violet/40 bg-violet/5 p-3 text-sm">
              <div className="mb-1"><Badge tone="violet">AI suggested</Badge> {inc.agent_takeover && <Badge tone="amber">human took over</Badge>}</div>
              <p>{n.summary}</p>
              {n.uncertainty && <p className="mt-1 text-muted">{n.uncertainty}</p>}
            </div>
          </Card>
        );
      })()}

      {inc.anomalies?.length > 0 && !inc.impact && (
        <Card title="Anomalies seen at detection">{inc.anomalies.map((a: any) => <div key={a.kind + a.scope} className="text-sm text-muted">• {a.detail}</div>)}</Card>
      )}

      {inc.reading === "part2" ? (<>
        <InjectionCallout items={inc.injections} />
        <SagaPanel inc={inc} role={role} onChange={() => bump()} />
        <AnalysisView rep={inc.analysis} />
      </>) : (<>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <AttributionCard inc={inc} />
        </div>
        <div className="space-y-4">
          <ReviewPanel inc={inc} role={role} onDone={(x) => { setInc(x); setOk("Review recorded."); bump(); }} />
          <OwnershipCard inc={inc} />
        </div>
      </div>
      <ImpactCard inc={inc} />

      <DecidePanel inc={inc} role={role} refreshKey={refreshKey} onChange={(x) => { setInc(x); bump(); }} />
      </>)}
      <div className="grid gap-4 lg:grid-cols-2">
        <CriticCard inc={inc} />
        <PostmortemCard inc={inc} role={role} onChange={() => bump()} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Indicator at detection">
          <div className="space-y-2 text-sm">
            <div className="flex justify-between"><span className="text-muted">User-visible error rate</span><b className="text-amber">{pct(ind.error_rate)}</b></div>
            <div className="flex justify-between"><span className="text-muted">Dashboard said</span><span className="text-coral line-through">{pct(ind.naive_error_rate)}</span></div>
            <div className="flex justify-between"><span className="text-muted">Burn rate</span><b>{burnX(ind.burn)}</b></div>
            <div className="flex justify-between"><span className="text-muted">Tiers firing</span><span>{(ind.fired_tiers || []).join(", ") || "none"}</span></div>
            <div className="flex justify-between"><span className="text-muted">Budget used by this window</span><span>{pct(ind.budget_consumed_fraction)}</span></div>
            <div className="flex justify-between"><span className="text-muted">Requests (user-visible)</span><span className="font-mono">{num(ind.errors)} / {num(ind.total)}</span></div>
            <div className="flex justify-between"><span className="text-muted">Two paths</span>{ind.paths_agree ? <Badge tone="green">agree</Badge> : <Badge tone="amber">differ</Badge>}</div>
          </div>
        </Card>
        <Card title="Severity" subtitle="Set from measured burn and blast radius, not from report count">
          <SeverityBadge sev={inc.severity} />
          <p className="mt-2 text-sm text-muted">{inc.severity_reason}</p>
        </Card>
        <Card title="Manual lifecycle (advanced)" subtitle="Every move goes through the state machine. Try an invalid one: it is refused and recorded.">
          <div className="space-y-2">
            <select value={target} onChange={(e) => setTarget(e.target.value)} className="w-full rounded-md border border-line bg-surface2 px-2 py-1.5 text-sm">
              {ALL.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason, kept in the history"
              className="w-full rounded-md border border-line bg-surface2 px-2 py-1.5 text-sm placeholder:text-faint" />
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" onClick={move} disabled={busy}>{busy ? <Spinner /> : null} Request move</Button>
              <Button variant="danger" onClick={close} disabled={busy}><Lock size={14} /> Close incident</Button>
            </div>
            <div className="text-xs text-faint">Acting as {role.label} ({role.actor})</div>
          </div>
        </Card>
      </div>

      <ErrorBox err={actErr} />
      {ok && <OkBox>{ok}</OkBox>}

      <Card title="Decision history" subtitle="Append-only. Nothing is rewritten, re-timestamped or removed. The status above is rebuilt from these events.">
        <ol className="relative space-y-3 border-l border-line pl-5">
          {inc.history.slice().reverse().map((h: any) => {
            const refused = h.event_type.endsWith("refused");
            return (
              <li key={h.id} className="relative rise">
                <span style={{ left: -26, top: 6 }} className={cx("absolute h-2.5 w-2.5 rounded-full ring-4 ring-surface", refused ? "bg-coral" : h.role === "pipeline" ? "bg-tea" : "bg-amber")} />
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  {refused && <ShieldX size={14} className="text-coral" />}
                  <span className="font-medium">{EVENT_LABEL[h.event_type] || h.event_type}</span>
                  {h.event_type === "status_changed" && <span className="font-mono text-xs text-muted">{h.data.from} → {h.data.to}</span>}
                  <ActorBadge actor={h.actor} role={h.role} />
                  <span className="text-xs text-faint">{bst(h.timestamp)}</span>
                  <span className="font-mono text-[11px] text-faint">#{h.seq}</span>
                </div>
                {h.note && <div className={cx("mt-0.5 text-sm", refused ? "text-coral" : "text-muted")}>{h.note}</div>}
              </li>
            );
          })}
        </ol>
      </Card>
    </div>
  );
}
