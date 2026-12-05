import React, { useEffect, useState } from "react";
import { Activity, Bell, BellOff, Bomb, CloudOff, Cpu, HeartPulse, Server, Unplug, Zap } from "lucide-react";
import { api, ApiErr, bst, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox, Loading, OkBox } from "../components/ui";
import { useApp } from "../App";

export default function Platform() {
  const { role, refreshKey, bump } = useApp();
  const [h, setH] = useState<any>(null);
  const [lb, setLb] = useState<any>(null);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const load = () => {
    api("/platform/health").then(setH).catch(setErr);
    api("/lb/status").then(setLb).catch(() => setLb(null));
  };
  useEffect(() => { load(); const t = setInterval(load, 4000); return () => clearInterval(t); }, [refreshKey]);
  async function chaos(target: string, on: boolean) {
    setErr(null); setOk(null);
    try { const r = await post("/chaos", { target, on, actor: role.actor, role: role.id }); setOk(r.note); bump(); load(); }
    catch (e: any) { setErr(e); }
  }
  if (!h) return <div className="mx-auto max-w-7xl"><ErrorBox err={err} />{!err && <Loading />}</div>;
  const s = h.own_slo;
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><Activity className="text-tea" /> Platform health (R13, R17)</h1>
        <p className="text-sm text-muted">The platform watches itself: its own traces, metrics and logs, its own SLO, a dead-man's switch for the worker, and three alerts that fire and clear. Served by <b>{h.instance}</b> (refreshes every 4 s; watch it change behind the balancer).</p>
      </div>
      <ErrorBox err={err} />{ok && <OkBox>{ok}</OkBox>}
      {h.degraded?.length > 0 && <div className="rounded-xl border border-amber/50 bg-amber/10 p-3 text-sm"><b>Degraded mode (labelled):</b> {h.degraded.join(" · ")}</div>}
      <div className="grid gap-4 md:grid-cols-4">
        <Card title="Own SLO" right={<Badge tone={s.ok ? "green" : "coral"}>{s.ok ? "met" : "breached"}</Badge>}>
          <div className="text-3xl font-bold text-tea">{(s.availability * 100).toFixed(2)}%</div>
          <div className="text-xs text-muted">objective {s.objective * 100}% · p95 {s.p95_ms} ms (≤ {s.latency_objective_ms}) · {s.requests} req / {s.window_minutes} min</div>
          <div className="mt-1 text-[10px] text-faint">{s.method}</div>
        </Card>
        <Card title={`Workers (${h.worker.count ?? 0} alive, dead-man's switch)`} right={<Badge tone={h.worker.ok ? "green" : "coral"}>{h.worker.ok ? "alive" : "stalled"}</Badge>}>
          <div className="flex items-center gap-2 text-sm"><HeartPulse className={h.worker.ok ? "leaf-pulse text-tea" : "text-coral"} /> {h.worker.mode} · heartbeat {h.worker.age_s ?? "–"} s</div>
          <div className="mt-1 text-xs text-muted">{h.worker.detail}</div>
          {h.worker.workers?.map((w: any) => <div key={w.name} className="flex items-center gap-2 text-xs"><span className={cx("h-2 w-2 rounded-full", w.ok ? "bg-tea" : "bg-coral")} />{w.name} · {w.age_s} s{h.queue?.by_worker?.[w.name] ? ` · ${h.queue.by_worker[w.name]} actions` : ""}</div>)}
          <div className="mt-1 text-xs">queue: {Object.entries(h.queue || {}).filter(([k]) => k !== "by_worker").map(([k, v]) => `${k} ${v}`).join(" · ") || "empty"}</div>
        </Card>
        <Card title="Self-telemetry">
          <div className="grid grid-cols-2 gap-1 text-xs">{Object.entries(h.counts).map(([k, v]: any) => <div key={k} className="rounded bg-surface2 p-1.5"><div className="text-faint">{k.replace("_", " ")}</div><b>{v}</b></div>)}</div>
          <div className="mt-1 text-[10px] text-faint">{h.exporter.mode} · sent {h.exporter.sent} · breaker {h.exporter.breaker}</div>
        </Card>
        <Card title="Load balancer (R17)" right={lb ? <Badge tone="green">active</Badge> : <Badge tone="gray">not in front</Badge>}>
          {lb ? <div className="space-y-1 text-xs">{Object.entries(lb.backends).map(([b, st]: any) => (
            <div key={b} className="flex items-center gap-2"><Server size={13} className={st.healthy ? "text-tea" : "text-coral"} /><span className="font-mono">{b}</span><Badge tone={st.healthy ? "green" : "coral"}>{st.healthy ? "up" : "down"}</Badge><span className="ml-auto text-faint">{st.served} req</span></div>))}
            <div className="text-[10px] text-faint">{lb.algorithm}</div></div>
            : <div className="text-xs text-muted">Start with <code>python run_local.py</code> to run two API instances behind the balancer and a separate worker.</div>}
        </Card>
      </div>

      <Card title="Alerts (Section 14B)" subtitle="condition, observation window, recovery condition, and the firing / clearing history">
        <div className="grid gap-3 lg:grid-cols-3">{h.alerts.map((a: any) => (
          <div key={a.id} className={cx("rounded-xl border p-3", a.firing ? "border-coral/50 bg-coral/5" : "border-tea/40 bg-tea/5")}>
            <div className="flex items-center gap-2">{a.firing ? <Bell size={16} className="text-coral" /> : <BellOff size={16} className="text-tea" />}<b className="text-sm">{a.name}</b></div>
            <div className="mt-1"><Badge tone={a.firing ? "coral" : "green"}>{a.firing ? "FIRING" : "clear"}</Badge></div>
            <div className="mt-1.5 space-y-0.5 text-xs text-muted"><div><b>Condition:</b> {a.condition}</div><div><b>Window:</b> {a.window}</div><div><b>Recovers when:</b> {a.recovery}</div></div>
            {a.evidence?.length > 0 && <div className="mt-1 text-[11px]">{a.evidence.map((e: string, i: number) => <div key={i}>• {e}</div>)}</div>}
          </div>))}</div>
        <div className="mt-3 text-xs">{h.alert_history.slice().reverse().slice(0, 8).map((e: any, i: number) => <div key={i}><Badge tone={e.type === "alert_fired" ? "coral" : "green"}>{e.type === "alert_fired" ? "fired" : "cleared"}</Badge> {e.id} {e.note} <span className="text-faint">{bst(e.at)}</span></div>)}</div>
      </Card>

      <Card title="Chaos panel" subtitle="Kill things mid-incident and watch the platform degrade honestly. Nothing is lost or applied twice (idempotency keys and the outbox live in the shared store).">
        <div className="grid gap-3 md:grid-cols-4">
          {[
            { t: "LLM", i: Unplug, on: !!h.chaos?.llm_down, d: "Force the model down: the breaker opens, rules answer, every step says so." },
            { t: "collector", i: CloudOff, on: !!h.chaos?.collector_outage, d: "A 90 s Collector outage: Part II analysis runs in labelled degraded mode." },
            { t: "worker", i: Cpu, on: !h.worker.ok && h.worker.mode === "external", d: "Pause the worker: the API stays up; queued actions drain once when it returns." },
          ].map((c) => (
            <div key={c.t} className="rounded-xl border border-line p-3">
              <div className="flex items-center gap-2 text-sm font-semibold"><c.i size={16} className="text-coral" /> {c.t}</div>
              <div className="mt-1 text-xs text-muted">{c.d}</div>
              <Button className="mt-2" variant={c.on ? "primary" : "secondary"} onClick={() => chaos(c.t.toLowerCase() === "llm" ? "llm" : c.t, !c.on)}>{c.on ? "Restore" : "Break it"}</Button>
            </div>))}
          <div className="rounded-xl border border-coral/50 bg-coral/5 p-3">
            <div className="flex items-center gap-2 text-sm font-semibold"><Bomb size={16} className="text-coral" /> kill {h.instance}</div>
            <div className="mt-1 text-xs text-muted">Kills the API instance that served this page. The balancer stops routing to it within 2 s; the UI keeps working; the supervisor restarts it after 20 s.</div>
            <Button className="mt-2" onClick={() => chaos("instance", true)}><Zap size={14} /> Kill instance</Button>
          </div>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Recent spans (a span per request, stage, tool call and LLM call)">
          <div className="max-h-72 space-y-0.5 overflow-auto font-mono text-[11px]">{h.spans.slice().reverse().map((s: any, i: number) => (
            <div key={i} className="flex gap-2"><span className="w-14 shrink-0 text-right text-faint">{s.ms} ms</span><span className={s.name.startsWith("tool") || s.name.startsWith("llm") || s.name.startsWith("agent") ? "text-violet" : s.name.startsWith("stage") || s.name.startsWith("chain") ? "text-tea" : ""}>{s.name}</span><span className="truncate text-faint">{s.trace_id.slice(0, 8)} {s.attrs.instance}</span></div>))}</div>
        </Card>
        <Card title="Platform logs">
          <div className="max-h-72 space-y-0.5 overflow-auto font-mono text-[11px]">{h.logs.slice().reverse().map((l: any, i: number) => <div key={i}><span className="text-faint">{l.ts.slice(11, 19)}</span> <b>{l.level}</b> {l.msg}</div>)}</div>
        </Card>
      </div>
    </div>
  );
}
