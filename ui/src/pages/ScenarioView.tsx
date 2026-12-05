import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, CircleSlash, FileDiff, Info, Play, Save, SlidersHorizontal, Split } from "lucide-react";
import { api, ApiErr, bst, burnX, num, objectiveLabel, observeUrl, pct, post, put } from "../api";
import { Badge, Bar, Button, Card, cx, ErrorBox, Loading, OkBox, Segmented, Spinner } from "../components/ui";
import { useApp } from "../App";

const SCEN = ["A", "B", "C", "D", "E", "F", "G", "H"];
const PRESETS = [0.99, 0.995, 0.999, 0.9995];

function BudgetRing({ remaining }: { remaining: number }) {
  const r = 46, c = 2 * Math.PI * r;
  const tone = remaining > 0.75 ? "rgb(var(--leaf))" : remaining > 0.4 ? "rgb(var(--amber))" : "rgb(var(--coral))";
  return (
    <svg viewBox="0 0 120 120" className="h-32 w-32">
      <circle cx="60" cy="60" r={r} style={{ stroke: "rgb(var(--line))" }} strokeWidth="10" fill="none" />
      <circle cx="60" cy="60" r={r} style={{ stroke: tone }} strokeWidth="10" fill="none" strokeLinecap="round"
        strokeDasharray={`${c * Math.max(0, Math.min(1, remaining))} ${c}`} transform="rotate(-90 60 60)" />
      <text x="60" y="58" textAnchor="middle" style={{ fill: "rgb(var(--ink))", fontSize: 18, fontWeight: 600 }}>{pct(remaining, 1)}</text>
      <text x="60" y="76" textAnchor="middle" style={{ fill: "rgb(var(--faint))", fontSize: 10 }}>budget left</text>
    </svg>
  );
}

function heat(burn: number, factor: number) {
  const r = burn / factor;
  if (r >= 1) return "bg-coral/25 border-coral/60 text-coral";
  if (r >= 0.5) return "bg-amber/20 border-amber/50 text-amber";
  return "bg-tea/10 border-line text-muted";
}

export default function ScenarioView() {
  const { id = "A" } = useParams();
  const nav = useNavigate();
  const { role, bump } = useApp();
  const [slo, setSlo] = useState<any>(null);
  const [reading, setReading] = useState<string>("");
  const [objective, setObjective] = useState<number>(0);
  const [fill, setFill] = useState<string>("");
  const [disabled, setDisabled] = useState<string[]>([]);
  const [data, setData] = useState<any>(null);
  const [evidence, setEvidence] = useState<any>({});
  const [err, setErr] = useState<ApiErr | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Load saved configuration once; the controls below start from it.
  useEffect(() => {
    api("/slo").then((s) => {
      setSlo(s);
      setReading(s.reading);
      setObjective(Object.values<any>(s.services)[0].objective);
      setFill(s.long_window_fill);
      setDisabled(s.exclusions.filter((e: any) => !e.enabled).map((e: any) => e.id));
    }).catch(setErr);
  }, []);

  const query = useMemo(() => ({ reading, objective, fill, disabled }), [reading, objective, fill, disabled]);

  useEffect(() => {
    if (!reading) return;
    let alive = true;
    const t = setTimeout(() => {
      api(observeUrl(id, query)).then((d) => alive && (setData(d), setErr(null))).catch((e) => alive && setErr(e));
    }, 120);
    return () => { alive = false; clearTimeout(t); };
  }, [id, query]);

  useEffect(() => {
    if (!reading) return;
    Promise.all(["revisions", "metrics", "logs", "spans"].map((k) =>
      api(`/observations?scenario=${id}&reading=${reading}&kind=${k}`).then((r) => [k, r.items])))
      .then((pairs) => setEvidence(Object.fromEntries(pairs))).catch(() => setEvidence({}));
  }, [id, reading]);

  async function saveConfig() {
    setBusy(true); setSaved(null);
    try {
      await put("/config/settings", { reading, objective, long_window_fill: fill, disabled_exclusions: disabled, actor: role.actor });
      setSaved("Saved to configuration. Every view now recomputes from the same stored data.");
      bump();
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }

  async function replay() {
    setBusy(true);
    try {
      const r = await post(`/scenarios/${id}/replay`, { reading, actor: role.actor });
      bump();
      if (r.incident) nav(`/incidents/${r.incident.id}`);
      else setSaved(`No incident opened: ${r.reason}`);
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }

  if (!slo || !data) return <div className="mx-auto max-w-7xl"><ErrorBox err={err} />{!err && <Loading />}</div>;

  const req = data.sli.requests, met = data.sli.metrics, burn = data.burn;
  const raw = req.raw, uv = req.user_visible;
  const removedTotal = raw.total - uv.total;

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-1.5">
            {SCEN.map((s) => (
              <button key={s} onClick={() => nav(`/scenarios/${s}`)}
                className={cx("h-8 w-8 rounded-md border text-sm font-medium", s === id ? "border-tea bg-tea text-onTea" : "border-line bg-surface2 text-muted hover:text-ink")}>{s}</button>
            ))}
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">Scenario {id}: {data.title}</h1>
          <p className="text-sm text-muted">Window {bst(data.window.start)} → {bst(data.window.end)} · {num(data.window.rps)} req/s · measured at gateway-edge</p>
        </div>
        <div className="flex gap-2">
          <Link to={`/playground?like=${id}`}><Button variant="ghost"><SlidersHorizontal size={14} /> Try with my values</Button></Link>
          <Button onClick={saveConfig} disabled={busy}><Save size={14} /> Save as configuration</Button>
          <Button variant="primary" onClick={replay} disabled={busy}>{busy ? <Spinner /> : <Play size={14} />} Replay into platform</Button>
        </div>
      </div>

      <ErrorBox err={err} />
      {saved && <OkBox>{saved}</OkBox>}

      {/* Controls: preview changes live; "Save as configuration" persists them. */}
      <Card title="What-if controls" subtitle="Change the objective, the reading or an exclusion. The indicator recomputes from the stored telemetry, no re-ingest.">
        <div className="grid gap-4 lg:grid-cols-4">
          <div>
            <div className="mb-1 text-xs text-muted">Data reading (statement Section 17)</div>
            <Segmented value={reading} onChange={setReading} options={[{ value: "part1", label: "Part I" }, { value: "corrected", label: "Corrected" }]} />
          </div>
          <div className="lg:col-span-2">
            <div className="mb-1 flex justify-between text-xs text-muted"><span>Objective</span><b className="text-ink">{objectiveLabel(objective)}</b></div>
            <input type="range" min={0.99} max={0.9995} step={0.0005} value={objective} onChange={(e) => setObjective(Number(e.target.value))} className="w-full" />
            <div className="mt-1 flex gap-1.5">
              {PRESETS.map((p) => <button key={p} onClick={() => setObjective(p)} className={cx("rounded border px-2 py-0.5 text-xs", objective === p ? "border-tea text-bud" : "border-line text-faint")}>{objectiveLabel(p)}</button>)}
            </div>
          </div>
          <div>
            <div className="mb-1 text-xs text-muted">Windows longer than the data</div>
            <Segmented value={fill} onChange={setFill} options={[{ value: "sustained", label: "Sustained" }, { value: "clean_prior", label: "Clean prior" }]} />
          </div>
        </div>
      </Card>

      {/* The headline: naive vs honest */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Is the objective actually burning?" subtitle="The dashboard counts every request payments-api handled. The indicator counts only what a user could see.">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-coral/30 bg-coral/5 p-4">
              <div className="text-xs text-muted">Naive dashboard</div>
              <div className="mt-1 text-4xl font-semibold text-coral">{pct(raw.error_rate)}</div>
              <div className="mt-1 text-sm text-muted">{num(raw.errors)} / {num(raw.total)} requests · burn {burnX(data.naive_burn)}</div>
            </div>
            <div className={cx("rounded-lg border p-4", burn.pages ? "border-amber/40 bg-amber/5" : "border-tea/40 bg-tea/5")}>
              <div className="text-xs text-muted">Honest user-visible indicator</div>
              <div className={cx("mt-1 text-4xl font-semibold", burn.pages ? "text-amber" : "text-leaf")}>{pct(uv.error_rate)}</div>
              <div className="mt-1 text-sm text-muted">{num(uv.errors)} / {num(uv.total)} · SLI {pct(uv.sli, 3)} · burn {burnX(burn.single_window_burn)}</div>
            </div>
          </div>
          <div className={cx("mt-3 flex items-start gap-2 rounded-lg border p-3 text-sm",
            data.continue_chain ? "border-amber/40 bg-amber/10" : "border-tea/40 bg-tea/10")}>
            {data.continue_chain ? <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber" /> : <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-leaf" />}
            <div>
              <b>{data.continue_chain ? "Continue to attribution." : "The chain ends at Observe."}</b>{" "}
              {data.continue_chain ? (burn.pages ? `Paging on tier ${burn.fired_tiers.join(", ")}.` : burn.tickets ? "A ticket tier fires; no page." : data.anomalies?.length ? "The indicator is fine, but part of the traffic is unhealthy (second lens below)." : "Burning, but no tier pages yet.") : data.stop_reason}
            </div>
          </div>
        </Card>

        <Card title="Error budget" subtitle={`${slo && Object.values<any>(slo.services)[0].window_days}-day window, occurrences method`}>
          <div className="flex items-center gap-4">
            <BudgetRing remaining={burn.budget.remaining_fraction} />
            <div className="space-y-1 text-sm">
              <div className="text-muted">Budget ≈ <b className="text-ink">{num(burn.budget.budget_requests)}</b> failed requests</div>
              <div className="text-muted">This window used <b className="text-ink">{num(burn.budget.consumed_requests)}</b></div>
              <div className="text-muted">= <b className="text-ink">{pct(burn.budget.consumed_fraction)}</b> of the budget</div>
            </div>
          </div>
        </Card>
      </div>

      {/* Exclusions */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Exclusions applied" subtitle="Each rule says what it removed, and the indicator you would get without it. Switch one off to see the consequence.">
          <div className="space-y-3">
            {req.exclusions.map((e: any) => {
              const isOff = disabled.includes(e.rule_id);
              return (
                <div key={e.rule_id} className="rounded-lg border border-line bg-surface2/50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <button onClick={() => setDisabled(isOff ? disabled.filter((d) => d !== e.rule_id) : [...disabled, e.rule_id])}
                        className={cx("relative h-5 w-9 rounded-full border transition", isOff ? "border-line bg-line" : "border-tea bg-tea")}
                        aria-label={`toggle ${e.rule_id}`}>
                        <span className={cx("absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white transition", isOff ? "left-0.5" : "left-[18px]")} />
                      </button>
                      <span className="font-mono text-sm">{e.rule_id}</span>
                      {isOff && <Badge tone="amber">off</Badge>}
                    </div>
                    <div className="text-sm text-muted">removed <b className="text-ink">{num(e.removed_total)}</b> · without it: <b className={e.error_rate_without > uv.error_rate * 1.5 ? "text-coral" : "text-ink"}>{e.error_rate_without === null ? "–" : pct(e.error_rate_without)}</b></div>
                  </div>
                  <div className="mt-2"><Bar value={raw.total ? e.removed_total / raw.total : 0} tone={e.removed_total ? "leaf" : "tea"} /></div>
                  <div className="mt-1.5 text-xs text-faint">{e.explanation}</div>
                </div>
              );
            })}
            <div className="text-xs text-faint">Raw {num(raw.total)} requests → {num(removedTotal)} excluded → {num(uv.total)} user-visible requests.</div>
          </div>
        </Card>

        <Card title="Two independent paths" subtitle="Request observations vs labelled metric counters">
          <div className={cx("mb-3 flex items-center gap-2 rounded-lg border p-2.5 text-sm", data.sli.paths_agree ? "border-tea/40 bg-tea/10 text-bud" : "border-amber/40 bg-amber/10 text-amber")}>
            <Split size={16} /> {data.sli.paths_agree ? "Both paths give the same indicator" : "The two paths disagree: review the labels"}
          </div>
          <table className="w-full text-sm">
            <tbody>
              <tr className="border-b border-line"><td className="py-1.5 text-muted">Request path</td><td className="text-right font-mono">{num(req.user_visible.errors)} / {num(req.user_visible.total)}</td></tr>
              <tr className="border-b border-line"><td className="py-1.5 text-muted">Metric path</td><td className="text-right font-mono">{num(met.user_visible.errors)} / {num(met.user_visible.total)}</td></tr>
            </tbody>
          </table>
          <div className="mt-2 space-y-1 text-xs text-faint">
            {met.exclusions.filter((e: any) => e.removed_total || e.note).map((e: any) => <div key={e.rule_id}>{e.explanation}{e.note ? ` (${e.note})` : ""}</div>)}
            {met.notes.map((n: string) => <div key={n} className="text-amber">{n}</div>)}
          </div>
        </Card>
      </div>

      {/* Burn ladder */}
      <Card title="Multi-window burn-rate ladder" subtitle="A tier fires only when its long AND short window both burn at or above the factor. Thresholds shown as applied.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead><tr className="text-left text-xs text-faint"><th className="py-1">Tier</th><th>Windows</th><th>Factor</th><th>Long window burn</th><th>Short window burn</th><th>Decision</th></tr></thead>
            <tbody>
              {burn.tiers.map((t: any) => (
                <tr key={t.tier} className="border-t border-line">
                  <td className="py-2 font-medium">Tier {t.tier}</td>
                  <td className="text-muted">{t.long.window} / {t.short.window}</td>
                  <td className="font-mono">≥ {t.factor}×</td>
                  <td><span className={cx("inline-block min-w-[86px] rounded border px-2 py-0.5 font-mono", heat(t.long.burn, t.factor))}>{burnX(t.long.burn)}</span>{!t.long.covered_by_data && <span className="ml-1 text-[11px] text-faint">assumed</span>}</td>
                  <td><span className={cx("inline-block min-w-[86px] rounded border px-2 py-0.5 font-mono", heat(t.short.burn, t.factor))}>{burnX(t.short.burn)}</span></td>
                  <td>{t.fires ? <Badge tone={t.action === "page" ? "coral" : "amber"}>fires · {t.action}</Badge> : <Badge tone="green">quiet</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-3 flex flex-wrap gap-3 text-sm">
          <span className="text-muted">Single-window burn (5 min only): <b className="text-ink">{burnX(burn.single_window_burn)}</b></span>
          <span className="text-muted">Decision: {burn.pages ? <Badge tone="coral">page</Badge> : <Badge tone="green">no page</Badge>}</span>
          {burn.seconds_to_page != null && <span className="text-amber">If the rate holds, a tier pages in about {burn.seconds_to_page} s</span>}
        </div>
      </Card>

      {/* Second lens: excluded or partial traffic that is still unhealthy */}
      {data.anomalies?.length > 0 && (
        <Card title="Second lens: excluded traffic is not forgotten" subtitle="The SLO ignores these on purpose, but they are real users or real replicas, so the platform still watches them.">
          <ul className="space-y-1.5 text-sm">
            {data.anomalies.map((a: any) => (
              <li key={a.kind + a.scope} className="flex gap-2"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber" />
                <span><b>{a.scope}</b>: <span className="text-muted">{a.detail}</span></span></li>
            ))}
          </ul>
        </Card>
      )}

      {/* Notes and errata */}
      {(data.notes?.length > 0) && (
        <Card title="Assumptions and notes" subtitle="Stated, so a reviewer can disagree with them">
          <ul className="space-y-1.5 text-sm">
            {data.notes.map((n: string) => <li key={n} className="flex gap-2 text-muted"><Info size={14} className="mt-0.5 shrink-0 text-sky" />{n}</li>)}
          </ul>
        </Card>
      )}

      {/* Evidence preview (feeds attribution in S3) */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Configuration changes in this window" subtitle="From infra/mesh history. Attribution (next step) reads these.">
          {(evidence.revisions || []).length === 0 && <div className="flex items-center gap-2 text-sm text-faint"><CircleSlash size={14} /> no revisions recorded</div>}
          <div className="space-y-2">
            {(evidence.revisions || []).map((r: any) => (
              <div key={r.id} className="rounded-lg border border-line bg-surface2/50 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <FileDiff size={14} className="text-leaf" /><span className="font-mono">{r.commit_sha}</span>
                  <span className="text-muted">{r.object_kind}/{r.object_name}</span>
                  {r.is_emergency && <Badge tone="amber">emergency</Badge>}
                </div>
                <div className="mt-1 font-mono text-xs text-muted">{r.field}: <span className="text-coral line-through">{r.previous_value}</span> → <span className="text-leaf">{r.current_value}</span></div>
                <div className="mt-1 text-xs text-faint">{r.author} · {bst(r.committed_at)} · “{r.message}”</div>
              </div>
            ))}
          </div>
        </Card>
        <Card title="Raw evidence" subtitle="Metric series, proxy log lines and trace spans held for this window">
          <div className="max-h-80 space-y-3 overflow-y-auto pr-1 text-xs">
            <div>
              <div className="mb-1 font-medium text-muted">Metrics</div>
              {(evidence.metrics || []).map((m: any) => (
                <div key={m.id} className="flex justify-between gap-2 border-b border-line/60 py-1 font-mono">
                  <span className="truncate"><span className="text-faint">{m.id}</span> {m.name}{"{"}{Object.entries(m.labels).map(([k, v]) => `${k}="${v}"`).join(",")}{"}"}</span>
                  <span className="text-ink">{num(m.value)}</span>
                </div>
              ))}
            </div>
            <div>
              <div className="mb-1 font-medium text-muted">Logs</div>
              {(evidence.logs || []).map((l: any) => <div key={l.id} className="border-b border-line/60 py-1 font-mono text-faint"><span className="text-muted">{l.id}</span> [{l.service}] {l.message}</div>)}
            </div>
            <div>
              <div className="mb-1 font-medium text-muted">Spans</div>
              {(evidence.spans || []).map((s: any) => <div key={s.id} className="border-b border-line/60 py-1 font-mono text-faint"><span className="text-muted">{s.id}</span> {s.service} {s.span_kind} {s.status_code} {s.attributes?.["http.response.status_code"] ?? ""}</div>)}
            </div>
          </div>
        </Card>
      </div>
      {data.errata && <div className="text-xs text-faint">Errata note on this fixture: {data.errata}</div>}
    </div>
  );
}
