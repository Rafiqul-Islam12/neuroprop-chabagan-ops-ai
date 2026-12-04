"""Incident lifecycle (statement Section 9) as an explicit State machine.

Invalid transitions are impossible by construction: every move goes through
`check_transition`, which knows the allowed edges and the preconditions.
"""
from __future__ import annotations

from enum import Enum


class Status(str, Enum):
    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


S = Status
ALLOWED: dict[Status, set[Status]] = {
    S.DETECTED: {S.ATTRIBUTING},
    S.ATTRIBUTING: {S.ATTRIBUTED, S.NEEDS_REVIEW},
    S.ATTRIBUTED: {S.PLANNING},
    S.NEEDS_REVIEW: {S.ATTRIBUTING},
    S.PLANNING: {S.AWAITING_APPROVAL, S.EXECUTING, S.ESCALATED},
    S.AWAITING_APPROVAL: {S.EXECUTING, S.NEEDS_REVIEW, S.ESCALATED},
    S.EXECUTING: {S.VERIFYING, S.ESCALATED},
    S.VERIFYING: {S.RESOLVED, S.PLANNING, S.ESCALATED},
    S.RESOLVED: {S.ATTRIBUTING},          # reopen keeps the original closure
    S.ESCALATED: {S.PLANNING},
}

# The forward path, for the UI pipeline stepper.
FORWARD = [S.DETECTED, S.ATTRIBUTING, S.ATTRIBUTED, S.PLANNING, S.AWAITING_APPROVAL,
           S.EXECUTING, S.VERIFYING, S.RESOLVED]

# Transitions that must carry a reason (return paths, Section 9 transition rules).
NEEDS_REASON = {
    (S.VERIFYING, S.PLANNING), (S.ESCALATED, S.PLANNING), (S.RESOLVED, S.ATTRIBUTING),
    (S.AWAITING_APPROVAL, S.NEEDS_REVIEW), (S.PLANNING, S.ESCALATED),
    (S.EXECUTING, S.ESCALATED), (S.VERIFYING, S.ESCALATED), (S.AWAITING_APPROVAL, S.ESCALATED),
}


class TransitionError(Exception):
    """Raised when a move is not allowed. `code` lets the API pick a distinct 409."""

    def __init__(self, code: str, message: str, detail: str, current: Status):
        super().__init__(message)
        self.code, self.message, self.detail, self.current = code, message, detail, current


def check_transition(current: Status, target: Status, *, reason: str = "",
                     has_verification: bool = False, has_closure: bool = False) -> None:
    if target not in ALLOWED[current]:
        allowed = ", ".join(sorted(s.value for s in ALLOWED[current])) or "none"
        raise TransitionError(
            "INVALID_TRANSITION",
            f"cannot move from {current.value} to {target.value}",
            f"current status is {current.value}; allowed next: {allowed}. State unchanged.",
            current)
    if (current, target) in NEEDS_REASON and not reason.strip():
        raise TransitionError(
            "REASON_REQUIRED",
            f"{current.value} -> {target.value} needs a recorded reason",
            "send a short reason; it is kept in the history", current)
    if target == S.RESOLVED and not (has_verification and has_closure):
        raise TransitionError(
            "VERIFICATION_REQUIRED",
            "an incident cannot be resolved without a recorded verification and closure",
            "record a verified recovery first (POST /incidents/{id}/verification)", current)
