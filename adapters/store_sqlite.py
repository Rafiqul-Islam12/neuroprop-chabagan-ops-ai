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
