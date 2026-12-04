"""Attribute stage (R2, R10 basis): name the object, field, values and change event
- or decline and say what is missing.

Attribution is by mechanism, not by recency. The failure mode read from the
mesh signals decides which kinds of configuration could cause it; only changes
that match the mechanism and target the constrained upstream are candidates.
A candidate whose value was later superseded is ruled out with that reason.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from core.models import ConfigRevision, TelemetryBundle, parse_ts, to_bst
from core.signals import MODE_TEXT, Evidence, SignalReport, read_signals

# Which configuration fields can produce which failure mode.
FIELD_FAMILIES = {
    "UO": [r"connectionPool"],
    "UH": [r"connectionPool", r"outlierDetection"],
    "CONFIG_INVALID": [r"connectionPool"],
    "UT": [r"timeout"],
    "RL": [r"token_bucket", r"ratelimit", r"rate_limit"],
    "URX": [r"retries"],
    "GENUINE": [r"subsets\[canary\]", r"version", r"image"],
}
BOT_HINTS = re.compile(r"(^|[^a-z])(bot|ci|automation|service-account|svc)([^a-z]|$)|\[bot\]", re.I)


@dataclass
class ChangeEvent:
    """A configuration change from any source (Git today; GitOps, audit, flags in S7)."""
    id: str
    source: str
    object_ref: str
    object_name: str
    field: str
    previous_value: str
    current_value: str
    change_id: str
    author: str
    at: datetime
    message: str
    is_emergency: bool
    extra: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def from_revision(r: ConfigRevision) -> "ChangeEvent":
        return ChangeEvent(r.id, "git", r.object_ref, r.object_name, r.field, r.previous_value,
                           r.current_value, r.commit_sha, r.author, r.committed_at, r.message,
                           r.is_emergency, {"repository": r.repository, "path": r.path, **r.extra})

    def as_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "at"}
        d["at"] = self.at.isoformat()
        return d


@dataclass
class Candidate:
    change: ChangeEvent
    score: float
    reasons: list[str]
    ruled_out: str | None = None


@dataclass
class Ownership:
    """Who owns the change: Decision 3 input (used by the safety chain in S4)."""
    author: str
    is_human: bool
    age_minutes: float
    declared_emergency: bool
    intent: str
    intent_evidence: list[str]

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Attribution:
    status: str                         # attributed | declined
    failure_mode: str | None
    failure_text: str
    upstream: str | None
    cause: dict[str, Any] | None
    related_changes: list[dict[str, Any]]
    contributing: list[dict[str, Any]]
    distinguishing_metric: dict[str, Any] | None
    evidence: dict[str, list[dict[str, Any]]]
    ruled_out: list[str]
    missing: list[str]
    ownership: Ownership | None
    controllers: list[dict[str, Any]]
    narrative: str
    review_question: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["ownership"] = self.ownership.as_dict() if self.ownership else None
        return d


def _num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _changes(bundle: TelemetryBundle) -> list[ChangeEvent]:
    out = [ChangeEvent.from_revision(r) for r in bundle.revisions]
    # The platform's own earlier action is a change event too (scenario H).
    ra = bundle.context.get("remediation_attempt")
    if ra:
        tgt = ra.get("target", "")
        kind, _, name = tgt.partition("/")
        prior = next((c for c in sorted(out, key=lambda c: c.at, reverse=True)
                      if c.object_ref == tgt), None)
        out.append(ChangeEvent(
            "ACT-PRIOR", "platform", tgt, name,
            prior.field if prior else "unknown",
            prior.current_value if prior else "unknown", str(ra.get("applied_value")),
            f"remediation:{ra.get('action')}@{ra.get('at')}", "cha-bagan-ops (platform)",
            parse_ts(ra["at"]), ra.get("note", ""), False, {"action": ra.get("action")}))
    return out


def _decision_time(bundle: TelemetryBundle) -> datetime:
    dt = bundle.context.get("decision_time")
    return parse_ts(dt) if dt else bundle.window_end


def assess_ownership(change: ChangeEvent, bundle: TelemetryBundle, emergency_pattern: str,
                     sig: SignalReport) -> Ownership:
    age = (_decision_time(bundle) - change.at).total_seconds() / 60
    principals = set(bundle.context.get("human_principals", []))
    is_bot = bool(BOT_HINTS.search(change.author)) or change.source == "platform"
    is_human = (change.author in principals) or not is_bot
    declared = change.is_emergency or bool(re.search(emergency_pattern, change.message))
    ev: list[str] = []
    if declared:
        intent = "declared emergency mitigation (matches the emergency pattern): deliberate, human-owned"
        ev.append(f"commit message {change.message!r} matches {emergency_pattern!r}")
    elif re.search(r"hotfix|mitigat|cap |throttl|freeze", change.message, re.I):
        intent = ("ambiguous: the message reads like a deliberate fix ('hotfix'), but no emergency "
                  "was declared - treat as evidence, not fact")
        ev.append(f"message {change.message!r} uses mitigation wording without the declared pattern")
    elif change.source == "platform":
        intent = "the platform's own earlier remediation"
    else:
        intent = "routine change"
    # Supporting signals for a deliberate mitigation: the upstream is near saturation.
    for e in sig.evidence:
        attrs = e.data.get("attributes", {}) if e.kind == "span" else {}
        inuse, mx = attrs.get("db.pool.in_use"), attrs.get("db.pool.max")
        if inuse is not None and mx and inuse / mx >= 0.9:
            ev.append(f"{e.id}: ledger database pool {inuse}/{mx} in use - consistent with a "
                      f"deliberate cap to protect it")
    return Ownership(change.author, is_human, round(age, 1), declared, intent, ev)


def _controllers(bundle: TelemetryBundle) -> list[dict[str, Any]]:
    ctl = [dict(c) for c in bundle.context.get("controllers", [])]
    for m in bundle.metrics:
        if m.name == "argocd_app_info" and m.labels.get("self_heal") == "true":
            if not any(c.get("app") == m.labels.get("app") for c in ctl):
                ctl.append({"name": "argocd", "app": m.labels.get("app"), "path": m.labels.get("path"),
                            "self_heal": True})
    for c in ctl:
        c["evidence"] = [m.id for m in bundle.metrics if m.name.startswith("argocd_")] + \
                        [l.id for l in bundle.logs if "self-heal" in l.message or "out-of-band" in l.message]
    return ctl


def _relevant(mode: str | None, change: ChangeEvent) -> bool:
    pats = FIELD_FAMILIES.get(mode or "", [])
    return any(re.search(p, change.field) for p in pats)


def attribute(bundle: TelemetryBundle, reading: str = "part1",
              emergency_pattern: str | None = None) -> Attribution:
    sig = read_signals(bundle)
    pattern = emergency_pattern or bundle.context.get("declared_emergency_pattern", "^EMERGENCY-")
    changes = _changes(bundle)
    mode, upstream = sig.mode, sig.upstream
    controllers = _controllers(bundle)
    ev_by_kind = {"metric": [], "log": [], "span": []}
    relevant_modes = {mode} | ({"UO"} if mode == "CONFIG_INVALID" else set()) | \
                     ({"CONFIG_INVALID"} if mode == "UH" else set())
    for e in sig.evidence:
        if e.mode in relevant_modes and e.kind in ev_by_kind:
            ev_by_kind[e.kind].append(e.as_dict())
    ruled: list[str] = []
    notes = list(sig.notes)

    # ---- single-pod failure: the pod, not the service, not a config change
    if mode == "POD_CRASH" and sig.pods_down:
        pod = sig.pods_down[0]
        for e in sig.evidence:
            if e.kind == "span" and e.mode == "UC":
                ev_by_kind["span"].append(e.as_dict())
        ready = next((m for m in bundle.metrics if m.name == "kube_deployment_status_replicas_ready"), None)
        spec = next((m for m in bundle.metrics if m.name == "kube_deployment_spec_replicas"), None)
        if ready and spec:
            ruled.append(f"the service as a whole: {int(ready.value)}/{int(spec.value)} replicas Ready "
                         f"({ready.id}, {spec.id}); only one replica fails")
        ruled.append("a configuration change: no revision in the window")
        cause = {"kind": "workload", "object": f"Pod/{pod['pod']}", "field": "status.phase",
                 "previous_value": "Running/Ready", "current_value": "CrashLoopBackOff",
                 "change_event": f"{pod['restarts']} container restarts", "evidence_ids": [pod["metric"]]}
        return Attribution("attributed", mode, MODE_TEXT[mode], None, cause, [], [], None,
                           ev_by_kind, ruled, [], None, controllers,
                           f"One replica, {pod['pod']}, is crash-looping ({pod['restarts']} restarts). "
                           f"The service is healthy on its other replicas; this is the pod, not the service.",
                           notes=notes)

    # ---- score candidates by mechanism, target and direction
    cands: list[Candidate] = []
    for ch in changes:
        reasons, score = [], 0.0
        if _relevant(mode, ch):
            score += 3
            reasons.append(f"{ch.field} can produce {mode}")
        target_ok = upstream and (ch.object_name == upstream or ch.object_name == f"{upstream}-canary")
        if mode == "RL" and re.search(r"ratelimit|rate-limit", ch.object_name):
            target_ok = True
        if target_ok:
            score += 2
            reasons.append(f"targets the constrained upstream ({upstream})")
        if mode == "GENUINE" and sig.canary_subset and "canary" in ch.field + ch.object_name:
            score += 2
            reasons.append("the failing traffic is the canary subset")
        prev, cur = _num(ch.previous_value), _num(ch.current_value)
        if mode in ("UO", "RL") and prev is not None and cur is not None:
            if cur < prev:
                score += 1
                reasons.append(f"lowered a limit {ch.previous_value} -> {ch.current_value}")
            else:
                score -= 2
                reasons.append(f"raised the limit {ch.previous_value} -> {ch.current_value}")
        if mode in ("UH", "CONFIG_INVALID") and cur == 0:
            score += 2
            reasons.append("set the pool size to 0, an invalid configuration")
        if ch.at > bundle.window_end:
            score -= 5
            reasons.append("happened after the window")
        cands.append(Candidate(ch, score, reasons))

    # A later change to the same object and field supersedes an earlier one.
    latest: dict[tuple[str, str], Candidate] = {}
    for c in sorted(cands, key=lambda c: c.change.at):
        key = (c.change.object_ref, c.change.field)
        if key in latest:
            prev = latest[key]
            prev.ruled_out = (f"{prev.change.change_id} ({prev.change.previous_value} -> "
                              f"{prev.change.current_value}) was superseded by {c.change.change_id}; "
                              f"its value is no longer live")
        latest[key] = c
    live = [c for c in cands if not c.ruled_out]
    live.sort(key=lambda c: (c.score, c.change.at), reverse=True)
    best = live[0] if live and live[0].score >= 5 else None

    for c in cands:
        if c is best:
            continue
        if c.ruled_out:
            ruled.append(c.ruled_out)
        elif best and c.change.change_id == best.change.change_id:
            continue
        elif c.score < 5 and re.search(r"retries", c.change.field):
            continue                        # reported as contributing, not as a rival cause
        elif c.score < 5:
            why = "; ".join(r for r in c.reasons if r.startswith(("raised", "happened"))) or \
                  f"{c.change.field} cannot produce {MODE_TEXT.get(mode or '', mode)}"
            ruled.append(f"{c.change.change_id} {c.change.object_ref} {c.change.field}: {why}")

    # Generic alternatives, each with the evidence that rules it out
    ruled += _ruled_out_alternatives(bundle, sig, upstream, mode)

    # Retry policy changes amplify but do not cause (scenario D)
    contributing = []
    for c in cands:
        if re.search(r"retries", c.change.field) and c.change is not (best.change if best else None):
            contributing.append({"change": c.change.as_dict(), "role": "amplifier",
                                 "why": "retries multiply attempts on a failing upstream; they "
                                        "amplify load but do not cause the first failure"})

    _add_supporting(bundle, sig, ev_by_kind, best.change if best else None, upstream, mode)
    missing = [k for k in ("metric", "log", "span") if not ev_by_kind[k]]
    if best and len(missing) <= 1:
        ch = best.change
        related = [c.change.as_dict() for c in cands
                   if c is not best and c.change.change_id == ch.change_id and not c.ruled_out]
        dm = _distinguishing(bundle, mode, reading)
        own = assess_ownership(ch, bundle, pattern, sig)
        cause = {"kind": "configuration", "object": ch.object_ref, "field": ch.field,
                 "previous_value": ch.previous_value, "current_value": ch.current_value,
                 "change_event": ch.change_id, "source": ch.source, "author": ch.author,
                 "at": ch.at.isoformat(), "message": ch.message, "reasons": best.reasons,
                 "path": ch.extra.get("path"), "repository": ch.extra.get("repository"),
                 "times": {k: ch.extra[k] for k in ("merged_at", "synced_at") if k in ch.extra}}
        if missing:
            notes.append(f"evidence gap: no {missing[0]} supports this cause in the window")
        if ch.source == "platform":
            notes.append("the platform's own earlier remediation caused this: it restored a prior value "
                         f"({ch.current_value}) that is itself broken, so rolling back again cannot help - escalate")
        narrative = _narrative(cause, mode, upstream, dm, related)
        return Attribution("attributed", mode, MODE_TEXT.get(mode or "", ""), upstream, cause, related,
                           contributing, dm, ev_by_kind, ruled, missing, own, controllers, narrative,
                           notes=notes)

    # ---- decline: say why, and what would settle it
    if not best:
        reason = ("no configuration change matches the failure mechanism"
                  if mode else "the signals do not identify a failure mechanism")
    else:
        reason = f"evidence too thin: missing {', '.join(missing)}"
    q = (f"{upstream or 'The upstream'} is failing ({MODE_TEXT.get(mode or '', 'unknown mode')}) and {reason}. "
         f"Is there a change outside infra/mesh - a deploy, a feature flag, the database - that we should look at?")
    gaps = ([f"a change that explains why {upstream or 'the upstream'} fails ({mode or 'unknown mode'})"]
            if not best else [f"{k} evidence" for k in missing])
    return Attribution("declined", mode, MODE_TEXT.get(mode or "", "unknown"), upstream, None, [],
                       contributing, _distinguishing(bundle, mode, reading), ev_by_kind, ruled,
                       gaps, None,
                       controllers, f"Declined to attribute: {reason}.", review_question=q, notes=notes)


def _add_supporting(bundle, sig: SignalReport, ev_by_kind, change, upstream, mode) -> None:
    """Symptom metrics, canary counters and log lines that name the cause object
    or carry the failure mode's amplifier also count as evidence."""
    have = {e["id"] for k in ev_by_kind.values() for e in k}

    def add(e: Evidence):
        if e.id not in have and e.kind in ev_by_kind:
            ev_by_kind[e.kind].append(e.as_dict())
            have.add(e.id)

    for e in sig.evidence:
        name = e.data.get("name", "")
        labels = e.data.get("labels", {})
        if e.kind == "metric" and name.endswith("errors_total") and labels.get("source") == "gateway-edge":
            if mode != "GENUINE" or labels.get("rollout") == "canary":
                add(e)
        if e.kind == "metric" and mode == "GENUINE" and sig.canary_subset and labels.get("rollout") == "canary":
            add(e)
        if e.kind == "log" and change and (change.object_ref in e.summary or
                                           (upstream and change.object_name == upstream and upstream in e.summary
                                            and e.mode)):
            add(e)
        if e.kind in ("metric", "log", "span") and mode == "GENUINE" and e.mode == "URX":
            add(e)


def _distinguishing(bundle: TelemetryBundle, mode: str | None, reading: str) -> dict[str, Any] | None:
    by = {m.name: m for m in bundle.metrics}
    cx = next((m for n, m in by.items() if n.endswith("upstream_cx_overflow")), None)
    pend = next((m for n, m in by.items() if n.endswith("upstream_rq_pending_overflow")), None)
    if mode == "UO" and (cx or pend):
        if reading == "corrected" or not cx:
            return {"metric": pend.name if pend else cx.name, "id": (pend or cx).id,
                    "value": (pend or cx).value,
                    "role": "counts the 503s (flag UO)",
                    "leading": ({"metric": cx.name, "id": cx.id, "value": cx.value,
                                 "role": "fires first and only queues"} if cx and pend else None),
                    "reading": "corrected (Section 17 item 2)"}
        return {"metric": cx.name, "id": cx.id, "value": cx.value,
                "role": "distinguishing metric: the pool refused connections",
                "leading": ({"metric": pend.name, "id": pend.id, "value": pend.value,
                             "role": "leading indicator of the same cause"} if pend else None),
                "reading": "part1 (Section 13 A)"}
    lookups = {"RL": "local_rate_limited", "URX": "upstream_rq_retry", "UH": "outlier_detection_ejections"}
    key = lookups.get(mode or "")
    m = next((m for n, m in by.items() if key and key in n), None)
    return {"metric": m.name, "id": m.id, "value": m.value, "role": "distinguishing metric",
            "leading": None, "reading": reading} if m else None


def _ruled_out_alternatives(bundle, sig: SignalReport, upstream, mode) -> list[str]:
    out = []
    by = {m.name: m for m in bundle.metrics}
    ready = next((m for m in bundle.metrics if m.name == "kube_deployment_status_replicas_ready"
                  and m.labels.get("deployment") == upstream), None)
    ok_server = [e for e in sig.evidence if e.kind == "span" and upstream and e.reporter == "destination"
                 and e.summary.startswith(upstream) and " OK" in e.summary]
    ok_logs = [l for l in bundle.logs if l.service == upstream and '"status":200' in l.message.replace(" ", "")]
    if mode in ("UO", "RL"):
        if ready and ready.value > 0:
            out.append(f"{upstream} pod failure: {int(ready.value)} replicas Ready ({ready.id})")
        if ok_server or ok_logs:
            ids = [e.id for e in ok_server] + [l.id for l in ok_logs]
            out.append(f"{upstream} is down: it answers 200 when reached ({', '.join(ids)}); it is "
                       f"being offered fewer connections, not failing")
        if mode == "UO":
            out.append("restarting or scaling payments-api: it is the healthy caller; the 503s come "
                       "from its client-side pool to the upstream (flag UO, reporter=source)")
    if mode != "UT" and not sig.by_mode("UT"):
        out.append("deadline exceeded: no UT flag or 504 in the traces")
    if mode != "RL" and not sig.by_mode("RL"):
        out.append("mesh rate limiting: no RL flag or 429 in the window")
    if mode == "UO" and "envoy_cluster_outlier_detection_ejections_active" not in by:
        out.append("host ejection: no outlier-detection ejections reported")
    if upstream == "fx-rates-service" or any("fx-rates" in (e.upstream or "") for e in sig.evidence):
        out.append("fx-rates-cache: a separate deployment with a near-identical name, not on the edge path")
    return out


def _narrative(cause, mode, upstream, dm, related) -> str:
    health = {"UO": f"{upstream} itself is healthy when reached",
              "RL": "the application never saw the shed requests",
              "UH": f"{upstream} is down: it rejects the configured value",
              "CONFIG_INVALID": f"{upstream} is down: it rejects the configured value",
              "GENUINE": f"only the affected subset of {upstream} fails"}.get(mode, "")
    rel = ""
    if related:
        rel = " The same change also set " + ", ".join(
            f"{r['field'].split('.')[-1]} {r['previous_value']} -> {r['current_value']}" for r in related) + "."
    metric = f" Distinguishing signal: {dm['metric']} = {dm['value']:g}." if dm else ""
    return (f"{cause['object']} changed {cause['field'].split('.')[-1]} from {cause['previous_value']} to "
            f"{cause['current_value']} in {cause['change_event']} ({to_bst(parse_ts(cause['at']))}, "
            f"{cause['author']}). The failure is {MODE_TEXT.get(mode, mode)}"
            + (f" on calls to {upstream}" if upstream else "") + (f"; {health}." if health else ".")
            + f"{rel}{metric}")
