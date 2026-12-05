"""Example custom hook (team-owned, no change to the agent loop).

Change freeze: during a declared freeze window the agent may still investigate,
but it may not propose plans. Turn it on with CHANGE_FREEZE=1 in .env.
"""
import os

from core.agent.hooks import HookVerdict


def change_freeze(ctx: dict):
    if os.environ.get("CHANGE_FREEZE") == "1" and ctx.get("tool") == "propose_plan":
        return HookVerdict("", "", "block", "change freeze is active: investigate only, no plans")
    return None


def register(bus):
    bus.register("change-freeze", "pre_tool", change_freeze,
                 "custom: block plans during a change freeze (CHANGE_FREEZE=1)", source="hooks/example_change_freeze.py")
