import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { GraduationCap, Plus } from "lucide-react";
import { api, ApiErr, post } from "../api";
import { Badge, Button, Card, ErrorBox, Loading, OkBox } from "../components/ui";
import { Ring } from "../components/viz";
import { useApp } from "../App";

export default function Learn() {
  const { role, refreshKey, bump } = useApp();
  const [c, setC] = useState<any>(null);
  const [inc, setInc] = useState<any[]>([]);
  const [form, setForm] = useState({ object: "configmap/ledger-limits", verdict: "cause", note: "ops confirmed the configmap patch was the change" });
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  useEffect(() => { api("/learn/calibration").then(setC).catch(setErr); api("/incidents").then(setInc).catch(() => null); }, [refreshKey]);
  async function add() {
    setErr(null); setOk(null);
    try { await post("/learn/corrections", { ...form, actor: role.actor, role: role.id }); setOk("Correction stored. Replay K in the Part II lab: the ranking now changes, and the incident says which correction changed it."); bump(); }
    catch (e: any) { setErr(e); }
  }
  if (!c) return <div className="mx-auto max-w-7xl"><ErrorBox err={err} />{!err && <Loading />}</div>;
  const pm = inc.filter((i) => i.postmortem);
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><GraduationCap className="text-tea" /> Learn (R14)</h1>
        <p className="text-sm text-muted">Calibration measured on this database, post-incident reviews, and operator corrections that change later decisions.</p>
      </div>
      <ErrorBox err={err} />{ok && <OkBox>{ok}</OkBox>}
      <Card title="Calibration" subtitle={c.method}>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="text-center"><Ring value={c.attribution_precision ?? 0} label={`attribution precision (${c.confirmed}/${c.reviewed} reviewed)`} />{c.attribution_precision === null && <div className="text-[11px] text-faint">confirm or correct an attribution to measure</div>}</div>
          <div className="text-center"><Ring value={c.correct_abstention_rate ?? 0} color="rgb(var(--violet))" label={`correct abstentions (${c.abstentions} declined)`} /></div>
          <div className="text-center"><Ring value={c.evidence_path_validity ?? 0} color="rgb(var(--sky))" label={`evidence paths valid (${c.evidence_paths})`} /></div>
        </div>
        <div className="mt-2 text-center text-[11px] text-faint">{c.label}</div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Operator corrections" subtitle="Stored as events; the attribution stage reuses them on the next incident.">
          <div className="grid gap-2 sm:grid-cols-[1fr_120px]">
            <input className="rounded-md border border-line bg-surface px-2 py-1.5 text-sm" value={form.object} onChange={(e) => setForm({ ...form, object: e.target.value })} placeholder="object, e.g. configmap/ledger-limits" />
            <select className="rounded-md border border-line bg-surface px-2 py-1.5 text-sm" value={form.verdict} onChange={(e) => setForm({ ...form, verdict: e.target.value })}>
              <option value="cause">is the cause</option><option value="ruled_out">is not the cause</option><option value="contributing">contributing</option>
            </select>
            <input className="rounded-md border border-line bg-surface px-2 py-1.5 text-sm sm:col-span-2" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="why" />
          </div>
          <Button className="mt-2" variant="primary" onClick={add}><Plus size={14} /> Store correction</Button>
          <div className="mt-3 space-y-1 text-sm">{c.corrections.map((x: any) => (
            <div key={x.id} className="rounded-lg bg-surface2 p-2 text-xs"><Badge tone="sky">{x.id}</Badge> <b>{x.object || x.field}</b> {x.verdict ? `→ ${x.verdict}` : x.kind === "plan_edit" ? `plan edit ${x.from} → ${x.to}` : ""} <span className="text-muted">{x.note}</span></div>))}
            {c.corrections.length === 0 && <div className="text-xs text-faint">none yet</div>}</div>
        </Card>
        <Card title="Post-incident reviews" subtitle="Generated from the event history on each incident page.">
          {pm.length === 0 && <div className="text-sm text-muted">None yet. Open an incident and press Generate in its post-incident review card.</div>}
          <div className="space-y-1">{pm.map((i) => <Link key={i.id} to={`/incidents/${i.id}`} className="block rounded-lg border border-line p-2 text-sm hover:bg-surface2"><b>{i.id}</b> <span className="text-muted">{i.summary.slice(0, 90)}</span></Link>)}</div>
        </Card>
      </div>
    </div>
  );
}
