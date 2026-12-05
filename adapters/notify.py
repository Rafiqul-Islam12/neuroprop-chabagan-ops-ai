"""Notification port adapter: appends to data/notifications.jsonl and, if
NOTIFY_WEBHOOK_URL is set (Slack or Discord incoming webhook), posts a short
message there. Best effort: a failed webhook never blocks the platform."""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path


class FileWebhookNotifier:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "notifications.jsonl"

    def __call__(self, kind: str, payload: dict) -> None:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, **payload}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, default=str) + "\n")
        except OSError:
            pass
        url = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
        if url:
            text = f"[cha-bagan-ops] {kind}: {payload.get('incident', '')} {payload.get('stop_reason', '')}"
            try:
                req = urllib.request.Request(url, data=json.dumps({"text": text, "content": text}).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
                urllib.request.urlopen(req, timeout=3).read()
            except Exception:  # noqa: BLE001
                pass

    def recent(self, n: int = 20) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()[-n:]
        return [json.loads(l) for l in lines if l.strip()]
