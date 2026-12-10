#!/usr/bin/env python3
"""Shutdown/reboot page for Systemcore. Stdlib only; runs as root to call systemctl.

Also keeps a record of how each boot ended, in state_dir (/var/lib/frc302-power):
  requested.json  written (and synced) when someone presses a button here
  stopped.json    written by 'power.py --mark-stopped', the ExecStop of frc302-power-marker.service,
                  which stops late in shutdown, after normal services
  last.json       on the next boot, both of those plus the previous boot's last log line, combined
                  into one verdict (finished cleanly / did not finish / power cut ...)
  shutdowns.log   one line per boot with that verdict (last 50)
"""
import hmac, ipaddress, json, os, re, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
CONFIG = ARGS[0] if ARGS else "/etc/frc302-power.json"
cfg = {"port": 9040, "bind": "", "pin": "", "www": "/usr/share/frc302-power/www",
       "systemctl": "/bin/systemctl", "journalctl": "/bin/journalctl",
       "state_dir": "/var/lib/frc302-power",
       "boot_id_file": "/proc/sys/kernel/random/boot_id", "uptime_file": "/proc/uptime",
       # Pi bootloader's copy of the reset-status register: bit 0x20 = hardware watchdog reset
       "rsts_file": "/proc/device-tree/chosen/bootloader/rsts"}
if os.path.exists(CONFIG):
    with open(CONFIG) as f:
        cfg.update(json.load(f))
PIN = str(cfg["pin"])
ACTIONS = {"/api/shutdown": "poweroff", "/api/reboot": "reboot"}
NAMES = {"poweroff": "Shutdown", "reboot": "Reboot"}
lock = threading.Lock()
pin_lock = threading.Lock()
pending = None
last_shutdown = None   # filled in by summarize_previous_boot() at startup

# ---- shutdown record -----------------------------------------------------------------------

def state(name):
    return os.path.join(cfg["state_dir"], name)

def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None

def boot_id():
    return read_text(cfg["boot_id_file"]) or "unknown"

def uptime():
    try:
        return float(read_text(cfg["uptime_file"]).split()[0])
    except (AttributeError, ValueError, IndexError):
        return None

def read_json(name):
    try:
        with open(state(name)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None

def write_json(name, data):
    """Write, fsync, rename, fsync dir: survives a power cut a second later."""
    os.makedirs(cfg["state_dir"], exist_ok=True)
    tmp = state(name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, state(name))
    d = os.open(cfg["state_dir"], os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)

def remove(name):
    try:
        os.remove(state(name))
    except OSError:
        pass

def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")

def reset_reason():
    try:
        with open(cfg["rsts_file"], "rb") as f:
            v = int.from_bytes(f.read()[:4], "big")
    except (OSError, ValueError):
        return None
    if v & 0x20:
        return "watchdog"
    if v & 0x1000:
        return "power-on"
    return f"0x{v:x}"

def last_log_line(prev_id):
    """(uptime, text) of the previous boot's last journal entry, or (None, None)."""
    try:
        out = subprocess.run([cfg["journalctl"], "-b", prev_id, "-n", "1", "-o", "short-monotonic",
                              "--no-pager", "-q"], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    lines = [l for l in out.splitlines() if l.strip()]
    if not lines:
        return None, None
    m = re.match(r"\[\s*([0-9.]+)\]\s+\S+\s+(.*)", lines[-1])
    if not m:
        return None, lines[-1][:300]
    return float(m.group(1)), m.group(2)[:300]

def verdict(req, stop, log_up, log_msg, reset):
    if req:
        what = f"{NAMES.get(req.get('action'), req.get('action'))} from this page ({req.get('from')}) at {req.get('time')}"
        if stop:
            took = stop["uptime"] - req["uptime"]
            text = f"{what}: finished cleanly (services stopped {took:.0f} s after the request)"
            if log_up is not None and log_up - stop["uptime"] > 20:
                text += (f", but the last log line came {log_up - stop['uptime']:.0f} s later,"
                         f" so the very end may have hung: {log_msg}")
            return ("ok" if "hung" not in text else "warn"), text
        if log_up is not None:
            return "bad", (f"{what}: did NOT finish (hung, or power was cut first). Last log line"
                           f" {log_up - req['uptime']:.0f} s after the request: {log_msg}")
        return "bad", f"{what}: did NOT finish (hung, or power was cut first)"
    if stop:
        return "ok", "clean shutdown or reboot, not from this page (ssh, the Systemcore web UI, ...)"
    why = "hardware watchdog reset (the system froze)" if reset == "watchdog" else "power cut, crash or freeze"
    tail = f". Last log line: {log_msg}" if log_msg else ""
    return ("bad" if reset == "watchdog" else "warn"), f"no clean shutdown: {why}{tail}"

def summarize_previous_boot():
    """Once per boot: work out how the previous boot ended."""
    global last_shutdown
    cur, prev = boot_id(), read_text(state("boot-id"))
    if prev == cur:   # this service restarted within the same boot
        last_shutdown = read_json("last.json")
        return
    try:
        os.makedirs(cfg["state_dir"], exist_ok=True)
        with open(state("boot-id"), "w") as f:
            f.write(cur)
    except OSError as e:
        print(f"shutdown record: {e}", flush=True)
        return
    if not prev:      # first run after install: nothing to compare
        return
    req, stop = read_json("requested.json"), read_json("stopped.json")
    req = req if req and req.get("boot_id") == prev and isinstance(req.get("uptime"), (int, float)) else None
    stop = stop if stop and stop.get("boot_id") == prev and isinstance(stop.get("uptime"), (int, float)) else None
    log_up, log_msg = last_log_line(prev)
    reset = reset_reason()
    level, text = verdict(req, stop, log_up, log_msg, reset)
    last_shutdown = {"boot_id": prev, "level": level, "text": text, "requested": req,
                     "services_stopped": bool(stop), "last_log": log_msg, "reset_reason": reset,
                     "noted_at": now_text()}
    try:
        write_json("last.json", last_shutdown)
        with open(state("shutdowns.log"), "a") as f:
            f.write(f"{now_text()} boot={prev[:8]} {text}\n")
        with open(state("shutdowns.log")) as f:
            keep = f.readlines()[-50:]
        with open(state("shutdowns.log"), "w") as f:
            f.writelines(keep)
        remove("requested.json")
        remove("stopped.json")
    except OSError as e:
        print(f"shutdown record: {e}", flush=True)
    print(f"previous boot: {text}", flush=True)

def mark_stopped():
    """ExecStop of frc302-power-marker.service: shutdown got past stopping normal services."""
    write_json("stopped.json", {"boot_id": boot_id(), "uptime": uptime(), "time": now_text()})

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
        remove("requested.json")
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
            return self.reply(200, {"pending": pending, "pin_required": bool(PIN),
                                    "last_shutdown": last_shutdown})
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
        try:   # synced before anything stops, so the record survives even a hung shutdown
            write_json("requested.json", {"action": verb, "from": self.client_address[0],
                                          "time": now_text(), "uptime": uptime(), "boot_id": boot_id()})
        except OSError as e:
            print(f"shutdown record: {e}", flush=True)
        threading.Thread(target=run, args=(verb,)).start()
        self.reply(202, {"pending": verb})

    def log_message(self, *a):  # keep journal quiet
        pass

if __name__ == "__main__":
    if "--mark-stopped" in sys.argv:
        mark_stopped()
        sys.exit(0)
    # reading the previous boot's journal can take a while on an SD card; don't hold up the page
    threading.Thread(target=summarize_previous_boot, daemon=True).start()
    ThreadingHTTPServer((cfg["bind"], cfg["port"]), H).serve_forever()
