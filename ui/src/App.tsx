import React, { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { Activity, Bot, Compass, FlaskConical, Gauge, GraduationCap, Hand, Home, Layers, LayoutDashboard, Leaf, ScrollText, ShieldCheck, Siren, SlidersHorizontal } from "lucide-react";
import { api } from "./api";
import { cx } from "./components/ui";
import CommandCenter from "./pages/CommandCenter";
import ScenarioView from "./pages/ScenarioView";
import Incidents from "./pages/Incidents";
import IncidentDetail from "./pages/IncidentDetail";
import ControlPanel from "./pages/ControlPanel";
import AuditLog from "./pages/AuditLog";
import Approvals from "./pages/Approvals";
import AgentConsole from "./pages/AgentConsole";
import HomePage from "./pages/Home";
import Part2 from "./pages/Part2";
import ScenarioLab from "./pages/ScenarioLab";
import Platform from "./pages/Platform";
import Learn from "./pages/Learn";
import Guardrails from "./pages/Guardrails";
import JudgeTour from "./pages/JudgeTour";
import Playground from "./pages/Playground";

export const ROLES = [
  { id: "sre", label: "SRE on call", actor: "sre-demo" },
  { id: "platform", label: "Platform engineer", actor: "platform-demo" },
  { id: "service-owner", label: "Service owner", actor: "ledger-owner-demo" },
  { id: "manager", label: "Engineering manager", actor: "manager-demo" },
];

type Ctx = { role: (typeof ROLES)[number]; setRole: (id: string) => void; refreshKey: number; bump: () => void };
const AppCtx = createContext<Ctx>(null as any);
export const useApp = () => useContext(AppCtx);

function store(key: string, fallback: string) {
  try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
}
function save(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* storage unavailable: keep in memory */ }
}

const NAV: { group: string; items: { to: string; label: string; icon: any; end?: boolean; ai?: boolean }[] }[] = [
  { group: "Overview", items: [
    { to: "/", label: "Home", icon: Home, end: true },
    { to: "/judge", label: "Judge tour", icon: Compass },
  ] },
  { group: "Incidents", items: [
    { to: "/command", label: "Command center (A-H)", icon: LayoutDashboard },
    { to: "/part2", label: "Forensics lab (I-Q)", icon: Layers },
    { to: "/incidents", label: "Incidents", icon: Siren },
    { to: "/approvals", label: "Approvals", icon: Hand },
  ] },
  { group: "Agentic AI", items: [
    { to: "/agent", label: "AI agent", icon: Bot, ai: true },
    { to: "/guardrails", label: "Guardrails", icon: ShieldCheck, ai: true },
  ] },
  { group: "Prove it", items: [
    { to: "/playground", label: "What-if playground", icon: SlidersHorizontal },
    { to: "/lab", label: "Scenario lab (A-R)", icon: FlaskConical },
    { to: "/scenarios/A", label: "SLI lab", icon: Gauge },
    { to: "/learn", label: "Learn", icon: GraduationCap },
  ] },
  { group: "Platform", items: [
    { to: "/platform", label: "Platform health", icon: Activity },
    { to: "/control", label: "Control panel", icon: SlidersHorizontal },
    { to: "/audit", label: "Audit log", icon: ScrollText },
  ] },
];

export default function App() {
  const [roleId, setRoleId] = useState(store("role", "sre"));
  const [ready, setReady] = useState<boolean | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const role = ROLES.find((r) => r.id === roleId) || ROLES[0];


  useEffect(() => {
    let alive = true;
    const check = () => api("/ready").then((r) => alive && setReady(!!r.ready)).catch(() => alive && setReady(false));
    check();
    const t = setInterval(check, 10000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  const ctx: Ctx = { role, setRole: (id) => { setRoleId(id); save("role", id); }, refreshKey, bump: () => setRefreshKey((k) => k + 1) };

  return (
    <AppCtx.Provider value={ctx}>
      <div className="flex h-full bg-canvas text-ink">
        <aside className="bg-deep hidden w-64 shrink-0 flex-col overflow-y-auto text-white md:flex">
          <div className="flex items-center gap-2.5 px-5 py-5">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-white/10">
              <Leaf size={22} className="sway text-[#B6E07A]" />
            </div>
            <div>
              <div className="text-[15px] font-semibold leading-tight">Cha-bagan Ops AI</div>
              <div className="text-xs text-white/60">Kolapata Pay · agentic incident commander</div>
            </div>
          </div>
          <nav className="flex flex-col gap-3 px-3 pb-4">
            {NAV.map((g) => (
              <div key={g.group}>
                <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-white/45">{g.group}</div>
                {g.items.map(({ to, label, icon: Icon, end, ai }) => (
                  <NavLink key={to} to={to} end={end as any}
                    className={({ isActive }) => cx("flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition",
                      isActive ? "bg-white text-[#0E4028] font-semibold shadow" : "text-white/80 hover:bg-white/10 hover:text-white")}>
                    <Icon size={16} className={ai ? "text-[#C9B8FF]" : ""} /> {label}
                    {ai && <span className="ml-auto rounded bg-[#704CDC] px-1.5 py-0.5 text-[9px] font-bold text-white">AI</span>}
                  </NavLink>
                ))}
              </div>
            ))}
          </nav>
          <div className="mt-auto space-y-1 border-t border-white/10 px-5 py-4 text-[11px] text-white/55">
            <div>Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn</div>
            <div className="text-white/75">Team NeuroProp · Comilla University</div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex items-center justify-between gap-3 border-b border-line bg-surface/80 px-5 py-3 backdrop-blur">
            <div className="flex items-center gap-2 text-sm">
              <span className={cx("h-2.5 w-2.5 rounded-full", ready === null ? "bg-faint" : ready ? "bg-leaf" : "bg-coral")} />
              <span className="text-muted">{ready === null ? "Checking platform" : ready ? "Platform ready" : "API not reachable"}</span>
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs text-faint">Acting as</label>
              <select value={role.id} onChange={(e) => ctx.setRole(e.target.value)}
                className="rounded-md border border-line bg-surface2 px-2 py-1 text-sm text-ink">
                {ROLES.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
              </select>
            </div>
          </header>

          <main className="min-w-0 flex-1 overflow-y-auto px-5 py-5">
            <Routes>
              <Route path="/" element={<HomePage />} />
              <Route path="/command" element={<CommandCenter />} />
              <Route path="/part2" element={<Part2 />} />
              <Route path="/part2/:sid" element={<Part2 />} />
              <Route path="/lab" element={<ScenarioLab />} />
              <Route path="/platform" element={<Platform />} />
              <Route path="/learn" element={<Learn />} />
              <Route path="/guardrails" element={<Guardrails />} />
              <Route path="/judge" element={<JudgeTour />} />
              <Route path="/playground" element={<Playground />} />
              <Route path="/scenarios/:id" element={<ScenarioView />} />
              <Route path="/incidents" element={<Incidents />} />
              <Route path="/incidents/:id" element={<IncidentDetail />} />
              <Route path="/control" element={<ControlPanel />} />
              <Route path="/audit" element={<AuditLog />} />
              <Route path="/approvals" element={<Approvals />} />
              <Route path="/agent" element={<AgentConsole />} />
              <Route path="/agent/:id" element={<AgentConsole />} />
              <Route path="*" element={<CommandCenter />} />
            </Routes>
          </main>
        </div>
      </div>
    </AppCtx.Provider>
  );
}
