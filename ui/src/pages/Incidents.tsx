import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiErr, bst, burnX, pct } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, Segmented, SeverityBadge, StatusBadge } from "../components/ui";
import { useApp } from "../App";

export default function Incidents() {
  const { refreshKey } = useApp();
  const [items, setItems] = useState<any[] | null>(null);
  const [err, setErr] = useState<ApiErr | null>(null);
  const [filter, setFilter] = useState("open");

  useEffect(() => {
    api("/incidents").then(setItems).catch(setErr);
  }, [refreshKey]);

  const shown = (items || []).filter((i) => filter === "all" || (filter === "open" ? i.status !== "RESOLVED" : i.status === "RESOLVED"));

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Incidents</h1>
          <p className="text-sm text-muted">Opened from measured burn, never from how loud a service is. Every row is rebuilt from its event history.</p>
        </div>
        <Segmented value={filter} onChange={setFilter} options={[{ value: "open", label: "Open" }, { value: "resolved", label: "Resolved" }, { value: "all", label: "All" }]} />
      </div>
      <ErrorBox err={err} />
      {!items && !err && <Loading />}
      {items && shown.length === 0 && (
        <Empty title="The garden is quiet" body="No incidents here. Replay a scenario from the command center to see the platform detect one."
          action={<Link to="/" className="text-sm text-leaf underline">Go to the command center</Link>} />
      )}
      {shown.length > 0 && (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="text-left text-xs text-faint">
                  <th className="py-2">Incident</th><th>Severity</th><th>Status</th><th>Scenario</th><th>User-visible</th><th>Burn</th><th>Opened</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.id} className="border-t border-line hover:bg-surface2/50">
                    <td className="py-2.5"><Link to={`/incidents/${i.id}`} className="font-mono text-leaf hover:underline">{i.id}</Link></td>
                    <td><SeverityBadge sev={i.severity} /></td>
                    <td><StatusBadge status={i.status} /></td>
                    <td><Badge tone="gray">{i.scenario} · {i.reading}</Badge></td>
                    <td className="font-mono">{pct(i.indicator?.error_rate)} <span className="text-faint line-through">{pct(i.indicator?.naive_error_rate)}</span></td>
                    <td className="font-mono">{burnX(i.indicator?.burn)}</td>
                    <td className="text-muted">{bst(i.opened_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
