import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Bot, Brain, Compass, FlaskConical, GitPullRequest, Hand, Layers, ShieldCheck, Siren, Sparkles, Wrench } from "lucide-react";
import { api } from "../api";
import { Badge, Button, Card, cx } from "../components/ui";
import { StageFlow, TeaLeaf } from "../components/viz";

const STAGE_COLOR: Record<string, string> = {
  Observe: "#167A46", Attribute: "#704CDC", Decide: "#C47C10", Remediate: "#D6483A", Verify: "#167A46",
  Collect: "#1E7CBA", Correlate: "#5C961C", Meta: "#1E7CBA", Serve: "#0E4028", Learn: "#1E7CBA", Agent: "#704CDC", Guardrails: "#704CDC",
};
const SCEN = [
  ["A", "Pool collapsed"], ["B", "Canary failing"], ["C", "Mesh shedding"], ["D", "Retries amplified"], ["E", "Pod crash"],
  ["F", "Emergency change"], ["G", "Self-heal fight"], ["H", "Fix made it worse"], ["I", "Two changes"], ["J", "Delayed effect"],
  ["K", "Change outside Git"], ["L", "Cause outside mesh"], ["M", "Metastable storm"], ["N", "Gray failure"], ["O", "Alert storm"],
  ["P", "Blind spot"], ["Q", "Prompt injection"], ["R", "Faulty model"],
];

export default function Home() {
  const [req, setReq] = useState<any[]>([]);
  const [inc, setInc] = useState<any[]>([]);
  const [agent, setAgent] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  useEffect(() => {
    api("/requirements").then(setReq).catch(() => null);
    api("/incidents").then(setInc).catch(() => null);
    api("/agent").then(setAgent).catch(() => null);
    api("/platform/health").then(setHealth).catch(() => null);
  }, []);
  const open = inc.filter((i) => !["RESOLVED", "CLOSED"].includes(i.status)).length;
  const firing = (health?.alerts || []).filter((a: any) => a.firing).length;
  const r = agent?.reasoning || {};
  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Hero */}
      <section className="relative overflow-hidden rounded-3xl border border-line bg-gradient-to-br from-[#0E4028] via-[#167A46] to-[#5C961C] p-8 text-white card-shadow rise">
        <div className="absolute -right-10 -top-10 h-72 w-72 rounded-full bg-white/10 blur-2xl" />
        <div className="relative grid items-center gap-6 md:grid-cols-[minmax(0,1fr)_240px]">
          <div>
            <div className="flex flex-wrap gap-2">
              <span className="rounded-full bg-white/15 px-3 py-1 text-xs font-semibold">AI Builders Hackathon 2026</span>
              <span className="rounded-full bg-[#704CDC] px-3 py-1 text-xs font-semibold">Agentic AI & Autonomous Systems · FinTech</span>
            </div>
            <h1 className="mt-4 text-4xl font-bold leading-tight tracking-tight md:text-5xl">Cha-bagan Ops AI</h1>
            <p className="mt-3 max-w-2xl text-lg text-white/90">An agentic incident commander for Kolapata Pay's service mesh. It measures honestly, finds the exact change by mechanism, fixes it through Git with a human in the loop, and proves the fix.</p>
            <p className="mt-2 max-w-2xl text-sm text-white/75">The AI reads logs, judges intent and explains; the rules do the arithmetic and every safety guard; a human approves, edits, takes over or stops it.</p>
            <div className="mt-6 flex flex-wrap gap-3">
              <Link to="/judge"><button className="flex items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-sm font-semibold text-[#0E4028] shadow hover:bg-white/90"><Compass size={16} /> Start the judge tour</button></Link>
              <Link to="/agent"><button className="flex items-center gap-2 rounded-xl bg-[#704CDC] px-4 py-2.5 text-sm font-semibold text-white shadow hover:bg-[#5f3fc4]"><Bot size={16} /> Watch the AI agent</button></Link>
              <Link to="/lab"><button className="flex items-center gap-2 rounded-xl border border-white/40 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/10"><FlaskConical size={16} /> Run all 18 scenarios</button></Link>
              <Link to="/playground"><button className="flex items-center gap-2 rounded-xl border border-white/40 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/10"><Wrench size={16} /> Try your own values</button></Link>
            </div>
          </div>
          <div className="hidden justify-center md:flex"><TeaLeaf size={230} /></div>
        </div>
      </section>

      {/* Live numbers */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "Requirements covered", value: `${req.length || 17} / 17`, sub: "R1-R17, each with a place to see it", icon: ShieldCheck, tone: "text-tea" },
          { label: "Scenarios", value: "18", sub: "A-H, I-R and 10 variants", icon: Layers, tone: "text-sky" },
          { label: "Open incidents", value: String(open), sub: `${inc.length} recorded in the event store`, icon: Siren, tone: "text-coral" },
          { label: "AI reasoning", value: r.adapter === "llm" ? (r.available ? r.provider : "LLM chain") : r.adapter || "rules", sub: `autonomy ${agent?.settings?.level || "L1"} · ${firing} alert(s) firing`, icon: Brain, tone: "text-violet" },
        ].map((s) => (
          <div key={s.label} className="rounded-2xl border border-line bg-surface p-4 card-shadow rise">
            <div className="flex items-center justify-between"><span className="text-xs text-muted">{s.label}</span><s.icon size={18} className={s.tone} /></div>
            <div className="mt-1 text-2xl font-bold capitalize">{s.value}</div>
            <div className="text-xs text-faint">{s.sub}</div>
          </div>
        ))}
      </div>

      <Card title="Eight stages, one bounded agent" subtitle="Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn">
        <StageFlow compact />
      </Card>

      {/* AI highlight */}
      <section className="grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <div className="rounded-2xl border border-violet/30 bg-gradient-to-br from-violet/10 to-surface p-5 card-shadow rise">
          <div className="flex items-center gap-2"><Sparkles className="text-violet" /><h2 className="text-lg font-semibold">Where the AI works</h2><Badge tone="violet">agentic</Badge></div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {[
              { i: Brain, t: "Reads unstructured logs", d: "Names the failure mode (UO, UH, genuine 503) from proxy text, citing log IDs that must exist." },
              { i: Hand, t: "Judges intent", d: "Emergency, mistake, automated rollout or unclear, from the diff, the message and ownership." },
              { i: Wrench, t: "Investigates with typed tools", d: "list_changes, query_metrics, query_logs, get_trace, propose_attribution, propose_plan, ask_operator." },
              { i: GitPullRequest, t: "Proposes the fix", d: "Opens a field-level revert PR; the safety chain and a human decide. A critic agent checks the work." },
            ].map((x) => (
              <div key={x.t} className="rounded-xl border border-line bg-surface p-3">
                <x.i size={18} className="text-violet" /><div className="mt-1 text-sm font-semibold">{x.t}</div><div className="text-xs text-muted">{x.d}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-2xl border border-line bg-surface p-5 card-shadow rise">
          <div className="flex items-center gap-2"><ShieldCheck className="text-tea" /><h2 className="text-lg font-semibold">Where code and humans decide</h2></div>
          <ul className="mt-3 space-y-2 text-sm">
            {["SLI, burn and budget arithmetic: rules only", "Attribution scoring by mechanism: rules verify every AI claim",
              "Eight safety guards and five guardrail layers: code outside the model", "Autonomy L0-L3 and the kill switch: enforced in code",
              "Approvals, edits, take over and closure: named humans, all recorded"].map((t) => (
              <li key={t} className="flex gap-2"><span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-tea" />{t}</li>))}
          </ul>
          <div className="mt-3 text-xs text-faint">Free model chain: Groq → Gemini → local Ollama → rules. Without a key the platform still works and says so.</div>
        </div>
      </section>

      {/* Requirements */}
      <Card title="Every requirement, and where to see it" subtitle="Labels follow statement Section 14D: implemented, simulated, measured or proposed.">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {req.map((x) => (
            <Link key={x.id} to={x.route} className="group rounded-xl border border-line bg-surface p-3 transition hover:-translate-y-0.5 hover:border-tea hover:shadow-md">
              <div className="flex items-center gap-2">
                <span className="rounded-lg px-2 py-0.5 text-xs font-bold text-white" style={{ background: STAGE_COLOR[x.stage] || "#167A46" }}>{x.id}</span>
                <span className="text-xs font-semibold text-muted">{x.stage}</span>
                <ArrowRight size={14} className="ml-auto text-faint transition group-hover:translate-x-0.5 group-hover:text-tea" />
              </div>
              <div className="mt-1.5 text-sm">{x.what}</div>
              <div className={cx("mt-1 text-[11px]", x.label.startsWith("implemented") ? "text-tea" : "text-amber")}>{x.label}</div>
            </Link>
          ))}
        </div>
      </Card>

      <Card title="Scenarios" subtitle="Part I (A-H) and Part II (I-R). Replays are generic: regenerate the fixtures with another seed and the answers still follow the data.">
        <div className="flex flex-wrap gap-2">
          {SCEN.map(([id, t]) => {
            const to = "ABCDEFGH".includes(id) ? `/scenarios/${id}` : id === "R" ? "/guardrails" : `/part2/${id}`;
            return (
              <Link key={id} to={to} className="flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1.5 text-sm hover:border-tea hover:bg-tea/5">
                <b className={cx("grid h-6 w-6 place-items-center rounded-full text-xs text-white", "ABCDEFGH".includes(id) ? "bg-tea" : "bg-[#704CDC]")}>{id}</b>{t}
              </Link>);
          })}
        </div>
      </Card>
    </div>
  );
}
