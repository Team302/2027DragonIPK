#!/usr/bin/env python3
"""Shutdown/reboot page for Systemcore. Stdlib only; runs as root to call systemctl."""
import hmac, ipaddress, json, os, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

CONFIG = sys.argv[1] if len(sys.argv) > 1 else "/etc/frc302-power.json"
cfg = {"port": 9040, "bind": "", "pin": "", "www": "/usr/share/frc302-power/www",
       "systemctl": "/bin/systemctl"}
if os.path.exists(CONFIG):
    with open(CONFIG) as f:
        cfg.update(json.load(f))
PIN = str(cfg["pin"])
ACTIONS = {"/api/shutdown": "poweroff", "/api/reboot": "reboot"}
lock = threading.Lock()
pin_lock = threading.Lock()
pending = None

def host_ok(netloc):
    """Only IP addresses and local names, so a public site can't reach us by DNS rebinding."""
    try:
        name = (urlsplit("//" + netloc).hostname or "").lower()
        if name == "localhost" or name.endswith(".local"):
            return True
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False

def pin_ok(given):
    if not PIN:
        return True
    with pin_lock:  # one guess at a time; wrong ones cost a second
        if hmac.compare_digest(str(given).encode(), PIN.encode()):
            return True
        time.sleep(1)
        return False

def run(verb):
    global pending
    time.sleep(0.5)  # let the HTTP reply get out first
    try:
        # systemd stops every service, syncs and unmounts before power-off
        failed = subprocess.run([cfg["systemctl"], verb], timeout=30).returncode != 0
    except (OSError, subprocess.SubprocessError) as e:
        print(f"{verb}: {e}", flush=True)
        failed = True
    if failed:
        print(f"{verb} failed", flush=True)
        with lock:
            pending = None

class H(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # no framing: another site must not be able to trick someone into pressing the button
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if not host_ok(self.headers.get("Host", "")):
            return self.reply(403, {"error": "bad host"})
        if path == "/api/status":
            return self.reply(200, {"pending": pending, "pin_required": bool(PIN)})
        if path == "/":
            with open(os.path.join(cfg["www"], "index.html"), "rb") as f:
                return self.reply(200, f.read(), "text/html; charset=utf-8")
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        global pending
        verb = ACTIONS.get(urlsplit(self.path).path)
        host, origin = self.headers.get("Host", ""), self.headers.get("Origin")
        if not verb:
            return self.reply(404, {"error": "not found"})
        # The custom header can't be sent cross-site without a CORS preflight, which we never allow
        if (not host_ok(host) or (origin and urlsplit(origin).netloc != host)
                or self.headers.get("X-FRC302-Power") != "1"):
            return self.reply(403, {"error": "request refused"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 <= n <= 1024:
                raise ValueError
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "bad request"})
        if not pin_ok(data.get("pin", "")):
            return self.reply(401, {"error": "wrong PIN"})
        with lock:
            if pending:
                return self.reply(409, {"error": pending + " already in progress"})
            pending = verb
        print(f"{verb} requested by {self.client_address[0]}", flush=True)
        threading.Thread(target=run, args=(verb,)).start()
        self.reply(202, {"pending": verb})

    def log_message(self, *a):  # keep journal quiet
        pass

if __name__ == "__main__":
    ThreadingHTTPServer((cfg["bind"], cfg["port"]), H).serve_forever()
