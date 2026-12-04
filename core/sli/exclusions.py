"""Exclusion rules: Strategy + Specification (statement Section 19).

Each rule is built from configuration, decides whether a request observation
is excluded from the user-visible indicator, and explains itself, for example
"removed 4,242 requests: is_canary = true".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core.models import RequestObservation
from core.sli.config import ExclusionConfig

Predicate = Callable[[RequestObservation], bool]


def _field_equals(name: str, value: Any) -> Predicate:
    return lambda r: getattr(r, name) == value


def _field_gt(name: str, value: Any) -> Predicate:
    return lambda r: getattr(r, name) > value


def _field_lt(name: str, value: Any) -> Predicate:
    return lambda r: getattr(r, name) < value


_OPS = {"_gt": _field_gt, "_lt": _field_lt}
_REQUEST_FIELDS = set(RequestObservation.__dataclass_fields__)


def _compile(match: dict[str, Any]) -> tuple[Predicate, str]:
    """Compile a config match block into a predicate and readable text.

    Supported keys: any request field (equality), or field_gt / field_lt.
    Several keys combine with AND. Unknown fields are rejected, never guessed.
    """
    if not match:
        raise ValueError("an exclusion rule needs at least one match condition")
    preds: list[Predicate] = []
    parts: list[str] = []
    for key, value in match.items():
        op = next((sfx for sfx in _OPS if key.endswith(sfx)), None)
        field_name = key[: -len(op)] if op else key
        if field_name not in _REQUEST_FIELDS:
            raise ValueError(f"exclusion matches unknown request field {field_name!r}")
        if op:
            preds.append(_OPS[op](field_name, value))
            parts.append(f"{field_name} {'>' if op == '_gt' else '<'} {value}")
        else:
            preds.append(_field_equals(field_name, value))
            parts.append(f"{field_name} = {str(value).lower() if isinstance(value, bool) else value}")
    return (lambda r: all(p(r) for p in preds)), " and ".join(parts)


@dataclass(frozen=True)
class ExclusionRule:
    id: str
    enabled: bool
    predicate: Predicate
    condition_text: str
    description: str
    metric: dict[str, Any]

    @staticmethod
    def from_config(cfg: ExclusionConfig) -> "ExclusionRule":
        pred, text = _compile(cfg.match)
        return ExclusionRule(cfg.id, cfg.enabled, pred, text, cfg.description, cfg.metric)

    def matches(self, r: RequestObservation) -> bool:
        return self.predicate(r)

    def explain(self, removed: int) -> str:
        return f"removed {removed:,} requests: {self.condition_text}"


def build_rules(configs: list[ExclusionConfig]) -> list[ExclusionRule]:
    ids = [c.id for c in configs]
    if len(ids) != len(set(ids)):
        raise ValueError("exclusion rule ids must be unique")
    return [ExclusionRule.from_config(c) for c in configs]
