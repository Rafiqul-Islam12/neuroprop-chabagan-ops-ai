import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Hand } from "lucide-react";
import { api, ApiErr, bst } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, SeverityBadge } from "../components/ui";
import { useApp } from "../App";

export default function Approvals() {
  const { refreshKey } = useApp();
  const [items, setItems] = useState<any[] | null>(null);
  const [err, setErr] = useState<ApiErr | null>(null);
  useEffect(() => { api("/approvals").then(setItems).catch(setErr); }, [refreshKey]);

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Approvals</h1>
        <p className="text-sm text-muted">Actions the safety chain will not take alone. Approve exactly the action and arguments shown; a timeout escalates and never auto-approves.</p>
      </div>
      <ErrorBox err={err} />
      {!items && !err && <Loading />}
      {items && items.length === 0 && <Empty title="Nothing waiting" body="When a plan needs a human (a recent human change, an emergency, a wide blast radius), it appears here." />}
      {items && items.map((a) => (
        <Card key={a.incident}>
          <div className="flex flex-wrap items-center gap-2">
            <Hand size={16} className="text-amber" />
            <Link to={`/incidents/${a.incident}`} className="font-mono text-leaf hover:underline">{a.incident}</Link>
            <SeverityBadge sev={a.severity} />
            {a.approved ? <Badge tone="green">approved, ready to execute</Badge> : <Badge tone="amber">waiting</Badge>}
            <span className="text-xs text-faint">requested {bst(a.request.at)} · guard {a.request.guard}</span>
          </div>
          <div className="mt-2 text-sm">{a.step?.title} <span className="font-mono text-xs text-faint">{a.step?.target}</span></div>
          <div className="mt-1 text-sm text-muted">{a.request.reason}</div>
          <div className="mt-1 text-xs text-faint">{a.summary}</div>
        </Card>
      ))}
    </div>
  );
}
