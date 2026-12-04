"""Simulated cluster: the Remediation port's local stand-in (statement Section 1:
"configuration changes are simulated in the application").

Holds the live value of each mesh object per incident, seeded from the
scenario's configuration history. Applying a change is idempotent (same key,
same effect once) and reversible (the old value is kept for undo). A
GitOps controller with self-heal is modelled from the scenario context.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS cluster_objects (
    space TEXT NOT NULL, object_ref TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '', updated_by TEXT NOT NULL DEFAULT 'seed', updated_at TEXT NOT NULL,
    PRIMARY KEY (space, object_ref, field)
);
CREATE TABLE IF NOT EXISTS cluster_history (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, space TEXT NOT NULL, object_ref TEXT NOT NULL,
    field TEXT NOT NULL, before TEXT, after TEXT, actor TEXT, action_id TEXT, at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SimulatedCluster:
    name = "simulated"

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._c = sqlite3.connect(self.path, check_same_thread=False, timeout=10, isolation_level=None)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA busy_timeout=10000")
        self._c.executescript(SCHEMA)

    # ---- seeding -------------------------------------------------------
    def seed(self, space: str, bundle, controllers: list[dict[str, Any]] | None = None) -> None:
        """Load live values from the scenario once per space (incident)."""
        with self._lock:
            if self._c.execute("SELECT 1 FROM cluster_objects WHERE space=? LIMIT 1", (space,)).fetchone():
                return
            owner = next((f"{c['name']} (self-heal)" if c.get("self_heal") else c["name"]
                          for c in (controllers or []) if c.get("path")), "")
            live: dict[tuple[str, str], str] = {}
            for r in sorted(bundle.revisions, key=lambda r: r.committed_at):
                live[(r.object_ref, r.field)] = r.current_value
            ra = bundle.context.get("remediation_attempt")
            if ra and ra.get("target"):
                fld = next((f for (o, f) in live if o == ra["target"]), "value")
                live[(ra["target"], fld)] = str(ra.get("applied_value"))
            for cr in bundle.context.get("active_canary_routes", []):
                live[(f"VirtualService/{cr.get('route', 'canary')}", "weight")] = str(cr.get("traffic_share", ""))
            for m in bundle.metrics:
                if m.name == "kube_pod_status_ready" and m.value == 0:
                    live[(f"Pod/{m.labels.get('pod')}", "endpoints")] = "serving"
            for (obj, fld), val in live.items():
                self._c.execute("INSERT INTO cluster_objects VALUES (?,?,?,?,?,?,?)",
                                (space, obj, fld, val, owner, "seed", _now()))

    # ---- reads ---------------------------------------------------------
    def state(self, space: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT * FROM cluster_objects WHERE space=? ORDER BY object_ref, field",
                                   (space,)).fetchall()
        return [dict(r) for r in rows]

    def live(self, space: str, object_ref: str) -> dict[str, str]:
        return {r["field"]: r["value"] for r in self.state(space) if r["object_ref"] == object_ref}

    def history(self, space: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT * FROM cluster_history WHERE space=? ORDER BY seq", (space,)).fetchall()
        return [dict(r) for r in rows]

    # ---- writes --------------------------------------------------------
    def dry_run(self, space: str, object_ref: str, field: str, value: str) -> dict[str, Any]:
        before = self.live(space, object_ref).get(field)
        return {"object": object_ref, "field": field, "before": before, "after": value,
                "changes": before != value, "dry_run": True}

    def apply(self, space: str, object_ref: str, field: str, value: str, actor: str,
              action_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._c.execute("SELECT value FROM cluster_objects WHERE space=? AND object_ref=? AND field=?",
                                  (space, object_ref, field)).fetchone()
            before = row["value"] if row else None
            if row:
                self._c.execute("UPDATE cluster_objects SET value=?, updated_by=?, updated_at=? "
                                "WHERE space=? AND object_ref=? AND field=?",
                                (value, actor, _now(), space, object_ref, field))
            else:
                self._c.execute("INSERT INTO cluster_objects VALUES (?,?,?,?,?,?,?)",
                                (space, object_ref, field, value, "", actor, _now()))
            self._c.execute("INSERT INTO cluster_history(space, object_ref, field, before, after, actor, "
                            "action_id, at) VALUES (?,?,?,?,?,?,?,?)",
                            (space, object_ref, field, before, value, actor, action_id, _now()))
        return {"object": object_ref, "field": field, "before": before, "after": value, "label": "simulated"}

    def undo(self, space: str, action_id: str, actor: str) -> dict[str, Any] | None:
        h = [x for x in self.history(space) if x["action_id"] == action_id]
        if not h:
            return None
        last = h[-1]
        return self.apply(space, last["object_ref"], last["field"], last["before"], actor, f"undo:{action_id}")

    def ping(self) -> bool:
        try:
            with self._lock:
                self._c.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def reset(self) -> None:
        with self._lock:
            self._c.execute("DELETE FROM cluster_objects")
            self._c.execute("DELETE FROM cluster_history")


def predict_flap(controller: dict[str, Any], bad_rate: float, good_rate: float, minutes: int = 5) -> list[dict]:
    """What an out-of-band fix would do under self-heal: alternate good and bad."""
    secs = controller.get("revert_within_seconds", 30)
    out, t = [], 0
    while t < minutes * 60:
        out.append({"t": t, "error_rate": good_rate, "state": "fix applied out of band"})
        out.append({"t": t + secs, "error_rate": bad_rate, "state": f"{controller.get('name')} reverts to Git"})
        t += secs + 60
    return out[: 2 * minutes]


def json_dumps(x) -> str:
    return json.dumps(x, default=str)
