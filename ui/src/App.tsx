import React, { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { FlaskConical, Hand, LayoutDashboard, Leaf, Moon, ScrollText, Siren, SlidersHorizontal, Sun } from "lucide-react";
import { api } from "./api";
import { cx } from "./components/ui";
import CommandCenter from "./pages/CommandCenter";
import ScenarioView from "./pages/ScenarioView";
import Incidents from "./pages/Incidents";
import IncidentDetail from "./pages/IncidentDetail";
import ControlPanel from "./pages/ControlPanel";
import AuditLog from "./pages/AuditLog";
import Approvals from "./pages/Approvals";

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

const NAV = [
  { to: "/", label: "Command center", icon: LayoutDashboard, end: true },
  { to: "/scenarios/A", label: "Observe lab", icon: FlaskConical },
  { to: "/incidents", label: "Incidents", icon: Siren },
  { to: "/approvals", label: "Approvals", icon: Hand },
  { to: "/control", label: "Control panel", icon: SlidersHorizontal },
  { to: "/audit", label: "Audit log", icon: ScrollText },
];

export default function App() {
  const [roleId, setRoleId] = useState(store("role", "sre"));
  const [theme, setTheme] = useState(store("theme", "dark"));
  const [ready, setReady] = useState<boolean | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const role = ROLES.find((r) => r.id === roleId) || ROLES[0];

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    save("theme", theme);
  }, [theme]);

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
        <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-surface md:flex">
          <div className="flex items-center gap-2.5 px-4 py-5">
            <div className="grid h-9 w-9 place-items-center rounded-lg bg-tea/20">
              <Leaf size={20} className="text-leaf" />
            </div>
            <div>
              <div className="text-[15px] font-semibold leading-tight">Cha-bagan ops AI</div>
              <div className="text-xs text-faint">Kolapata Pay · incident commander</div>
            </div>
          </div>
          <nav className="flex flex-col gap-0.5 px-2">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end as any}
                className={({ isActive }) => cx("flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition",
                  isActive ? "bg-tea/15 font-medium text-bud" : "text-muted hover:bg-surface2 hover:text-ink")}>
                <Icon size={16} /> {label}
              </NavLink>
            ))}
          </nav>
          <div className="mt-auto space-y-1 px-4 py-4 text-xs text-faint">
            <div>Observe → Attribute → Decide → Remediate → Verify</div>
            <div>Team NeuroProp · Comilla University</div>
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
              <button aria-label="Toggle theme" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
                className="rounded-md border border-line bg-surface2 p-1.5 text-muted hover:text-ink">
                {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
              </button>
            </div>
          </header>

          <main className="min-w-0 flex-1 overflow-y-auto px-5 py-5">
            <Routes>
              <Route path="/" element={<CommandCenter />} />
              <Route path="/scenarios/:id" element={<ScenarioView />} />
              <Route path="/incidents" element={<Incidents />} />
              <Route path="/incidents/:id" element={<IncidentDetail />} />
              <Route path="/control" element={<ControlPanel />} />
              <Route path="/audit" element={<AuditLog />} />
              <Route path="/approvals" element={<Approvals />} />
              <Route path="*" element={<CommandCenter />} />
            </Routes>
          </main>
        </div>
      </div>
    </AppCtx.Provider>
  );
}
