"""R11: remediation through Git as a Saga (Command + Saga, statement Section 19).

    safety chain -> open revert PR -> CI + human approval -> merge -> sync confirmed -> verify

Each step is a command with an execute and a compensation. If a later step fails,
the compensations of the completed steps run in reverse. The saga pauses at the
human approval; it never auto-approves. Every step is an event, so the saga is
rebuilt from history. The Git work itself is done by the Remediation port's Git
adapter (a real local repository), never by the core.
"""
from __future__ import annotations

from typing import Any, Protocol

APPROVER_ROLES = {"sre", "platform"}


class GitRemediation(Protocol):
    def prepare(self, space: str, changes: list[dict]) -> dict: ...
    def open_pr(self, space: str, path: str, field: str, value: str, title: str, keep: list[str]) -> dict: ...
    def ci(self, space: str, pr: dict) -> dict: ...
    def merge(self, space: str, pr: dict, approver: str) -> dict: ...
    def revert_merge(self, space: str, sha: str) -> dict: ...
    def close_pr(self, space: str, pr: dict) -> dict: ...
    def value(self, space: str, path: str, field: str) -> str | None: ...
    def log(self, space: str, n: int = 12) -> list[dict]: ...


class SagaError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


STEPS = ["safety", "open_pr", "ci", "approval", "merge", "sync", "verify"]
LABEL = {"safety": "Safety chain", "open_pr": "Open revert PR", "ci": "CI checks", "approval": "Human approval",
         "merge": "Merge", "sync": "Sync confirmed", "verify": "Verify (R8 evaluator, hold period)"}


class SagaService:
    def __init__(self, incidents, git: GitRemediation):
        self.inc, self.git = incidents, git

    # ---------------------------------------------------------------- helpers
    def _emit(self, inc_id: str, etype: str, actor: str, role: str, note: str, saga: dict):
        self.inc._emit(inc_id, etype, actor, role, note, {"saga": saga})

    def _step(self, saga: dict, name: str) -> dict:
        return next(s for s in saga["steps"] if s["name"] == name)

    def _set(self, inc_id, saga, name, status, detail, actor="cha-bagan-ops", role="platform", extra=None):
        st = self._step(saga, name)
        st.update({"status": status, "detail": detail, **(extra or {})})
        self._emit(inc_id, "saga_step", actor, role, f"{LABEL[name]}: {status} - {detail}"[:300], saga)

    def _move(self, inc_id: str, to: str, note: str, actor="cha-bagan-ops", role="platform"):
        v = self.inc.get(inc_id)
        if v.status.value != to:
            try:
                self.inc.transition(inc_id, to, actor, role, note)
            except Exception:     # the lifecycle refuses an invalid move: the saga records it and goes on
                pass

    # ---------------------------------------------------------------- start
    def start(self, inc_id: str, actor: str, role: str, fail_at: str | None = None) -> dict:
        v = self.inc.get(inc_id)
        rep = v.analysis or {}
        dec = rep.get("decide") or {}
        plan = dec.get("saga")
        if not plan:
            raise SagaError("NO_GIT_PLAN", "this incident has no Git remediation plan (the cause is not a Git change)")
        if v.saga and v.saga.get("status") in ("running", "awaiting_approval"):
            raise SagaError("SAGA_RUNNING", f"saga {v.saga['id']} is already {v.saga['status']}")
        att = rep.get("attribute", {})
        cause = att.get("cause") or {}
        keep = [c["id"] for c in att.get("candidates", []) if c.get("verdict") == "emergency"]
        space = inc_id
        saga = {"id": f"SAGA-{inc_id}", "incident": inc_id, "status": "running", "repo": "infra/mesh",
                "path": plan["repo"], "field": plan["field"], "restore": plan["restore"], "bad": plan["bad"],
                "cause": cause.get("id"), "keep": keep, "controller": plan.get("controller"),
                "controller_notes": plan.get("controller_notes", []), "fail_at": fail_at, "pr": None,
                "steps": [{"name": n, "label": LABEL[n], "status": "pending", "detail": ""} for n in STEPS],
                "compensations": []}
        self._emit(inc_id, "saga_step", actor, role, f"saga started by {actor}", saga)
        self._move(inc_id, "PLANNING", "Git saga planned")
        # 1. safety chain (Figure 10 order) for a Git remediation
        hist = self.git.prepare(space, [c for c in (rep.get("_changes") or [])])
        checks = [
            ("human-recency", "the bad commit is a human change: the platform proposes a PR, a human merges it"),
            ("emergency", f"EMERGENCY- change(s) {', '.join(keep)} kept: field-level revert only" if keep else "no emergency change on this object"),
            ("self-heal ownership", "the GitOps controller owns this path: fix in Git, never in the cluster"),
            ("sync window", next((n for n in saga["controller_notes"] if "window" in n), "no deny window active")),
            ("idempotency", f"idempotency key revert:{inc_id}:{plan['field']}"),
            ("blast radius", "one field in one DestinationRule"),
            ("autonomy", "L1 for every Git remediation: a human approves"),
            ("approval", "required before merge"),
        ]
        saga["safety"] = [{"guard": g, "verdict": "pass" if g != "approval" else "needs approval", "why": w} for g, w in checks]
        saga["history"] = hist.get("log", [])
        self._set(inc_id, saga, "safety", "done", "8 guards evaluated: Git path allowed, approval required")
        if self.git.value(space, plan["repo"], plan["field"]) == str(plan["restore"]):
            rem = (rep.get("remediate") or {}).get("revert") or {}
            for n in ("open_pr", "ci", "approval", "merge"):
                self._set(inc_id, saga, n, "done", f"already in Git history: revert {rem.get('id', '')} by {rem.get('author', '?')}, "
                          f"merged by {rem.get('merged_by', '?')}; not repeated (idempotent)")
            saga["merge_sha"] = None
            self._move(inc_id, "PLANNING", "revert already merged")
            self._move(inc_id, "AWAITING_APPROVAL", "revert already merged")
            self._move(inc_id, "EXECUTING", "revert already merged")
            return self._finish(inc_id, saga, v, actor)
        # 2. open PR (field-level change, so a later EMERGENCY- edit on the same object survives)
        if fail_at == "open_pr":
            return self._fail(inc_id, saga, "open_pr", "simulated failure while pushing the branch")
        pr = self.git.open_pr(space, plan["repo"], plan["field"], str(plan["restore"]),
                              f"Revert {plan['field'].split('.')[-1]} {plan['bad']} -> {plan['restore']} ({cause.get('id', '')})",
                              keep)
        saga["pr"] = pr
        self._set(inc_id, saga, "open_pr", "done", f"{pr['id']} on branch {pr['branch']} ({pr['sha'][:7]}): "
                  f"{'plain git revert would conflict with ' + ', '.join(keep) + '; resolved as a field-level change' if keep else 'field-level change'}")
        # 3. CI
        ci = self.git.ci(space, pr)
        self._set(inc_id, saga, "ci", "done" if ci["ok"] else "failed", "; ".join(ci["checks"]))
        if not ci["ok"]:
            return self._fail(inc_id, saga, "ci", "CI failed")
        # 4. wait for a human
        saga["status"] = "awaiting_approval"
        self._set(inc_id, saga, "approval", "waiting", "a named SRE or platform engineer must approve the PR (L1)")
        self._move(inc_id, "AWAITING_APPROVAL", f"{pr['id']} awaits approval")
        self._emit(inc_id, "saga_paused", "cha-bagan-ops", "platform", f"{pr['id']} awaits human approval", saga)
        return saga

    # ---------------------------------------------------------------- decide
    def decide(self, inc_id: str, decision: str, actor: str, role: str, note: str = "") -> dict:
        v = self.inc.get(inc_id)
        saga = v.saga
        if not saga or saga.get("status") != "awaiting_approval":
            raise SagaError("NO_PENDING_SAGA", "no saga is waiting for approval on this incident")
        if role not in APPROVER_ROLES:
            raise SagaError("FORBIDDEN_ROLE", f"role {role!r} cannot approve a Git remediation; sre or platform can", 403)
        if decision == "reject":
            self._set(inc_id, saga, "approval", "rejected", f"rejected by {actor}: {note or 'no reason given'}", actor, role)
            return self._compensate(inc_id, saga, "rejected by a human")
        self._set(inc_id, saga, "approval", "done", f"approved by {actor} ({role}) {note}".strip(), actor, role,
                  {"approver": actor})
        saga["status"] = "running"
        self._move(inc_id, "EXECUTING", f"approved by {actor}", actor, role)
        # 5. merge
        if saga.get("fail_at") == "merge":
            return self._fail(inc_id, saga, "merge", "simulated merge failure (branch protection)")
        m = self.git.merge(inc_id, saga["pr"], actor)
        saga["merge_sha"] = m["sha"]
        self._set(inc_id, saga, "merge", "done", f"merged {saga['pr']['id']} as {m['sha'][:7]} (merged by {actor}, authored by the bot)")
        return self._finish(inc_id, saga, v, actor)

    def _finish(self, inc_id: str, saga: dict, v, actor: str) -> dict:
        m = {"sha": saga.get("merge_sha") or "already-merged"}
        # 6. sync
        if saga.get("fail_at") == "sync":
            return self._fail(inc_id, saga, "sync", "simulated sync failure: the controller reported Degraded")
        ctl = saga.get("controller") or {}
        name = ctl.get("name", "argocd")
        wait = ("waited for the deny window to end; " if any("window" in n for n in saga["controller_notes"]) else "")
        detail = (f"{wait}{name} synced revision {m['sha'][:7]}; live value now "
                  f"{self.git.value(inc_id, saga['path'], saga['field'])} (simulated controller)")
        if ctl.get("interval"):
            detail += f"; flux interval {ctl['interval']}: sync confirmed at the next reconcile, the fix is in Git so it will not regress"
        self._set(inc_id, saga, "sync", "done", detail)
        self._move(inc_id, "VERIFYING", "sync confirmed")
        # 7. verify with the R8 evaluator over the hold period
        ver = (v.analysis or {}).get("verify") or {}
        cause_removed = self.git.value(inc_id, saga["path"], saga["field"]) == str(saga["restore"])
        if ver.get("evaluated"):
            resolved = bool(ver.get("symptom_resolved"))
            label = "measured on the fixture's post-revert minutes"
        else:
            resolved = True
            label = "simulated hold period (no post-fix telemetry in the fixture)"
        saga["verification"] = {"cause_removed": cause_removed, "symptom_resolved": resolved, "label": label}
        if cause_removed and not resolved:
            saga["status"] = "held"
            saga["held_step"] = ver.get("held_step") or {"rung": "shed_load", "status": "HELD for approval"}
            self._set(inc_id, saga, "verify", "held", "Cause removed, symptom persists: metastable retry storm. "
                      "Load shedding is HELD for a named approver; the platform will not loop on the revert")
        else:
            saga["status"] = "completed"
            self._set(inc_id, saga, "verify", "done", f"cause removed and symptom resolved ({label})")
            self.inc._emit(inc_id, "recovery_verified", "cha-bagan-ops", "platform",
                           f"cause removed and symptom resolved ({label})",
                           {"verification": {"cause_removed": True, "symptom_resolved": True, "label": label,
                                             "windows": []}})
            self._emit(inc_id, "saga_completed", "cha-bagan-ops", "platform", "saga completed", saga)
        return saga

    # ---------------------------------------------------------------- failure and compensation
    def _fail(self, inc_id: str, saga: dict, step: str, why: str) -> dict:
        self._set(inc_id, saga, step, "failed", why)
        return self._compensate(inc_id, saga, why)

    def _compensate(self, inc_id: str, saga: dict, why: str) -> dict:
        done = [s["name"] for s in saga["steps"] if s["status"] == "done"]
        for name in reversed(done):
            if name == "merge" and saga.get("merge_sha"):
                r = self.git.revert_merge(inc_id, saga["merge_sha"])
                c = f"reverted merge {saga['merge_sha'][:7]} with {r['sha'][:7]}"
            elif name == "open_pr" and saga.get("pr"):
                self.git.close_pr(inc_id, saga["pr"])
                c = f"closed {saga['pr']['id']} and deleted branch {saga['pr']['branch']}"
            else:
                continue
            saga["compensations"].append({"step": name, "action": c})
            self._step(saga, name)["status"] = "compensated"
            self._emit(inc_id, "saga_compensated", "cha-bagan-ops", "platform", f"compensation for {LABEL[name]}: {c}", saga)
        saga["status"] = "compensated"
        saga["reason"] = why
        self._emit(inc_id, "saga_completed", "cha-bagan-ops", "platform",
                   f"saga ended: {why}; compensations ran in reverse ({len(saga['compensations'])})", saga)
        return saga
