import React, { useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, FlaskConical, MinusCircle, Play, SlidersHorizontal, XCircle } from "lucide-react";
import { ApiErr, post } from "../api";
import { Badge, Button, Card, cx, Empty, ErrorBox, Spinner } from "../components/ui";
import { Ring } from "../components/viz";
import { useApp } from "../App";

function save(v: any) { try { localStorage.setItem("lab", JSON.stringify(v)); } catch { /* memory only */ } }
function load() { try { return JSON.parse(localStorage.getItem("lab") || "null"); } catch { return null; } }

export default function ScenarioLab() {
  const { role, bump } = useApp();
  const [res, setRes] = useState<any>(load());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErr | null>(null);
  async function run() {
    setBusy(true); setErr(null);
    try { const r = await post("/lab/run-all", { actor: role.actor, role: role.id }); setRes(r); save(r); bump(); }
    catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const parts = res ? ["I", "II", "variant"].map((p) => res.rows.filter((r: any) => r.part === p)) : [];
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><FlaskConical className="text-tea" /> Scenario lab: A to R</h1>
          <p className="text-sm text-muted">Replays every fixture through the real pipeline and compares with the organisers' acceptance expectations. Nothing is hard-coded: regenerate the fixtures with another seed and run again.</p>
        </div>
        <Button variant="primary" onClick={run} disabled={busy}>{busy ? <Spinner /> : <Play size={14} />} Run all scenarios</Button>
      </div>
      <ErrorBox err={err} />
      {!res && !busy && <Empty title="Not run yet" body="Run all scenarios: A-H (Part I), I-Q (Part II), the ten variants, and R (faulty model outputs through the guardrails)." />}
      {busy && <Card><div className="flex items-center gap-2 text-sm text-muted"><Spinner /> Replaying 29 fixtures through the eight stages...</div></Card>}
      {res && (<>
        <div className="grid gap-4 md:grid-cols-4">
          <Card className="md:col-span-1"><div className="flex justify-center"><Ring value={res.passed / res.total} label={`${res.passed} of ${res.total} as expected`} size={120} /></div></Card>
          {[["Part I (A-H)", parts[0]], ["Part II (I-R)", parts[1]], ["Variants", parts[2]]].map(([t, rows]: any) => (
            <Card key={t} title={t}>
              <div className="text-3xl font-bold text-tea">{rows.filter((r: any) => r.ok).length}<span className="text-lg text-faint"> / {rows.length}</span></div>
              <div className="mt-2 flex flex-wrap gap-1">{rows.map((r: any) => <span key={r.id} className={cx("rounded px-1.5 py-0.5 text-[10px] font-semibold text-white", r.ok ? "bg-tea" : r.ok === null ? "bg-faint" : "bg-coral")}>{r.id.length > 2 ? r.id.split("-").map((w: string) => w[0]).join("").toUpperCase() : r.id}</span>)}</div>
            </Card>))}
        </div>
        <Card title="Acceptance matrix" subtitle="expected (organisers) vs observed (this platform)">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-faint"><tr><th></th><th>scenario</th><th>expected</th><th>observed</th><th>incident</th></tr></thead>
              <tbody>{res.rows.map((r: any) => (
                <tr key={r.id + r.part} className="border-t border-line align-top">
                  <td className="py-2 pr-2">{r.ok ? <CheckCircle2 size={18} className="text-tea" /> : r.ok === null ? <MinusCircle size={18} className="text-faint" /> : <XCircle size={18} className="text-coral" />}</td>
                  <td className="pr-3"><div className="flex items-center gap-1.5"><Badge tone={r.part === "I" ? "green" : r.part === "II" ? "violet" : "sky"}>{r.id}</Badge></div><div className="text-xs text-faint">{r.title}</div></td>
                  <td className="max-w-xs pr-3 text-xs text-muted">{r.expected}</td>
                  <td className="pr-3 text-xs">{r.observed}</td>
                  <td><div className="flex flex-col gap-1">{r.incident ? <Link className="font-mono text-xs text-tea hover:underline" to={`/incidents/${r.incident}`}>{r.incident}</Link> : <span className="text-xs text-faint">none</span>}
                    {r.id !== "R" && <Link className="flex items-center gap-1 text-xs text-violet hover:underline" to={`/playground?like=${r.id}`}><SlidersHorizontal size={11} /> my values</Link>}</div></td>
                </tr>))}</tbody>
            </table>
          </div>
        </Card>
      </>)}
    </div>
  );
}
