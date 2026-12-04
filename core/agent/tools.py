"""Typed tools (R15): the only way the agent touches the world.

Each tool declares its kind, its argument schema and the minimum autonomy
level it needs. Anything not in the registry and the configured allowlist is
refused. There is no shell, no free-form HTTP and no direct state write.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

LEVEL = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
KIND_MIN_LEVEL = {"read": "L0", "reason": "L0", "propose": "L1", "write": "L2"}


@dataclass
class ToolSpec:
    name: str
    kind: str                                   # read | reason | propose | write
    description: str
    args: dict[str, str] = field(default_factory=dict)       # name -> "str" | "int" | "list"
    required: tuple[str, ...] = ()
    fn: Callable[..., Any] | None = None

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "description": self.description,
                "args": self.args, "required": list(self.required)}


class ToolError(Exception):
    def __init__(self, guard: str, message: str):
        super().__init__(message)
        self.guard, self.message = guard, message


_TYPES = {"str": str, "int": int, "list": list, "dict": dict}


class ToolRegistry:
    def __init__(self, allowlist: dict[str, list[str]]):
        self.allow = {name for names in allowlist.values() for name in names}
        self.tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self.tools[spec.name] = spec

    def catalogue(self, level: str) -> list[dict[str, Any]]:
        return [t.describe() for t in self.tools.values()
                if t.name in self.allow and LEVEL[KIND_MIN_LEVEL[t.kind]] <= LEVEL.get(level, 1)]

    def check(self, name: str, args: Any, level: str) -> ToolSpec:
        """Tool guardrail: allowlist, autonomy level and argument schema."""
        spec = self.tools.get(name)
        if spec is None or name not in self.allow:
            raise ToolError("tool", f"{name!r} is not an allowed tool; allowed: {', '.join(sorted(self.allow & set(self.tools)))}")
        need = KIND_MIN_LEVEL[spec.kind]
        if LEVEL.get(level, 1) < LEVEL[need]:
            raise ToolError("policy", f"{name} is a {spec.kind} tool and needs {need}; the incident is at {level}")
        if not isinstance(args, dict):
            raise ToolError("tool", f"arguments for {name} must be an object")
        unknown = set(args) - set(spec.args)
        if unknown:
            raise ToolError("tool", f"{name} does not take {', '.join(sorted(unknown))}")
        for a in spec.required:
            if a not in args or args[a] in (None, ""):
                raise ToolError("tool", f"{name} needs {a}")
        for a, v in args.items():
            if not isinstance(v, _TYPES[spec.args[a]]):
                raise ToolError("tool", f"{name}.{a} must be {spec.args[a]}")
        return spec
