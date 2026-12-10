#!/usr/bin/env python3
"""Read-only status page for frc302-pi5-vcan: CAN buses, boot-loop guard, safe mode.

GET /            HTML page (refreshes every 5 s)
GET /api/status  JSON
Changes nothing: clearing safe mode is 'sudo vcan.sh clear-safe-mode' then reboot.
"""
import html
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = os.environ.get("STATUS_CONF", "/etc/frc302-pi5-vcan-status.json")
VCAN = os.environ.get("VCAN_SH", "/usr/local/bin/frc302-pi5-vcan/vcan.sh")
STATE = os.environ.get("VCAN_STATE", "/var/lib/frc302-pi5-vcan")


def load_conf():
    cfg = {"port": 9050, "bind": ""}
    try:
        with open(CONF) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


def status():
    try:
        out = subprocess.run([VCAN, "status"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError) as e:
        out = f"vcan.sh status failed: {e}\n"
    lines = out.splitlines()
    return {
        "safe_mode": any(l.startswith("safe mode: ON") for l in lines),
        "status": lines,
        "boots": read(os.path.join(STATE, "boots.log")).splitlines()[-10:],
    }


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="5">
<title>Pi 5 vcan</title><style>
body{{font:15px system-ui,sans-serif;margin:24px;background:#111;color:#ddd}}
pre{{background:#1b1b1b;padding:12px;border-radius:6px;overflow:auto}}
.b{{padding:10px 14px;border-radius:6px;margin:12px 0;font-weight:600}}
.ok{{background:#16351f;color:#8f8}} .bad{{background:#4a1515;color:#f99}}
code{{color:#fc6}}</style></head><body>
<h2>FRC 302 Pi 5 virtual CAN</h2>
<div class="b {cls}">{banner}</div>
<pre>{status}</pre>
<h3>Recent boots</h3><pre>{boots}</pre>
<p>Safe mode turns on after repeated watchdog resets (each before 5 min uptime) and stays on.
To clear it: <code>sudo /usr/local/bin/frc302-pi5-vcan/vcan.sh clear-safe-mode</code>, then reboot.
Settings: <code>/etc/frc302-pi5-vcan.conf</code>.</p>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        s = status()
        if self.path.startswith("/api/status"):
            body, ctype = json.dumps(s).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            banner = ("SAFE MODE: boot loop detected, only vcans are created" if s["safe_mode"]
                      else "Normal")
            body = PAGE.format(
                cls="bad" if s["safe_mode"] else "ok",
                banner=html.escape(banner),
                status=html.escape("\n".join(s["status"])),
                boots=html.escape("\n".join(s["boots"]) or "(none yet)"),
            ).encode()
            ctype = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    cfg = load_conf()
    ThreadingHTTPServer((cfg["bind"], int(cfg["port"])), Handler).serve_forever()


if __name__ == "__main__":
    main()
