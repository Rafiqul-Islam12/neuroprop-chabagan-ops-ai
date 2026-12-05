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
from adapters.cluster_sim import SimulatedCluster
from adapters.store_sqlite import SqliteEventStore
from adapters.telemetry_fixture import FixtureTelemetry
from app.config import FIXTURES_DIR, ROOT, load_settings, load_yaml
from adapters.reasoning_llm import LLMReasoning
from adapters.reasoning_rules import RulesReasoning
from adapters.remediation_git import GitPRAdapter
from adapters.telemetry_advanced import AdvancedFixtures, agent_bundle
from adapters.telemetry_synthetic import PlaygroundStore
from adapters.notify import FileWebhookNotifier
from core.agent.hooks import default_bus
from core.agent.service import AgentService
from core.saga import SagaService
from core.incidents import IncidentService
from core.remediation import RemediationConfig, RemediationService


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
    cluster: SimulatedCluster = None
    remediation: RemediationService = None
    agent: AgentService = None
    _reasoners: dict = None
    advanced: AdvancedFixtures = None
    git: GitPRAdapter = None
    saga: SagaService = None
    notifier: FileWebhookNotifier = None
    playground: PlaygroundStore = None

    def reasoning(self, adapter: str | None = None):
        adapter = adapter or agent_settings()["adapter"]
        self._reasoners = self._reasoners or {}
        if adapter not in self._reasoners:
            if adapter == "llm":
                self._reasoners[adapter] = LLMReasoning()
                self._reasoners[adapter].down_fn = lambda: bool(load_settings().get("chaos", {}).get("llm_down"))
            elif adapter == "fault":
                from adapters.reasoning_fault import FaultReasoning
                self._reasoners[adapter] = FaultReasoning(FIXTURES_DIR / "agentic" / "llm-faults.json")
            else:
                self._reasoners[adapter] = RulesReasoning()
        return self._reasoners[adapter]

    def telemetry(self, reading: str) -> FixtureTelemetry:
        root = Path(self.adapters.get("fixtures_dir", "fixtures"))
        if not root.is_absolute():
            root = ROOT / root
        return FixtureTelemetry(root if root.exists() else FIXTURES_DIR, reading)


def agent_settings() -> dict:
    """agent.yaml merged with Control Panel overrides (data/settings.json -> "agent")."""
    y = load_yaml("agent.yaml")
    st = load_settings().get("agent", {})
    auto = y.get("autonomy", {})
    return {
        "adapter": st.get("adapter", y.get("reasoning", {}).get("adapter", "rules")),
        "auto_investigate": st.get("auto_investigate", y.get("reasoning", {}).get("auto_investigate", True)),
        "level": st.get("level", auto.get("default", "L1")),
        "kill_switch": bool(st.get("kill_switch", auto.get("kill_switch", False))),
        "per_action": auto.get("per_action", {}),
        "tools": y.get("tools", {}),
        "budgets": y.get("budgets", {}),
        "approvals": y.get("approvals", {}),
    }


def autonomy_now() -> dict:
    s = agent_settings()
    return {"default": s["level"], "per_action": s["per_action"], "kill_switch": s["kill_switch"],
            "max_actions_per_hour": s["budgets"].get("max_actions_per_hour", 3)}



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
    incidents = IncidentService(store, SystemClock())
    rt = Runtime(store, incidents, adapters, url)
    rt.cluster = SimulatedCluster(store.path)
    agent = load_yaml("agent.yaml")
    safety = load_yaml("slo.yaml").get("safety", {})
    cfg = RemediationConfig(
        autonomy={**agent.get("autonomy", {}),
                  "max_actions_per_hour": agent.get("budgets", {}).get("max_actions_per_hour", 3)},
        hold_minutes=float(safety.get("human_change_hold_minutes", 30)),
        verify_windows=int(safety.get("verify_hold_windows", 2)),
        approval_timeout_minutes=float(agent.get("approvals", {}).get("timeout_minutes", 10)),
        max_identical_plans=int(agent.get("budgets", {}).get("max_identical_plans", 2)),
        inline_worker=os.environ.get("WORKER_MODE", "inline").strip().lower() != "external",
        autonomy_fn=autonomy_now)
    rt.remediation = RemediationService(incidents, rt.cluster, cfg, lambda s, r: rt.telemetry(r).load(s))
    data_dir = Path(store.path).parent if store.path not in (":memory:", "") else ROOT / "data"
    rt.playground = PlaygroundStore(data_dir / "playground")
    rt.advanced = AdvancedFixtures(FIXTURES_DIR, rt.playground)
    rt.git = GitPRAdapter(data_dir / "gitops")
    rt.saga = SagaService(incidents, rt.git)

    def load_any(s, r):
        return agent_bundle(rt.advanced.load(s), {}) if r == "part2" else rt.telemetry(r).load(s)

    rt.agent = AgentService(incidents, rt.remediation, lambda: rt.reasoning(), load_any, agent_settings)
    rt.agent.saga = rt.saga
    rt.notifier = FileWebhookNotifier(data_dir)
    rt.agent.hooks = build_hooks(rt.notifier)
    return rt


def build_hooks(notifier):
    """Built-in hooks from config/hooks.yaml plus custom hooks from the hooks/ folder."""
    import importlib.util
    cfg = load_yaml("hooks.yaml") if (ROOT / "config" / "hooks.yaml").exists() else {}
    bus = default_bus(cfg.get("enabled"), notifier)
    folder = ROOT / cfg.get("custom_dir", "hooks")
    for f in sorted(folder.glob("*.py")) if folder.exists() else []:
        try:
            spec = importlib.util.spec_from_file_location(f"custom_hooks.{f.stem}", f)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if hasattr(mod, "register"):
                mod.register(bus)
        except Exception as exc:  # noqa: BLE001 - a broken custom hook is reported, not fatal
            print(f"[hooks] could not load {f.name}: {exc}", flush=True)
    return bus
