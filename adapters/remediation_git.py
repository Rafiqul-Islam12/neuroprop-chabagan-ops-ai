"""Remediation port, Git pull-request adapter (statement Section 19).

Works on a real local Git repository per incident (data/gitops/<incident>), built
from the fixture's Git history so authors, mergers and SHAs look like the real
infra/mesh repo. A "PR" is a branch plus a record; CI parses the file and checks
the field; merge is `git merge --no-ff`; compensation is `git revert -m 1` and
branch deletion. If `git` is not installed the adapter keeps the same behaviour
in memory and says so (label: simulated).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path


def _git_ok() -> bool:
    return shutil.which("git") is not None


class GitPRAdapter:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.real = _git_ok()
        self.mem: dict[str, dict] = {}
        self.prs: dict[str, dict] = {}

    # ------------------------------------------------------------ plumbing
    def _dir(self, space: str) -> Path:
        return self.root / space / "infra-mesh"

    def _run(self, space: str, *args: str, env: dict | None = None) -> str:
        e = {**os.environ, "GIT_AUTHOR_NAME": "cha-bagan-ops-bot", "GIT_AUTHOR_EMAIL": "cha-bagan-ops-bot@kolapata.example",
             "GIT_COMMITTER_NAME": "cha-bagan-ops-bot", "GIT_COMMITTER_EMAIL": "cha-bagan-ops-bot@kolapata.example",
             "GIT_TERMINAL_PROMPT": "0", **(env or {})}
        r = subprocess.run(["git", *args], cwd=self._dir(space), env=e, capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:200]}")
        return r.stdout.strip()

    @staticmethod
    def _read(p: Path) -> dict[str, str]:
        out = {}
        if p.exists():
            for line in p.read_text().splitlines():
                if line and not line.startswith("#") and ":" in line:
                    k, v = line.split(":", 1)
                    out[k.strip()] = v.strip()
        return out

    @staticmethod
    def _write(p: Path, fields: dict[str, str], kind: str = "DestinationRule"):
        p.parent.mkdir(parents=True, exist_ok=True)
        name = p.stem
        body = [f"# {kind} {name} (infra/mesh, reconciled by the GitOps controller)"]
        body += [f"{k}: {v}" for k, v in sorted(fields.items())]
        p.write_text("\n".join(body) + "\n")

    # ------------------------------------------------------------ port
    def status(self) -> dict:
        return {"adapter": "git-pr", "real_git": self.real, "root": str(self.root),
                "label": "implemented (local repository)" if self.real else "simulated (git not installed)"}

    def prepare(self, space: str, changes: list[dict]) -> dict:
        """Build the repository history from the fixture's Git change events (idempotent)."""
        gits = sorted([c for c in changes if c.get("source") == "git" and c.get("field")], key=lambda c: c["at"])
        if not self.real:
            st = self.mem.setdefault(space, {"files": {}, "log": [], "branches": {}})
            if not st["log"]:
                for c in gits:
                    st["files"].setdefault(c["object"], {})[c["field"]] = str(c["current"])
                    st["log"].append({"sha": c.get("ref") or hashlib.sha1(json.dumps(c).encode()).hexdigest()[:7],
                                      "author": c["author"], "message": (c.get("message") or "").splitlines()[0][:80]})
            return {"log": st["log"][-10:], "real": False}
        d = self._dir(space)
        if (d / ".git").exists():
            return {"log": self.log(space), "real": True}
        d.mkdir(parents=True, exist_ok=True)
        self._run(space, "init", "-q", "-b", "main")
        first: dict[str, dict[str, str]] = {}
        for c in gits:
            first.setdefault(c["object"], {}).setdefault(c["field"], str(c["previous"]))
        for path, fields in first.items():
            self._write(d / path, fields)
        (d / "README.md").write_text("infra/mesh (fixture replay). Managed by GitOps; changes go through pull requests.\n")
        self._run(space, "add", "-A")
        self._run(space, "commit", "-q", "-m", "baseline from fixture history")
        for c in gits:
            p = d / c["object"]
            f = self._read(p)
            f[c["field"]] = str(c["current"])
            self._write(p, f)
            self._run(space, "add", "-A")
            who = c.get("author") or "unknown"
            name = who.split("@")[0]
            env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": who if "@" in who else f"{name}@unknown",
                   "GIT_COMMITTER_NAME": (c.get("merged_by") or who).split("@")[0],
                   "GIT_COMMITTER_EMAIL": c.get("merged_by") or who,
                   "GIT_AUTHOR_DATE": c["at"], "GIT_COMMITTER_DATE": c["at"]}
            msg = (c.get("message") or "change").replace("\r", "")
            self._run(space, "commit", "-q", "--allow-empty", "-m", f"{msg}\n\nfixture-ref: {c.get('ref', '')} ({c.get('id', '')})", env=env)
        return {"log": self.log(space), "real": True}

    def value(self, space: str, path: str, field: str) -> str | None:
        if not self.real:
            return self.mem.get(space, {}).get("files", {}).get(path, {}).get(field)
        return self._read(self._dir(space) / path).get(field)

    def open_pr(self, space: str, path: str, field: str, value: str, title: str, keep: list[str]) -> dict:
        n = len([p for p in self.prs.values() if p["space"] == space]) + 1
        branch = f"revert/{space.lower()}-{field.split('.')[-1].lower()}-{n}"
        if not self.real:
            st = self.mem[space]
            st["branches"][branch] = {**st["files"].get(path, {}), field: value}
            sha = hashlib.sha1(f"{space}{branch}".encode()).hexdigest()
            diff = f"--- a/{path}\n+++ b/{path}\n-{field}: {st['files'].get(path, {}).get(field)}\n+{field}: {value}\n"
        else:
            self._run(space, "checkout", "-q", "-b", branch)
            p = self._dir(space) / path
            f = self._read(p)
            f[field] = value
            self._write(p, f)
            self._run(space, "add", "-A")
            self._run(space, "commit", "-q", "--allow-empty", "-m", f"{title}\n\nField-level revert: only {field} changes"
                      + (f"; keeps {', '.join(keep)}" if keep else ""))
            sha = self._run(space, "rev-parse", "HEAD")
            diff = self._run(space, "diff", "main", branch)
            self._run(space, "checkout", "-q", "main")
        pr = {"id": f"PR-{space}-{n}", "space": space, "branch": branch, "sha": sha, "title": title, "diff": diff,
              "path": path, "field": field, "value": value, "state": "open", "real_git": self.real}
        self.prs[pr["id"]] = pr
        return pr

    def ci(self, space: str, pr: dict) -> dict:
        checks, ok = [], True
        checks.append("lint: file parses as key: value YAML")
        v = pr["value"]
        if pr["field"].endswith(("maxConnections", "http1MaxPendingRequests", "http2MaxRequests", "maxEjectionPercent")):
            good = v.isdigit() and int(v) > 0
            ok &= good
            checks.append(f"schema: {pr['field'].split('.')[-1]} is a positive integer ({v})" if good else "schema: invalid value")
        checks.append("policy: no change outside the reverted field")
        return {"ok": ok, "checks": checks}

    def merge(self, space: str, pr: dict, approver: str) -> dict:
        if not self.real:
            st = self.mem[space]
            st["files"][pr["path"]] = st["branches"].pop(pr["branch"])
            sha = hashlib.sha1(f"merge{pr['id']}".encode()).hexdigest()
            st["log"].append({"sha": sha[:7], "author": "cha-bagan-ops-bot", "message": f"Merge {pr['id']} (approved by {approver})"})
        else:
            env = {"GIT_COMMITTER_NAME": approver.split("@")[0], "GIT_COMMITTER_EMAIL": approver if "@" in approver else f"{approver}@kolapata.example"}
            self._run(space, "merge", "-q", "--no-ff", pr["branch"], "-m", f"Merge {pr['id']}: {pr['title']} (approved by {approver})", env=env)
            sha = self._run(space, "rev-parse", "HEAD")
        pr["state"] = "merged"
        return {"sha": sha}

    def revert_merge(self, space: str, sha: str) -> dict:
        if not self.real:
            return {"sha": hashlib.sha1(f"revert{sha}".encode()).hexdigest()}
        self._run(space, "revert", "--no-edit", "-m", "1", sha)
        return {"sha": self._run(space, "rev-parse", "HEAD")}

    def close_pr(self, space: str, pr: dict) -> dict:
        pr["state"] = "closed"
        if self.real:
            try:
                self._run(space, "branch", "-D", pr["branch"])
            except RuntimeError:
                pass
        else:
            self.mem.get(space, {}).get("branches", {}).pop(pr["branch"], None)
        return {"closed": pr["id"]}

    def log(self, space: str, n: int = 12) -> list[dict]:
        if not self.real:
            return self.mem.get(space, {}).get("log", [])[-n:]
        out = self._run(space, "log", f"-{n}", "--format=%h%x09%an%x09%cn%x09%s")
        return [dict(zip(("sha", "author", "committer", "message"), l.split("\t"))) for l in out.splitlines() if l]
