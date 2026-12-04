# ADR 0002: Remediate through Git so the platform never fights the GitOps controller

Status: accepted · Date: 2026-12-04

## Context
The bad value lives in Git. Argo CD with self-heal reverts a cluster-only fix within seconds (scenario G); a Flux-style controller with a 10-minute interval reverts it silently later (variant gitops-flux-slow). A plain `git revert` can also undo a later, deliberate EMERGENCY- change on the same object (variant gitops-revert-conflict).

## Decision
Remediation of a Git-owned object is a Saga (`core/saga.py`): safety chain → field-level revert PR → human approval + CI → merge → sync confirmed → verify, each step with a compensation (close PR and delete branch, `git revert -m 1` of the merge). Only the faulty field is changed, so other edits to the same file, including emergency ones, survive. The Decide stage reads the controller (self-heal, interval, deny sync window) and predicts the regression of any out-of-band fix. Git remediation is always L1: a human approves.

## Consequences
* No fight with the controller; the fix survives every reconcile.
* Slower than a cluster patch; when a deny sync window is active the platform may apply an L2 out-of-band patch and the PR makes Git agree before the window ends.
* The Git adapter (`adapters/remediation_git.py`) works on a real local repository; without `git` it degrades to an in-memory simulation and says so.
