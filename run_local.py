"""Start the whole platform locally, the R17 way (no Docker needed):

    load balancer :8080  ->  API instance api-1 :8001
                         ->  API instance api-2 :8002
    workers worker-1, worker-2 (separate processes, share one outbox safely)
    web UI :5173 (talks to the balancer)

    python run_local.py            # everything
    python run_local.py --no-ui    # backend only

nginx is used as the balancer if it is on PATH (config written to data/nginx.conf);
otherwise tools/lb.py (stdlib) does the same job. Ctrl+C stops everything.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
PROCS: list[tuple[str, subprocess.Popen]] = []


def start(name: str, cmd: list[str], env: dict | None = None, cwd: Path = ROOT, shell: bool = False):
    e = {**os.environ, **(env or {})}
    p = subprocess.Popen(cmd if not shell else " ".join(cmd), cwd=cwd, env=e, shell=shell)
    PROCS.append((name, p))
    print(f"  started {name:8s} pid {p.pid}", flush=True)
    return p


def nginx_conf(data: Path) -> Path:
    data.mkdir(parents=True, exist_ok=True)
    (data / "logs").mkdir(exist_ok=True)
    conf = data / "nginx.conf"
    conf.write_text("""worker_processes 1;
events { worker_connections 256; }
http {
  upstream platform {
    server 127.0.0.1:8001 max_fails=1 fail_timeout=5s;
    server 127.0.0.1:8002 max_fails=1 fail_timeout=5s;
  }
  server {
    listen 8080;
    location / {
      proxy_pass http://platform;
      proxy_next_upstream error timeout http_502 http_503;
      proxy_connect_timeout 1s;
      add_header X-Balancer nginx;
    }
  }
}
""")
    return conf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ui", action="store_true")
    ap.add_argument("--workers", type=int, default=2, help="number of separate worker processes (default 2)")
    a = ap.parse_args()
    data = ROOT / "data"
    common = {"WORKER_MODE": "external", "ALLOW_CHAOS": "1", "DATA_DIR": str(data), "PYTHONUNBUFFERED": "1"}
    print("CHA-BAGAN OPS AI - local run (R17)")
    for i, port in ((1, 8001), (2, 8002)):
        start(f"api-{i}", [PY, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", str(port)],
              {**common, "INSTANCE_NAME": f"api-{i}"})
    time.sleep(2.5)
    for w in range(1, a.workers + 1):
        start(f"worker-{w}", [PY, "-m", "worker.run"], {**common, "WORKER_NAME": f"worker-{w}"})
    if shutil.which("nginx"):
        conf = nginx_conf(data)
        start("nginx", ["nginx", "-p", str(data), "-c", str(conf), "-g", "daemon off;"])
    else:
        start("lb", [PY, str(ROOT / "tools" / "lb.py"), "--listen", "8080", "--backends", "127.0.0.1:8001,127.0.0.1:8002"])
    if not a.no_ui:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        start("ui", [npm, "run", "dev"], {"API_URL": "http://127.0.0.1:8080"}, cwd=ROOT / "ui")
    print("\n  UI:        http://localhost:5173")
    print("  Balancer:  http://localhost:8080/health   (status: http://localhost:8080/lb/status)")
    print("  API docs:  http://localhost:8001/docs\n  Ctrl+C stops everything.\n", flush=True)
    try:
        while True:
            time.sleep(2)
            for idx, (name, p) in enumerate(list(PROCS)):
                if p.poll() is not None and not getattr(p, "_reported", False):
                    p._reported = True
                    p._died = time.time()
                    print(f"  [{name}] exited with {p.returncode}; the balancer routes around it."
                          + (" Supervisor restarts it in 20 s." if name.startswith("api") else ""), flush=True)
                if name.startswith("api") and p.poll() is not None and time.time() - getattr(p, "_died", time.time()) > 20:
                    port = "8001" if name == "api-1" else "8002"
                    PROCS.pop(idx)
                    start(name, [PY, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", port],
                          {**common, "INSTANCE_NAME": name})
                    break
    except KeyboardInterrupt:
        pass
    finally:
        for name, p in PROCS:
            if p.poll() is None:
                p.terminate()
        print("stopped.")


if __name__ == "__main__":
    main()
