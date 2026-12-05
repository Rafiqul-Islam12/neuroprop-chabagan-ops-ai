import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, CheckCircle2, Play, ShieldAlert, SlidersHorizontal, Split, XCircle } from "lucide-react";
import { api, ApiErr, burnX, objectiveLabel, observeUrl, pct, post } from "../api";
import { Badge, Button, Card, ErrorBox, Loading, OkBox, SeverityBadge, Spinner, Stat } from "../components/ui";
import { useApp } from "../App";

export default function CommandCenter() {
  const { role, refreshKey, bump } = useApp();
  const nav = useNavigate();
  const [slo, setSlo] = useState<any>(null);
  const [rows, setRows] = useState<any[] | null>(null);
  const [incidents, setIncidents] = useState<any[]>([]);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<any>(null);

  useEffect(() => {
    let alive = true;
    setErr(null);
    (async () => {
      try {
        const [s, scen, inc] = await Promise.all([api("/slo"), api("/scenarios"), api("/incidents")]);
        if (!alive) return;
        setSlo(s); setIncidents(inc);
        const obs = await Promise.all(scen.map((x: any) => api(observeUrl(x.id)).then((o) => ({ ...x, o }))));
        if (alive) setRows(obs);
      } catch (e: any) { if (alive) setErr(e); }
    })();
    return () => { alive = false; };
  }, [refreshKey]);

  async function replay(id: string) {
    setBusy(id); setMsg(null); setErr(null);
    try {
      const r = await post(`/scenarios/${id}/replay`, { actor: role.actor });
      if (r.incident) {
        setMsg({ id: r.incident.id, dup: r.duplicate_of, sev: r.incident.severity, scenario: id });
      } else {
        setMsg({ none: true, reason: r.reason, scenario: id });
      }
      bump();
    } catch (e: any) { setErr(e); } finally { setBusy(null); }
  }

  const open = incidents.filter((i) => i.status !== "RESOLVED");
  const sev1 = open.filter((i) => i.severity === "SEV-1").length;
  const objective = slo ? Object.values<any>(slo.services)[0]?.objective : null;

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Command center</h1>
          <p className="text-sm text-muted">Is the objective actually burning, or is the dashboard misleading? Each card computes the user-visible indicator at the edge, honestly.</p>
        </div>
        {slo && (
          <div className="flex items-center gap-2">
            <Badge tone="green">objective {objectiveLabel(objective)}</Badge>
            <Badge tone="sky">reading: {slo.reading}</Badge>
            <Badge tone="gray">long windows: {slo.long_window_fill.replace("_", " ")}</Badge>
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Open incidents" value={open.length} sub={`${incidents.length} recorded in total`} />
        <Stat label="SEV-1 open" value={sev1} tone={sev1 ? "coral" : "leaf"} sub="paging on measured burn" />
        <Stat label="Scenarios loaded" value={rows ? rows.length : "…"} sub="fixtures A-H" tone="bud" />
        <Stat label="Burn ladder" value="4 tiers" sub="long AND short window" tone="tea" />
      </div>

      <ErrorBox err={err} />
      {msg && !msg.none && (
        <OkBox>
          Scenario {msg.scenario} replayed: {msg.dup ? <>same window as open incident <b>{msg.dup}</b>, linked, no duplicate.</> :
            <>incident <b>{msg.id}</b> opened at <SeverityBadge sev={msg.sev} />.</>}{" "}
          <Link className="text-leaf underline" to={`/incidents/${msg.id}`}>Open it</Link>
        </OkBox>
      )}
      {msg && msg.none && <OkBox>Scenario {msg.scenario}: no incident opened. {msg.reason}</OkBox>}

      {!rows && !err && <Loading />}
      {rows && (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {rows.map(({ id, title, o }) => {
            const req = o.sli.requests;
            const pages = o.burn.pages;
            const naiveHigh = req.raw.error_rate > req.user_visible.error_rate * 1.5;
            return (
              <div key={id} className="rise flex flex-col rounded-xl border border-line bg-surface p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs text-faint">Scenario {id}</div>
                    <div className="font-medium leading-snug">{title}</div>
                  </div>
                  {pages ? <Badge tone="coral"><ShieldAlert size={12} /> page</Badge> : <Badge tone="green">no page</Badge>}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <div>
                    <div className="text-[11px] text-faint">Dashboard says</div>
                    <div className={naiveHigh ? "text-lg font-semibold text-coral line-through decoration-coral/60" : "text-lg font-semibold text-muted"}>
                      {pct(req.raw.error_rate)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-faint">Users actually see</div>
                    <div className={pages ? "text-lg font-semibold text-amber" : "text-lg font-semibold text-leaf"}>{pct(req.user_visible.error_rate)}</div>
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  <span>burn <b className="text-ink">{burnX(o.burn.single_window_burn)}</b></span>
                  <span>·</span>
                  {o.sli.paths_agree
                    ? <span className="inline-flex items-center gap-1 text-leaf"><Split size={12} /> two paths agree</span>
                    : <span className="inline-flex items-center gap-1 text-amber"><XCircle size={12} /> paths differ</span>}
                </div>
                <div className="mt-2 text-xs text-faint">
                  {req.exclusions.filter((e: any) => e.removed_total > 0).map((e: any) => (
                    <div key={e.rule_id}><CheckCircle2 size={11} className="mr-1 inline text-tea" />{e.explanation}</div>
                  ))}
                  {req.exclusions.every((e: any) => e.removed_total === 0) && <div>no exclusion applied</div>}
                </div>
                <div className="mt-auto flex items-center gap-2 pt-3">
                  <Button variant="primary" onClick={() => replay(id)} disabled={busy === id}>
                    {busy === id ? <Spinner /> : <Play size={14} />} Replay
                  </Button>
                  <Button variant="ghost" onClick={() => nav(`/scenarios/${id}`)}>Analyse <ArrowRight size={14} /></Button>
                  <Link to={`/playground?like=${id}`} title="Try a scenario like this with your own values"><Button variant="ghost"><SlidersHorizontal size={14} /> My values</Button></Link>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {incidents.length > 0 && (
        <Card title="Latest incidents" right={<Link to="/incidents" className="text-sm text-leaf">All incidents</Link>}>
          <div className="divide-y divide-line">
            {incidents.slice(0, 5).map((i) => (
              <Link key={i.id} to={`/incidents/${i.id}`} className="flex items-center gap-3 py-2 text-sm hover:bg-surface2/60">
                <span className="w-16 font-mono text-muted">{i.id}</span>
                <SeverityBadge sev={i.severity} />
                <Badge tone="gray">{i.status.toLowerCase()}</Badge>
                <span className="truncate text-muted">{i.summary}</span>
              </Link>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
