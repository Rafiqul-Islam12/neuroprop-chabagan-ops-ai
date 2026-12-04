"""Configuration loading (app layer). The core never reads files itself.

Two layers: config/slo.yaml (the file a reviewer edits) and data/settings.json
(changes made from the Control Panel, kept across restarts). Both feed the same
SLOConfig, so the indicator recomputes from stored data with no re-ingest.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from core.sli.config import SLOConfig

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
FIXTURES_DIR = ROOT / "fixtures"
DATA_DIR = ROOT / "data"
SETTINGS_FILE = DATA_DIR / "settings.json"

FILL_FOR_READING = {"part1": "sustained", "corrected": "clean_prior"}


def load_yaml(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / name
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a mapping")
    return data


def load_settings() -> dict[str, Any]:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_settings(values: dict[str, Any]) -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    current = load_settings()
    current.update({k: v for k, v in values.items()})
    current = {k: v for k, v in current.items() if v is not None}
    SETTINGS_FILE.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def clear_settings() -> None:
    if SETTINGS_FILE.exists():
        SETTINGS_FILE.unlink()


def load_slo(reading: str | None = None, objective: float | None = None,
             fill: str | None = None, disabled: set[str] | None = None,
             use_settings: bool = False) -> tuple[SLOConfig, str]:
    """Return the SLO config and the effective reading.

    Precedence: explicit arguments > Control Panel settings (if use_settings) > slo.yaml.
    """
    raw = load_yaml("slo.yaml")
    st = load_settings() if use_settings else {}
    eff_reading = reading or st.get("reading") or raw.get("reading") or "part1"
    if eff_reading not in FILL_FOR_READING:
        raise ValueError(f"reading must be part1 or corrected, got {eff_reading!r}")
    raw["long_window_fill"] = (fill or st.get("long_window_fill") or raw.get("long_window_fill")
                               or FILL_FOR_READING[eff_reading])
    cfg = SLOConfig.from_dict(raw)
    obj = objective if objective is not None else st.get("objective")
    dis = set(disabled or set()) | set(st.get("disabled_exclusions", []) if disabled is None else [])
    cfg = cfg.with_overrides(objective=obj, disabled_exclusions=dis or None)
    return cfg, eff_reading
