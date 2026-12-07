#!/usr/bin/env python3
"""Minimal Systemcore package payload: JSON + HTML status on X-Port."""
import json, os, socket, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 9010
START = time.time()

def status():
    with open("/proc/loadavg") as f:
        load = f.read().split()[:3]
    with open("/proc/uptime") as f:
        uptime = float(f.read().split()[0])
    return {
        "package": "frc302-hello",
        "host": socket.gethostname(),
        "user": os.getenv("USER") or os.getuid(),
        "service_uptime_s": round(time.time() - START, 1),
        "system_uptime_s": round(uptime, 1),
        "loadavg": load,
    }

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/status":
            body, ctype = json.dumps(status(), indent=2).encode(), "application/json"
        elif self.path == "/":
            s = status()
            rows = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in s.items())
            body = (f"<!doctype html><title>FRC 302 test</title>"
                    f"<body style='font-family:sans-serif;background:#111;color:#eee'>"
                    f"<h1>Team 302 package is running</h1><table>{rows}</table>").encode()
            ctype = "text/html"
        else:
            self.send_error(404); return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):  # keep journal quiet
        pass

ThreadingHTTPServer(("", PORT), H).serve_forever()
