"""Configuration loading (app layer). The core never reads files itself."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from core.sli.config import SLOConfig

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
FIXTURES_DIR = ROOT / "fixtures"

FILL_FOR_READING = {"part1": "sustained", "corrected": "clean_prior"}


def load_yaml(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / name
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a mapping")
    return data


def load_slo(reading: str | None = None, objective: float | None = None,
             fill: str | None = None, disabled: set[str] | None = None) -> tuple[SLOConfig, str]:
    """Return the SLO config and the effective reading, with optional overrides."""
    raw = load_yaml("slo.yaml")
    eff_reading = reading or raw.get("reading") or "part1"
    if eff_reading not in FILL_FOR_READING:
        raise ValueError(f"reading must be part1 or corrected, got {eff_reading!r}")
    raw["long_window_fill"] = fill or raw.get("long_window_fill") or FILL_FOR_READING[eff_reading]
    cfg = SLOConfig.from_dict(raw)
    cfg = cfg.with_overrides(objective=objective, disabled_exclusions=disabled)
    return cfg, eff_reading
