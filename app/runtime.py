"""Wiring: pick adapters from config/adapters.yaml and the environment.

This is the only place that knows which adapter plugs into which port, so a
port can be swapped by configuration alone (statement Section 19).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from adapters.clock import SystemClock
from adapters.store_sqlite import SqliteEventStore
from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, ROOT, load_yaml
from core.incidents import IncidentService


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Tiny .env reader (no extra dependency). Existing variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


@dataclass
class Runtime:
    store: SqliteEventStore
    incidents: IncidentService
    adapters: dict
    database_url: str

    def telemetry(self, reading: str) -> FixtureTelemetry:
        root = Path(self.adapters.get("fixtures_dir", "fixtures"))
        if not root.is_absolute():
            root = ROOT / root
        return FixtureTelemetry(root if root.exists() else FIXTURES_DIR, reading)


def _store_from_url(url: str) -> SqliteEventStore:
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///"):]
        p = Path(path)
        if not p.is_absolute():
            p = ROOT / p
        return SqliteEventStore(p)
    if url.startswith("postgres"):
        raise RuntimeError("the PostgreSQL audit adapter arrives in S8; for now set "
                           "DATABASE_URL=sqlite:///data/platform.db (or leave it empty)")
    raise RuntimeError(f"unsupported DATABASE_URL {url!r}")


@lru_cache(maxsize=1)
def get_runtime() -> Runtime:
    load_dotenv()
    url = os.environ.get("DATABASE_URL", "").strip() or "sqlite:///data/platform.db"
    if url.startswith("postgres"):
        # Keep working: fall back to SQLite and say so in /ready.
        url = "sqlite:///data/platform.db"
    store = _store_from_url(url)
    adapters = load_yaml("adapters.yaml")
    return Runtime(store, IncidentService(store, SystemClock()), adapters, url)
