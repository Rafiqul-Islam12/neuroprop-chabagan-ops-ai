import React, { useEffect, useState } from "react";
import { ArrowRight, Ban, CheckCircle2, CircleDashed, Hand, Play, RefreshCcw, Repeat, Send, ShieldAlert, ShieldCheck, Siren, Undo2, XCircle } from "lucide-react";
import { api, ApiErr, bst, pct, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox, OkBox, Spinner } from "./ui";

const RUNG_LABEL: Record<string, string> = {
  retry_with_backoff: "Retry", refresh: "Refresh", circuit_break_single_route: "Circuit-break",
  fall_back: "Fall back", roll_back: "Roll back", quarantine: "Quarantine", escalate: "Escalate",
};

function verdictTone(v: string) { return v === "pass" ? "green" : v === "approval" ? "amber" : "coral"; }

/** The eight guards in order: a refusal names the guard that stopped it. */
export function SafetyChain({ safety }: { safety: any }) {
  if (!safety) return null;
  const decision = safety.decision;
  const head = decision === "refused" ? { t: "Refused", tone: "coral", icon: Ban }
    : decision === "needs_approval" ? { t: "Needs a human", tone: "amber", icon: Hand }
    : decision === "approved" ? { t: "Approved", tone: "green", icon: ShieldCheck }
    : { t: "Allowed at L3", tone: "green", icon: ShieldCheck };
  const Icon = head.icon;
  return (
    <div>
      <div className="mb-2 flex items-center gap-2 text-sm"><Icon size={16} className={head.tone === "coral" ? "text-coral" : head.tone === "amber" ? "text-amber" : "text-leaf"} />
        <b>Safety chain:</b> <Badge tone={head.tone}>{head.t}</Badge></div>
      <div className="flex flex-wrap items-stretch gap-1.5">
        {safety.results.map((r: any, i: number) => (
          <React.Fragment key={r.guard + i}>
            <div title={r.reason} className={cx("min-w-[104px] flex-1 rounded-md border px-2 py-1.5 text-xs",
              r.verdict === "pass" ? "border-tea/40 bg-tea/10" : r.verdict === "approval" ? "border-amber/50 bg-amber/10" : "border-coral/60 bg-coral/15")}>
              <div className="flex items-center gap-1 font-medium">
                {r.verdict === "pass" ? <CheckCircle2 size={12} className="text-leaf" /> : r.verdict === "approval" ? <Hand size={12} className="text-amber" /> : <XCircle size={12} className="text-coral" />}
                {r.guard}
              </div>
              <div className="mt-0.5 line-clamp-3 text-[11px] text-muted">{r.reason}</div>
            </div>
            {i < safety.results.length - 1 && <ArrowRight size={12} className="self-center text-faint" />}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}

function PlanLadder({ plan }: { plan: any }) {
  return (
    <div className="space-y-1.5">
      {plan.steps.map((s: any) => (
        <div key={s.id} className={cx("rounded-lg border p-2.5 text-sm", s.recommended ? "border-tea bg-tea/10" : "border-line bg-surface2/40",
          !s.applicable && "opacity-60")}>
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-24 shrink-0 font-medium">{RUNG_LABEL[s.rung] || s.rung}</span>
            <span className={cx("flex-1", s.recommended ? "text-ink" : "text-muted")}>{s.title}</span>
            {s.recommended && <Badge tone="green">recommended</Badge>}
            {!s.applicable ? <Badge tone="gray">not applicable</Badge> : s.effective ? <Badge tone="leaf">would help</Badge> : <Badge tone="amber">would not help</Badge>}
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
            <Badge tone="gray">{s.idempotency}</Badge>
            <Badge tone="gray">{s.reversible ? "reversible" : "irreversible"}</Badge>
            <Badge tone="gray">blast: {s.blast_radius}</Badge>
            <Badge tone="violet">autonomy {s.autonomy}</Badge>
            {s.target && <span className="font-mono text-faint">{s.target}</span>}
          </div>
          <div className="mt-1 text-xs text-faint">{s.reason}</div>
        </div>
      ))}
    </div>
  );
}

function ClusterView({ incidentId, refreshKey }: { incidentId: string; refreshKey: number }) {
  const [c, setC] = useState<any>(null);
  useEffect(() => { api(`/incidents/${incidentId}/cluster`).then(setC).catch(() => setC(null)); }, [incidentId, refreshKey]);
  if (!c) return null;
  return (
    <Card title="Simulated cluster" subtitle="Live values this incident's actions change. Labelled simulated: no real cluster is touched (statement Section 1).">
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-faint"><th className="py-1">Object</th><th>Field</th><th>Live value</th><th>Owner</th><th>Last changed by</th></tr></thead>
        <tbody>
          {c.objects.map((o: any) => (
            <tr key={o.object_ref + o.field} className="border-t border-line">
              <td className="py-1.5 font-mono text-xs">{o.object_ref}</td>
              <td className="font-mono text-xs text-muted">{o.field.split(".").slice(-1)[0]}</td>
              <td className="font-mono">{o.value}</td>
              <td className="text-xs">{o.owner ? <Badge tone={o.owner.includes("self-heal") ? "coral" : "gray"}>{o.owner}</Badge> : "–"}</td>
              <td className="text-xs text-muted">{o.updated_by}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {c.history.length > 0 && (
        <div className="mt-3 space-y-1 text-xs">
          <div className="text-muted">Change history</div>
          {c.history.map((h: any) => <div key={h.seq} className="font-mono text-faint">#{h.seq} {h.object_ref} {h.field.split(".").slice(-1)[0]}: {h.before} → <span className="text-leaf">{h.after}</span> · {h.actor} · {h.action_id}</div>)}
        </div>
      )}
      {c.flap_prediction && (
        <div className="mt-3 rounded-lg border border-coral/40 bg-coral/5 p-3">
          <div className="text-xs text-muted">Flap predictor: what an out-of-band fix would do under self-heal (simulated)</div>
          <div className="mt-2 flex h-20 items-end gap-1">
            {c.flap_prediction.map((p: any, i: number) => (
              <div key={i} title={`t=${p.t}s · ${p.state} · ${pct(p.error_rate)}`} className="flex-1 rounded-t"
                style={{ height: `${Math.max(6, Math.min(100, p.error_rate * 600))}%`, background: p.error_rate > 0.01 ? "rgb(var(--coral))" : "rgb(var(--leaf))" }} />
            ))}
          </div>
          <div className="mt-1 text-xs text-faint">Error rate alternates as the controller restores the bad value from Git. Fix it in Git instead.</div>
        </div>
      )}
    </Card>
  );
}

export function DecidePanel({ inc, role, onChange, refreshKey }: { inc: any; role: any; onChange: (x: any) => void; refreshKey: number }) {
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const plan = inc.plan;
  const rec = plan?.steps.find((s: any) => s.id === plan.recommended);
  const approved = rec && inc.approvals?.[rec.fingerprint];
  const idemKey = rec ? `${inc.id}:${rec.fingerprint}` : "";

  async function run(fn: () => Promise<any>, msg: (r: any) => string) {
    setBusy(true); setErr(null); setOk(null);
    try { const r = await fn(); onChange(r.incident || r); setOk(msg(r)); }
    catch (e: any) { setErr(e); try { onChange(await api(`/incidents/${inc.id}`)); } catch {} }
    finally { setBusy(false); }
  }
  const actionBody = (actor: string) => ({ plan_id: plan.id, action_id: rec.id, action: rec.rung, target: rec.target, actor, role: role.id, idempotency_key: idemKey });

  const canPlan = ["ATTRIBUTED", "PLANNING"].includes(inc.status);
  const awaiting = inc.status === "AWAITING_APPROVAL";
  const verifying = inc.status === "VERIFYING";
  const lastVer = inc.verifications?.[inc.verifications.length - 1];

  return (
    <div className="space-y-4">
      <Card title="Decide and remediate" subtitle="Recovery ladder from least to most invasive, each rung classified. The safety chain decides whether the platform may act, must ask, or must refuse."
        right={canPlan && <Button variant="primary" disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/plans`, { actor: role.actor, role: role.id }), (r) => `Plan ${r.plan?.id} proposed; status ${r.status}.`)}>{busy ? <Spinner /> : <Send size={14} />} Propose plan</Button>}>
        {!plan && <div className="text-sm text-muted">{canPlan ? "No plan yet. Propose one: the platform builds it from the recovery ladder and checks it against the safety chain." : inc.status === "NEEDS_REVIEW" ? "A human must review the cause before any plan: the platform does not act on a cause it could not support." : "Planning starts once a cause is attributed."}</div>}
        {plan && (
          <div className="space-y-4">
            <div className="text-sm"><b>{plan.id}</b> · <span className="text-muted">{plan.rationale}</span></div>
            {plan.notes?.map((n: string) => <div key={n} className="text-xs text-faint">• {n}</div>)}
            <PlanLadder plan={plan} />
            <SafetyChain safety={inc.safety} />
          </div>
        )}
      </Card>

      {(awaiting || verifying || inc.actions?.length > 0 || inc.escalation) && (
        <Card title="Approval, action and verification" subtitle="Every action carries an idempotency key; sending it twice applies it once. Success of an action is not recovery: verification decides.">
          <div className="space-y-3">
            {awaiting && rec && (
              <div className="rounded-lg border border-amber/40 bg-amber/10 p-3 text-sm">
                <div className="flex items-center gap-2"><Hand size={16} className="text-amber" /><b>Waiting for a human approver</b> <Badge tone="amber">sre or platform</Badge></div>
                <div className="mt-1 text-muted">{inc.approval_request?.reason}</div>
                <div className="mt-1 font-mono text-xs">{rec.rung} · {rec.target} · {JSON.stringify(rec.args)}</div>
                <div className="mt-1 text-xs text-faint">Requested {bst(inc.approval_request?.at)} · times out after {inc.approval_request?.timeout_minutes} min and escalates, never auto-approves</div>
                {approved && <div className="mt-2"><Badge tone="green"><CheckCircle2 size={12} /> approved by {approved.by} ({approved.role})</Badge></div>}
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note or reason, kept in the history"
                  className="mt-2 w-full rounded-md border border-line bg-surface px-2 py-1.5 text-sm placeholder:text-faint" />
                <div className="mt-2 flex flex-wrap gap-2">
                  {!approved && <Button variant="primary" disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/approvals`, { action_id: rec.id, decision: "approve", actor: role.actor, role: role.id, note }), () => "Approved. Execute it when ready.")}><CheckCircle2 size={14} /> Approve exactly this</Button>}
                  {!approved && <Button variant="danger" disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/approvals`, { action_id: rec.id, decision: "reject", actor: role.actor, role: role.id, note }), () => "Rejected; back to review.")}><XCircle size={14} /> Reject</Button>}
                  <Button disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/approvals`, { action_id: rec.id, decision: "escalate", actor: role.actor, role: role.id, note }), () => "Escalated with the evidence bundle.")}><Siren size={14} /> Escalate</Button>
                </div>
              </div>
            )}

            {(awaiting || inc.status === "PLANNING") && rec && rec.rung !== "escalate" && (
              <div className="rounded-lg border border-line bg-surface2/40 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2"><b>Execute</b><span className="font-mono text-xs text-faint">idempotency_key: {idemKey}</span></div>
                <div className="mt-2 flex flex-wrap gap-2">
                  <Button variant="primary" disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/actions`, actionBody(role.actor)), (r) => r.replayed ? "Replay: original outcome returned, nothing applied twice." : "Action applied (simulated). Now verify.")}><Play size={14} /> Execute as {role.actor}</Button>
                  <Button disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/actions`, actionBody("auto-agent")), () => "Applied.")}><Repeat size={14} /> Try as auto-agent</Button>
                </div>
                <div className="mt-1 text-xs text-faint">Without approval this is refused with a distinct 409 (approval missing, recent human change, or controller conflict) and the refusal is recorded.</div>
              </div>
            )}

            {(verifying || inc.status === "RESOLVED") && rec && (
              <div className="flex flex-wrap items-center gap-2">
                <Button disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/actions`, actionBody(role.actor)), (r) => r.replayed ? "Replay recorded: the side effect was not applied again." : "Applied.")}><RefreshCcw size={14} /> Send the same request again</Button>
                {verifying && <Button variant="primary" disabled={busy} onClick={() => run(() => post(`/incidents/${inc.id}/verification`, { actor: role.actor, role: role.id }), (r) => r.has_verification ? "Recovery verified. A human can close the incident now." : "Verification failed: back to planning with the reason.")}><ShieldCheck size={14} /> Verify recovery</Button>}
              </div>
            )}

            {lastVer && (
              <div className={cx("rounded-lg border p-3 text-sm", lastVer.ok ? "border-tea/50 bg-tea/10" : "border-coral/50 bg-coral/10")}>
                <div className="flex flex-wrap items-center gap-2">{lastVer.ok ? <CheckCircle2 size={16} className="text-leaf" /> : <XCircle size={16} className="text-coral" />}<b>{lastVer.ok ? "Recovery verified" : "Verification failed"}</b>
                  <Badge tone={lastVer.verification?.cause_removed ? "green" : "coral"}>cause removed: {lastVer.verification?.cause_removed ? "yes" : "no"}</Badge>
                  <Badge tone={lastVer.verification?.symptom_resolved ? "green" : "coral"}>symptom resolved: {lastVer.verification?.symptom_resolved ? "yes" : "no"}</Badge>
                  <Badge tone="gray">simulated</Badge></div>
                <div className="mt-1 text-muted">{lastVer.note}</div>
                <div className="mt-2 flex gap-2">{lastVer.verification?.windows?.map((w: any) => (
                  <div key={w.window} className="rounded border border-line px-2 py-1 text-xs"><div className="text-faint">{w.window}</div><b>{pct(w.error_rate)}</b> · {w.burn.toFixed(2)}×</div>))}</div>
              </div>
            )}

            {inc.escalation && (
              <div className="rounded-lg border border-coral/50 bg-coral/10 p-3 text-sm">
                <div className="flex items-center gap-2"><ShieldAlert size={16} className="text-coral" /><b>Escalated</b> <span className="text-xs text-faint">{bst(inc.escalation.at)} · {inc.escalation.by}</span></div>
                <div className="mt-1">{inc.escalation.reason}</div>
                <details className="mt-2"><summary className="cursor-pointer text-xs text-muted">Evidence bundle handed over</summary>
                  <pre className="mt-1 max-h-60 overflow-auto rounded bg-surface2 p-2 font-mono text-[11px] text-muted">{JSON.stringify(inc.escalation.evidence_bundle, null, 2)}</pre></details>
              </div>
            )}

            {inc.actions?.length > 0 && (
              <div>
                <div className="mb-1 text-xs text-muted">Action audit</div>
                <div className="space-y-1">
                  {inc.actions.map((a: any, i: number) => (
                    <div key={i} className="flex flex-wrap items-center gap-2 text-xs">
                      <Badge tone={a.type === "action_executed" ? "green" : a.type === "action_replayed" ? "sky" : "coral"}>{a.type.replace("action_", "")}</Badge>
                      <span className="text-muted">{a.actor} · {a.role}</span>
                      {a.code && <span className="font-mono text-coral">{a.code}</span>}
                      {a.idempotency_key && <span className="font-mono text-faint">{a.idempotency_key}</span>}
                      <span className="text-faint">{bst(a.at)}</span>
                      <span className="w-full text-muted">{a.note}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </Card>
      )}

      <ErrorBox err={err} />
      {ok && <OkBox>{ok}</OkBox>}
      {plan && <ClusterView incidentId={inc.id} refreshKey={refreshKey + (inc.actions?.length || 0)} />}
    </div>
  );
}
