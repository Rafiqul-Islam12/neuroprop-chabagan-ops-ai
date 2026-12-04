"""A small local load balancer (stdlib) for R17 when nginx is not installed.

Round-robin over healthy backends; active health checks hit /ready every 2 s and
a backend is removed after one failed check, so a killed instance stops getting
traffic within the interval. Every request is retried once on another backend
if the connection fails (idempotency keys make the replay safe). /lb/status
shows the pool. nginx is used instead when run_local.py finds it.

    python tools/lb.py --listen 8080 --backends 127.0.0.1:8001,127.0.0.1:8002
"""
from __future__ import annotations

import argparse
import http.client
import itertools
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POOL: dict[str, dict] = {}
_rr = itertools.count()
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization"}


def check_loop(interval: float):
    while True:
        for b, st in POOL.items():
            h, p = b.split(":")
            try:
                c = http.client.HTTPConnection(h, int(p), timeout=1.5)
                c.request("GET", "/ready")
                r = c.getresponse()
                body = r.read()
                ok = r.status == 200 and json.loads(body or b"{}").get("ready", True)
            except Exception as exc:  # noqa: BLE001
                ok, st["last_error"] = False, str(exc)[:80]
            if st["healthy"] != ok:
                st["changes"].append({"at": time.strftime("%H:%M:%S"), "healthy": ok})
                print(f"[lb] {b} {'UP' if ok else 'DOWN'}", flush=True)
            st["healthy"], st["checked"] = ok, time.time()
        time.sleep(interval)


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _forward(self):
        if self.path == "/lb/status":
            body = json.dumps({"backends": POOL, "algorithm": "round-robin, active /ready checks every 2 s"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        n = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(n) if n else None
        healthy = [b for b, s in POOL.items() if s["healthy"]] or list(POOL)
        start = next(_rr)
        for k in range(min(2, len(healthy))):
            b = healthy[(start + k) % len(healthy)]
            h, p = b.split(":")
            try:
                c = http.client.HTTPConnection(h, int(p), timeout=60)
                hdrs = {k2: v for k2, v in self.headers.items() if k2.lower() not in HOP}
                c.request(self.command, self.path, body=data, headers=hdrs)
                r = c.getresponse()
                body = r.read()
                self.send_response(r.status)
                for k2, v in r.getheaders():
                    if k2.lower() not in HOP and k2.lower() != "content-length":
                        self.send_header(k2, v)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Balancer", "neuroprop-lb")
                self.end_headers()
                self.wfile.write(body)
                POOL[b]["served"] += 1
                return
            except Exception as exc:  # noqa: BLE001
                POOL[b]["healthy"] = False
                POOL[b]["last_error"] = str(exc)[:80]
        self.send_response(503)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _forward


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=8080)
    ap.add_argument("--backends", default="127.0.0.1:8001,127.0.0.1:8002")
    ap.add_argument("--interval", type=float, default=2.0)
    a = ap.parse_args()
    for b in a.backends.split(","):
        POOL[b] = {"healthy": True, "served": 0, "checked": 0, "last_error": "", "changes": []}
    threading.Thread(target=check_loop, args=(a.interval,), daemon=True).start()
    print(f"[lb] listening on :{a.listen} -> {a.backends}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.listen), Proxy).serve_forever()


if __name__ == "__main__":
    main()
