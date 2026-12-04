import React, { useEffect, useState } from "react";
import { Bot, CircleStop, Power, RotateCcw, Save, Trash2 } from "lucide-react";
import { api, ApiErr, burnX, objectiveLabel, observeUrl, pct, post, put } from "../api";
import { Badge, Button, Card, cx, ErrorBox, Loading, OkBox, Segmented } from "../components/ui";
import { useApp } from "../App";

const LEVELS = [
  { v: "L0", t: "Observe", d: "read and explain only" },
  { v: "L1", t: "Suggest", d: "propose; a human confirms" },
  { v: "L2", t: "Act with approval", d: "acts after a named human approves" },
  { v: "L3", t: "Act within guardrails", d: "safe, reversible, allowlisted actions" },
];

function AgentControls({ role, onChange }: any) {
  const [st, setSt] = useState<any>(null);
  const [err, setErr] = useState<ApiErr | null>(null);
  const load = () => api("/agent").then(setSt).catch(setErr);
  useEffect(() => { load(); }, []);
  async function set(v: any) {
    setErr(null);
    try { setSt(await put("/agent/settings", { ...v, actor: role.actor, role: role.id })); onChange(); } catch (e: any) { setErr(e); }
  }
  if (!st) return <Card title="AI agent"><ErrorBox err={err} />{!err && <Loading />}</Card>;
  const s = st.settings, llm = st.llm;
  return (
    <Card title="AI agent: reasoning, autonomy and kill switch" subtitle="Swapping the reasoning adapter is a configuration change (statement Section 19). Levels and the kill switch are enforced by code, never by a prompt.">
      <ErrorBox err={err} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div>
          <div className="mb-1 text-xs text-muted">Reasoning adapter</div>
          <Segmented value={s.adapter} onChange={(v) => set({ adapter: v })} options={[{ value: "rules", label: "Rules" }, { value: "llm", label: "LLM" }, { value: "fault", label: "Fault" }]} />
          <div className="mt-3 text-xs text-muted">Free model chain: the first one that answers is used, then the next, then rules.</div>
          <ol className="mt-1 space-y-1">
            {(llm.chain || []).map((c: any, i: number) => (
              <li key={c.provider} className={cx("flex items-center gap-2 rounded-md border px-2 py-1 text-xs", c.available ? "border-violet/40 bg-violet/5" : "border-line")}>
                <span className="w-3 font-mono text-faint">{i + 1}</span>
                <b className="w-14 capitalize">{c.provider}</b>
                <span className="truncate font-mono text-faint" title={c.model}>{c.model}</span>
                <span className="ml-auto shrink-0"><Badge tone={c.available ? "violet" : c.configured ? "amber" : "gray"}>{c.available ? (c.provider === llm.provider ? "answering" : "standby") : c.detail}</Badge></span>
              </li>
            ))}
            <li className="flex items-center gap-2 rounded-md border border-line px-2 py-1 text-xs">
              <span className="w-3 font-mono text-faint">{(llm.chain || []).length + 1}</span><b className="w-14">Rules</b>
              <span className="text-faint">always available</span><span className="ml-auto"><Badge tone="gray">last resort</Badge></span>
            </li>
          </ol>
          {llm.last_error && <div className="mt-1 text-xs text-coral">{llm.last_error}</div>}
          <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={!!s.auto_investigate} onChange={(e) => set({ auto_investigate: e.target.checked })} /> Investigate automatically on detection</label>
        </div>
        <div>
          <div className="mb-1 text-xs text-muted">Autonomy cap (lower it to hold actions; per-action ceilings still apply)</div>
          <div className="space-y-1">
            {LEVELS.map((l) => (
              <button key={l.v} onClick={() => set({ level: l.v })} className={cx("flex w-full items-center gap-2 rounded-md border px-2.5 py-1.5 text-left text-sm", s.level === l.v ? "border-tea bg-tea/15" : "border-line hover:bg-surface2")}>
                <b className="w-7 font-mono">{l.v}</b><span>{l.t}</span><span className="ml-auto text-xs text-faint">{l.d}</span>
              </button>
            ))}
          </div>
          <div className="mt-1 text-xs text-faint">Per-action ceilings: {Object.entries(st.per_action || {}).map(([k, v]: any) => `${k} ${v}`).join(" · ")}</div>
        </div>
        <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-coral/40 bg-coral/5 p-4">
          <button onClick={() => set({ kill_switch: !s.kill_switch })} aria-label="Kill switch"
            className={cx("grid h-24 w-24 place-items-center rounded-full border-4 text-sm font-bold transition", s.kill_switch ? "border-coral bg-coral text-white" : "border-coral/70 bg-coral/15 text-coral hover:bg-coral/25")}>
            {s.kill_switch ? <Power size={34} /> : <CircleStop size={34} />}
          </button>
          <div className="text-sm font-semibold">{s.kill_switch ? "Kill switch is ON" : "Kill switch"}</div>
          <div className="text-center text-xs text-muted">{s.kill_switch ? "Every incident is at L0. The agent stops within one step and no action runs." : "Drops every incident to L0 (observe only) within one step."}</div>
        </div>
      </div>
    </Card>
  );
}

export default function ControlPanel() {
  const { role, bump } = useApp();
  const [slo, setSlo] = useState<any>(null);
  const [reading, setReading] = useState("part1");
  const [objective, setObjective] = useState(0.999);
  const [fill, setFill] = useState("sustained");
  const [disabled, setDisabled] = useState<string[]>([]);
  const [preview, setPreview] = useState<any[]>([]);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  const load = () => api("/slo").then((s) => {
    setSlo(s); setReading(s.reading); setFill(s.long_window_fill);
    setObjective(Object.values<any>(s.services)[0].objective);
    setDisabled(s.exclusions.filter((e: any) => !e.enabled).map((e: any) => e.id));
  }).catch(setErr);
  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (!slo) return;
    const q = { reading, objective, fill, disabled };
    Promise.all(["A", "B", "C", "D"].map((id) => api(observeUrl(id, q)).then((o) => ({ id, o }))))
      .then(setPreview).catch(setErr);
  }, [slo, reading, objective, fill, disabled.join(",")]);

  async function save() {
    setErr(null); setOk(null);
    try {
      await put("/config/settings", { reading, objective, long_window_fill: fill, disabled_exclusions: disabled, actor: role.actor });
      setOk("Configuration saved and recorded in the audit log. All views recompute from the same stored data."); bump(); load();
    } catch (e: any) { setErr(e); }
  }
  async function resetSettings() {
    await api("/config/settings", { method: "DELETE" }); setOk("Back to config/slo.yaml defaults."); bump(); load();
  }
  async function resetDemo() {
    await post("/admin/reset", {}); setOk("Demo data reset: incidents, history and saved settings cleared."); bump(); load();
  }

  if (!slo) return <div className="mx-auto max-w-6xl"><ErrorBox err={err} />{!err && <Loading />}</div>;

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Control panel</h1>
        <p className="text-sm text-muted">Configuration, not constants. Change the objective and watch every burn rate and tier decision move on the same stored data.</p>
      </div>
      <ErrorBox err={err} />
      {ok && <OkBox>{ok}</OkBox>}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Service level objective" subtitle="payments-api, measured at gateway-edge">
          <div className="mb-1 flex justify-between text-sm"><span className="text-muted">Objective</span><b className="text-2xl text-bud">{objectiveLabel(objective)}</b></div>
          <input type="range" min={0.99} max={0.9995} step={0.0005} value={objective} onChange={(e) => setObjective(Number(e.target.value))} className="w-full" />
          <div className="mt-1 flex justify-between text-xs text-faint"><span>99.0%</span><span>allowed error rate {pct(1 - objective, 2)}</span><span>99.95%</span></div>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <div>
              <div className="mb-1 text-xs text-muted">Data reading</div>
              <Segmented value={reading} onChange={(v) => { setReading(v); setFill(v === "corrected" ? "clean_prior" : "sustained"); }}
                options={[{ value: "part1", label: "Part I" }, { value: "corrected", label: "Corrected" }]} />
            </div>
            <div>
              <div className="mb-1 text-xs text-muted">Long-window assumption</div>
              <Segmented value={fill} onChange={setFill} options={[{ value: "sustained", label: "Sustained" }, { value: "clean_prior", label: "Clean prior" }]} />
            </div>
          </div>
        </Card>

        <Card title="Exclusion rules" subtitle="From config/slo.yaml. Each one is auditable and can be switched off.">
          <div className="space-y-2">
            {slo.exclusions.map((e: any) => {
              const off = disabled.includes(e.id);
              return (
                <label key={e.id} className="flex cursor-pointer items-start gap-3 rounded-lg border border-line bg-surface2/50 p-2.5">
                  <input type="checkbox" checked={!off} onChange={() => setDisabled(off ? disabled.filter((d) => d !== e.id) : [...disabled, e.id])} className="mt-1 accent-[rgb(var(--tea))]" />
                  <div className="text-sm">
                    <div className="font-mono">{e.id} {off && <Badge tone="amber">off</Badge>}</div>
                    <div className="text-xs text-faint">{e.description} · match {JSON.stringify(e.match)}</div>
                  </div>
                </label>
              );
            })}
          </div>
        </Card>
      </div>

      <Card title="Live preview" subtitle="Unsaved values, recomputed from stored telemetry">
        {preview.length === 0 ? <Loading /> : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {preview.map(({ id, o }) => (
              <div key={id} className="rounded-lg border border-line bg-surface2/50 p-3">
                <div className="text-xs text-faint">Scenario {id}</div>
                <div className="text-sm">{o.title}</div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className={cx("text-xl font-semibold", o.burn.pages ? "text-coral" : "text-leaf")}>{burnX(o.burn.single_window_burn)}</span>
                  {o.burn.pages ? <Badge tone="coral">page · tier {o.burn.fired_tiers.join(",")}</Badge> : <Badge tone="green">no page</Badge>}
                </div>
                <div className="text-xs text-muted">user-visible {pct(o.sli.requests.user_visible.error_rate)}</div>
              </div>
            ))}
          </div>
        )}
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="primary" onClick={save}><Save size={14} /> Save configuration</Button>
          <Button onClick={resetSettings}><RotateCcw size={14} /> Use slo.yaml defaults</Button>
          <Button variant="danger" onClick={resetDemo}><Trash2 size={14} /> Reset demo data</Button>
        </div>
      </Card>

      <AgentControls role={role} onChange={() => { bump(); }} />
    </div>
  );
}
