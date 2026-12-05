"""Worker: drains the transactional outbox and applies each action exactly once.

By default the API drains the outbox itself right after an action is accepted
(WORKER_MODE=inline). For a separate worker (R17), start the API with
WORKER_MODE=external and run:   python -m worker.run
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from app.runtime import get_runtime


def main() -> int:
    name = os.environ.get("WORKER_NAME", "worker-1")
    rt = get_runtime()
    print(f"[{name}] draining the outbox (Ctrl+C to stop)", flush=True)
    data = Path(os.environ.get("DATA_DIR", "data"))
    data.mkdir(parents=True, exist_ok=True)
    hb, paused = data / f"{name}.heartbeat", data / "worker.paused"
    try:
        while True:
            if paused.exists():          # chaos: worker stopped; the API stays up, work waits in the outbox
                time.sleep(1.0)
                continue
            hb.write_text(str(time.time()))      # dead-man's switch
            n = rt.remediation.drain(name)
            rt.remediation.tick()
            if n:
                print(f"[{name}] applied {n} action(s)", flush=True)
            time.sleep(1.0)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
