"""SQLite adapter for the AuditStore port (append-only event store).

Uses only the standard library. WAL mode lets two API instances on one machine
share the file safely (R17 demo). A PostgreSQL adapter can implement the same
port later without touching the core.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from core.events import DomainEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    id          TEXT NOT NULL UNIQUE,
    entity_id   TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    actor       TEXT NOT NULL,
    role        TEXT NOT NULL,
    ts          TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    data        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_events_entity ON events(entity_id, seq);
CREATE INDEX IF NOT EXISTS ix_events_type ON events(event_type, seq);
CREATE TABLE IF NOT EXISTS counters (
    prefix TEXT PRIMARY KEY,
    value  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency (
    key        TEXT PRIMARY KEY,
    entity_id  TEXT NOT NULL,
    status     TEXT NOT NULL,          -- pending | done
    outcome    TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',   -- pending | processing | done | failed
    attempts   INTEGER NOT NULL DEFAULT 0,
    result     TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    claimed_by TEXT
);
"""


class SqliteEventStore:
    name = "sqlite"

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10,
                                     isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=10000")
        self._conn.executescript(SCHEMA)

    def append(self, event: DomainEvent) -> DomainEvent:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO events(id, entity_id, event_type, actor, role, ts, note, data) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (event.id, event.entity_id, event.event_type, event.actor, event.role,
                 event.timestamp.isoformat(), event.note, json.dumps(event.data, default=str)))
            seq = cur.lastrowid
        return DomainEvent(event.entity_id, event.event_type, event.actor, event.role,
                           event.timestamp, event.note, event.data, event.id, seq)

    def events(self, entity_id: str | None = None, event_type: str | None = None,
               limit: int | None = None) -> list[DomainEvent]:
        sql, args = "SELECT * FROM events WHERE 1=1", []
        if entity_id:
            sql += " AND entity_id = ?"
            args.append(entity_id)
        if event_type:
            sql += " AND event_type = ?"
            args.append(event_type)
        sql += " ORDER BY seq"
        if limit:
            sql = f"SELECT * FROM ({sql.replace('ORDER BY seq', 'ORDER BY seq DESC')} LIMIT ?) ORDER BY seq"
            args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [DomainEvent(r["entity_id"], r["event_type"], r["actor"], r["role"],
                            datetime.fromisoformat(r["ts"]), r["note"], json.loads(r["data"]),
                            r["id"], r["seq"]) for r in rows]

    def next_id(self, prefix: str) -> str:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute("SELECT value FROM counters WHERE prefix=?", (prefix,)).fetchone()
                value = (row["value"] if row else 0) + 1
                self._conn.execute("INSERT INTO counters(prefix, value) VALUES(?, ?) "
                                   "ON CONFLICT(prefix) DO UPDATE SET value=excluded.value", (prefix, value))
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return f"{prefix}-{value:03d}"

    # ---- idempotency registry (shared by every API instance) -------------
    def idem_claim(self, key: str, entity_id: str) -> tuple[bool, dict | None]:
        """Atomically claim a key. Returns (claimed, existing_record)."""
        from datetime import datetime, timezone
        with self._lock:
            try:
                self._conn.execute("INSERT INTO idempotency(key, entity_id, status, created_at) VALUES (?,?,?,?)",
                                   (key, entity_id, "pending", datetime.now(timezone.utc).isoformat()))
                return True, None
            except sqlite3.IntegrityError:
                row = self._conn.execute("SELECT * FROM idempotency WHERE key=?", (key,)).fetchone()
                return False, {**dict(row), "outcome": json.loads(row["outcome"])}

    def idem_get(self, key: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM idempotency WHERE key=?", (key,)).fetchone()
        return {**dict(row), "outcome": json.loads(row["outcome"])} if row else None

    def idem_finish(self, key: str, outcome: dict) -> None:
        with self._lock:
            self._conn.execute("UPDATE idempotency SET status='done', outcome=? WHERE key=?",
                               (json.dumps(outcome, default=str), key))

    def idem_release(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM idempotency WHERE key=? AND status='pending'", (key,))

    # ---- transactional outbox (a worker drains it) ------------------------
    def outbox_put(self, kind: str, payload: dict) -> int:
        from datetime import datetime, timezone
        with self._lock:
            cur = self._conn.execute("INSERT INTO outbox(kind, payload, created_at) VALUES (?,?,?)",
                                     (kind, json.dumps(payload, default=str), datetime.now(timezone.utc).isoformat()))
            return cur.lastrowid

    def outbox_claim(self, worker: str) -> dict | None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute("SELECT * FROM outbox WHERE status='pending' ORDER BY id LIMIT 1").fetchone()
                if row is None:
                    self._conn.execute("COMMIT")
                    return None
                cur = self._conn.execute("UPDATE outbox SET status='processing', attempts=attempts+1, claimed_by=? "
                                         "WHERE id=? AND status='pending'", (worker, row["id"]))
                self._conn.execute("COMMIT")
                if cur.rowcount != 1:          # another worker won the race: nothing claimed
                    return None
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return {**dict(row), "payload": json.loads(row["payload"])}

    def outbox_finish(self, item_id: int, status: str, result: dict) -> None:
        with self._lock:
            self._conn.execute("UPDATE outbox SET status=?, result=? WHERE id=?",
                               (status, json.dumps(result, default=str), item_id))

    def outbox_stats(self) -> dict:
        with self._lock:
            rows = self._conn.execute("SELECT status, COUNT(*) n FROM outbox GROUP BY status").fetchall()
            cols = [c[1] for c in self._conn.execute("PRAGMA table_info(outbox)").fetchall()]
            oldest = None
            tcol = next((c for c in ("created_at", "created", "ts") if c in cols), None)
            if tcol:
                r = self._conn.execute(f"SELECT MIN({tcol}) t FROM outbox WHERE status='pending'").fetchone()
                oldest = r["t"] if r else None
        out = {r["status"]: r["n"] for r in rows}
        with self._lock:
            by = self._conn.execute("SELECT claimed_by, COUNT(*) n FROM outbox WHERE claimed_by IS NOT NULL "
                                    "GROUP BY claimed_by").fetchall() if "claimed_by" in cols else []
        if by:
            out["by_worker"] = {r["claimed_by"]: r["n"] for r in by}
        if oldest:
            try:
                from datetime import datetime, timezone
                t = datetime.fromisoformat(str(oldest))
                t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
                out["oldest_age_s"] = round((datetime.now(timezone.utc) - t).total_seconds(), 1)
            except ValueError:
                pass
        return out

    def events_for(self, entity_id: str) -> list:
        return self.events(entity_id)

    def ping(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def reset(self) -> None:
        """Demo reset (README: data reset/seed). Wipes history on purpose."""
        with self._lock:
            self._conn.execute("DELETE FROM events")
            self._conn.execute("DELETE FROM counters")
            self._conn.execute("DELETE FROM idempotency")
            self._conn.execute("DELETE FROM outbox")
