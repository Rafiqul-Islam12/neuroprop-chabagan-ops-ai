import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiErr, bst } from "../api";
import { ActorBadge, Badge, Card, Empty, ErrorBox, Loading } from "../components/ui";
import { useApp } from "../App";

export default function AuditLog() {
  const { refreshKey } = useApp();
  const [events, setEvents] = useState<any[] | null>(null);
  const [err, setErr] = useState<ApiErr | null>(null);

  useEffect(() => { api("/events?limit=200").then(setEvents).catch(setErr); }, [refreshKey]);

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Audit log</h1>
        <p className="text-sm text-muted">Every decision, by the platform or a person, in order. This is the event stream the incident views are projected from.</p>
      </div>
      <ErrorBox err={err} />
      {!events && !err && <Loading />}
      {events && events.length === 0 && <Empty title="Nothing recorded yet" body="Replay a scenario or change the configuration and it will appear here." />}
      {events && events.length > 0 && (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead><tr className="text-left text-xs text-faint"><th className="py-2">#</th><th>When</th><th>Entity</th><th>Event</th><th>Who</th><th>Note</th></tr></thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id} className="border-t border-line align-top">
                    <td className="py-2 font-mono text-faint">{e.seq}</td>
                    <td className="whitespace-nowrap text-muted">{bst(e.timestamp)}</td>
                    <td>{e.entity_id.startsWith("INC-") ? <Link className="font-mono text-leaf hover:underline" to={`/incidents/${e.entity_id}`}>{e.entity_id}</Link> : <span className="font-mono">{e.entity_id}</span>}</td>
                    <td><Badge tone={e.event_type.endsWith("refused") ? "coral" : "gray"}>{e.event_type}</Badge></td>
                    <td><ActorBadge actor={e.actor} role={e.role} /></td>
                    <td className="max-w-md text-muted">{e.note}</td>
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
