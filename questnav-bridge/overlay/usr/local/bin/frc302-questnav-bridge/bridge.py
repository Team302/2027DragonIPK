#!/usr/bin/env python3
"""QuestNav -> plain NetworkTables bridge.

Subscribes to QuestNav's protobuf topics (<source_table>/frameData, /deviceData, /version),
decodes them, and republishes the values chosen in the config as doubles/ints/booleans/strings
under <output_table>. Status page + JSON on ui_port.
"""
import html, json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nt4, pb

CONFIG = sys.argv[1] if len(sys.argv) > 1 else "/etc/frc302-questnav-bridge.json"
CAST = {
    "double": float, "int": int, "boolean": bool,
    "double[]": lambda v: [float(x) for x in v],
}

cfg = json.load(open(CONFIG))
SRC = cfg.get("source_table", "/QuestNav").rstrip("/")
OUT = cfg.get("output_table", "/QuestNavBridge").rstrip("/")
STALE_MS = cfg.get("stale_after_ms", 250)
ONLY_TRACKING = cfg.get("only_when_tracking", True)
PUBLISH_PERIOD = 1.0 / cfg.get("publish_hz", 50)

lock = threading.Lock()
sources = {"version": "unknown"}
published = {}                      # topic -> last value sent
stats = {"frames": 0, "decode_errors": 0, "last_error": "", "connected": False,
         "last_frame_mono": None, "fps": 0.0, "started": time.time()}

def on_value(name, val, _ts):
    try:
        if name == SRC + "/frameData":
            d = pb.frame_data(val)
            with lock:
                sources.update(d)
                stats["frames"] += 1
                stats["last_frame_mono"] = time.monotonic()
        elif name == SRC + "/deviceData":
            d = pb.device_data(val)
            with lock:
                sources.update(d)
        elif name == SRC + "/version":
            with lock:
                sources["version"] = str(val)
    except Exception as e:  # bad payload must not kill the bridge
        with lock:
            stats["decode_errors"] += 1
            stats["last_error"] = f"{name}: {e!r}"

def bridge_sources():
    """Derived values, computed under lock."""
    lf = stats["last_frame_mono"]
    age = (time.monotonic() - lf) * 1000 if lf else -1.0
    if lf is None:
        status = "no_data"
    elif age > STALE_MS:
        status = "stale"
    else:
        status = "tracking" if sources.get("frame.is_tracking") else "not_tracking"
    return {"bridge.frame_age_ms": age, "bridge.fps": stats["fps"], "bridge.status": status}

def compute_outputs():
    """{topic: value} for every configured output whose source has a value right now."""
    with lock:
        s = dict(sources); s.update(bridge_sources())
    hold_pose = ONLY_TRACKING and s["bridge.status"] != "tracking"
    out = {}
    for o in cfg["outputs"]:
        src, ty = o["source"], o.get("type", "double")
        if src not in s:
            continue
        # filter: freeze pose outputs (keep last good value) while not tracking or stale
        if hold_pose and src.startswith("frame.") and src != "frame.is_tracking":
            continue
        v = s[src]
        if ty == "string":
            v = o.get("format", "{}").format(v)
        else:
            v = CAST[ty](v)
        out[OUT + "/" + o["topic"]] = v
    return out

def run_bridge():
    client = nt4.NT4Client(cfg.get("nt_server", "127.0.0.1"), cfg.get("nt_port", 5810),
                           cfg.get("client_name", "frc302-questnav-bridge"), on_value)
    client.subscribe([SRC + "/frameData"], periodic=cfg.get("frame_period_s", 0.02))
    client.subscribe([SRC + "/deviceData", SRC + "/version"])
    for o in cfg["outputs"]:
        client.publish(OUT + "/" + o["topic"], o.get("type", "double"))
    backoff, last_pub, fps_t, fps_n = 0.5, 0.0, time.monotonic(), 0
    while True:
        try:
            client.connect()
            with lock:
                stats["connected"], stats["last_error"] = True, ""
                published.clear()  # resend everything after a reconnect
            backoff = 0.5
            while True:
                client.poll(0.01)
                now = time.monotonic()
                if now - fps_t >= 1.0:
                    with lock:
                        stats["fps"] = round((stats["frames"] - fps_n) / (now - fps_t), 1)
                        fps_n, fps_t = stats["frames"], now
                if now - last_pub >= PUBLISH_PERIOD:
                    last_pub = now
                    changed = {k: v for k, v in compute_outputs().items() if published.get(k) != v}
                    client.set_many(changed)
                    with lock:
                        published.update(changed)
        except (OSError, ConnectionError, ValueError) as e:
            client.disconnect()
            with lock:
                stats["connected"], stats["last_error"] = False, repr(e)
            time.sleep(backoff)
            backoff = min(backoff * 2, 5.0)

def status_json():
    with lock:
        s = dict(sources); s.update(bridge_sources())
        st = {k: v for k, v in stats.items() if k != "last_frame_mono"}
        return {"config": CONFIG, "stats": st, "sources": s, "published": dict(published)}

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/status":
            body, ctype = json.dumps(status_json(), indent=2).encode(), "application/json"
        elif self.path == "/":
            j = status_json()
            def rows(d):
                return "".join(f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
                               for k, v in d.items())
            body = ("<!doctype html><meta charset=utf-8><meta http-equiv=refresh content=1>"
                    "<title>QuestNav bridge</title><body style='font-family:sans-serif;background:#111;color:#eee'>"
                    "<style>td{padding:2px 12px}h2{margin-top:1.2em}</style>"
                    f"<h1>QuestNav bridge</h1><table>{rows(j['stats'])}</table>"
                    f"<h2>Published ({html.escape(OUT)})</h2><table>{rows(j['published'])}</table>"
                    f"<h2>All sources</h2><table>{rows(j['sources'])}</table>").encode()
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

if __name__ == "__main__":
    threading.Thread(target=run_bridge, daemon=True).start()
    ThreadingHTTPServer(("", cfg.get("ui_port", 9011)), H).serve_forever()
