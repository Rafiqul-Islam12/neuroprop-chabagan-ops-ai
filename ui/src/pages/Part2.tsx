import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Layers, Play, Search, SlidersHorizontal } from "lucide-react";
import { api, ApiErr, post } from "../api";
import { Badge, Button, Card, cx, ErrorBox, Loading, OkBox, Spinner } from "../components/ui";
import { AnalysisView } from "../components/part2";
import { useApp } from "../App";

export default function Part2() {
  const { sid } = useParams();
  const nav = useNavigate();
  const { role, bump } = useApp();
  const [list, setList] = useState<any[] | null>(null);
  const [rep, setRep] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<any>(null);
  useEffect(() => { api("/part2/scenarios").then(setList).catch(setErr); }, []);
  useEffect(() => { if (!sid && list?.length) nav(`/part2/${list[0].id}`); }, [sid, list]);
  useEffect(() => {
    if (!sid) return;
    setRep(null); setOk(null); setErr(null);
    api(`/part2/scenarios/${sid}/analyse`).then(setRep).catch(setErr);
  }, [sid]);
  async function replay() {
    setBusy(true); setErr(null); setOk(null);
    try {
      const r = await post(`/part2/scenarios/${sid}/replay`, { actor: role.actor, role: role.id });
      setOk(r); bump();
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const main = (list || []).filter((s) => s.kind === "advanced");
  const vars = (list || []).filter((s) => s.kind === "variant");
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><Layers className="text-tea" /> Forensics lab: 72 hours, eight stages</h1>
          <p className="text-sm text-muted">Each fixture is three days of 1-minute counters, OTLP traces and logs, and change events from Git, GitOps, Kubernetes audit and feature flags.</p>
        </div>
        {sid && <div className="flex gap-2">
          <Link to={`/playground?like=${sid}`}><Button variant="ghost"><SlidersHorizontal size={14} /> Try with my values</Button></Link>
          <Button variant="primary" onClick={replay} disabled={busy}>{busy ? <Spinner /> : <Play size={14} />} Open incident + run the agent</Button>
        </div>}
      </div>
      <ErrorBox err={err} />
      {ok && (
        <OkBox>{ok.incident ? <>Incident <Link className="font-semibold underline" to={`/incidents/${ok.incident.id}`}>{ok.incident.id}</Link> {ok.incident.status}{ok.agent_run?.run_id ? <> · agent <Link className="underline" to={`/agent/${ok.incident.id}`}>{ok.agent_run.run_id}</Link>: {ok.agent_run.stop_reason}</> : null}{ok.duplicate_of ? " (same window: linked, no duplicate)" : ""}</> : <>No incident: {ok.reason}</>}</OkBox>
      )}
      <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
        <Card title="Scenarios">
          {!list && <Loading />}
          <div className="space-y-1">{main.map((s) => (
            <Link key={s.id} to={`/part2/${s.id}`} className={cx("flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm", s.id === sid ? "bg-tea text-white" : "hover:bg-surface2")}>
              <b className={cx("grid h-6 w-6 place-items-center rounded-full text-xs", s.id === sid ? "bg-white text-tea" : "bg-[#704CDC] text-white")}>{s.id}</b><span className="truncate">{s.title}</span>
            </Link>))}</div>
          <div className="mt-3 text-[11px] font-semibold uppercase tracking-wider text-faint">Variants</div>
          <div className="mt-1 space-y-0.5">{vars.map((s) => (
            <Link key={s.id} to={`/part2/${s.id}`} className={cx("block truncate rounded-lg px-2 py-1 text-xs", s.id === sid ? "bg-tea text-white" : "text-muted hover:bg-surface2")} title={s.title}>{s.id}</Link>))}</div>
        </Card>
        <div className="min-w-0">
          {sid && !rep && !err && <Card><Loading label="Running the eight-stage chain over 72 hours" /></Card>}
          {rep && (<>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Badge tone="violet">{rep.scenario}</Badge><span className="font-semibold">{rep.title}</span>
              {rep.stopped_at && <Badge tone="amber">chain stopped at {rep.stopped_at}</Badge>}
            </div>
            <AnalysisView rep={rep} />
          </>)}
        </div>
      </div>
    </div>
  );
}
