#!/usr/bin/env python3
"""Browser terminal for Systemcore: xterm.js page + WebSocket <-> PTY running /bin/login.

Stdlib only. Every session starts at a real login prompt (same accounts/passwords as ssh),
so opening the page never grants a shell by itself. Runs as root because login needs it.
"""
import base64, fcntl, hashlib, json, os, pty, select, signal, socket, struct, sys, termios, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

CONFIG = sys.argv[1] if len(sys.argv) > 1 else "/etc/frc302-terminal.json"
cfg = {"port": 9020, "bind": "", "command": ["/bin/login"], "max_sessions": 4,
       "check_origin": True, "www": "/usr/share/frc302-terminal/www"}
if os.path.exists(CONFIG):
    cfg.update(json.load(open(CONFIG)))

WWW = cfg["www"]
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/xterm.js": ("xterm.js", "application/javascript"),
          "/addon-fit.js": ("addon-fit.js", "application/javascript"),
          "/xterm.css": ("xterm.css", "text/css"),
          "/XTERM-LICENSE.txt": ("XTERM-LICENSE.txt", "text/plain; charset=utf-8")}
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
sessions = threading.BoundedSemaphore(cfg["max_sessions"])

def ws_frame(op, payload):
    n = len(payload)
    if n < 126:
        hdr = struct.pack("!BB", 0x80 | op, n)
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x80 | op, 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x80 | op, 127, n)
    return hdr + payload

class WSReader:
    """Incremental parser for (masked) client frames; feed() returns complete (op, payload) messages."""
    def __init__(self):
        self.buf, self.frag_op, self.frag = b"", None, b""

    def feed(self, data):
        self.buf += data
        out = []
        while len(self.buf) >= 2:
            b0, b1 = self.buf[0], self.buf[1]
            n, off = b1 & 0x7F, 2
            if n == 126:
                if len(self.buf) < 4: break
                n, off = struct.unpack("!H", self.buf[2:4])[0], 4
            elif n == 127:
                if len(self.buf) < 10: break
                n, off = struct.unpack("!Q", self.buf[2:10])[0], 10
            if n > 1 << 20:
                raise ValueError("frame too large")
            masked = b1 & 0x80
            end = off + (4 if masked else 0) + n
            if len(self.buf) < end: break
            payload = self.buf[end - n:end]
            if masked:
                mask = self.buf[off:off + 4]
                payload = bytes(c ^ mask[i & 3] for i, c in enumerate(payload))
            self.buf = self.buf[end:]
            op, fin = b0 & 0x0F, b0 & 0x80
            if op == 0:
                self.frag += payload
                if fin:
                    out.append((self.frag_op, self.frag)); self.frag_op, self.frag = None, b""
            elif op in (1, 2) and not fin:
                self.frag_op, self.frag = op, payload
            else:
                out.append((op, payload))
        return out

def set_winsize(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(1, rows), max(1, cols), 0, 0))

def end_child(pid):
    for sig, wait in ((signal.SIGHUP, 1.0), (signal.SIGKILL, 1.0)):
        try:
            os.killpg(pid, sig)  # child is a session leader; take its whole group
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                if os.waitpid(pid, os.WNOHANG)[0]:
                    return
            except ChildProcessError:
                return
            time.sleep(0.05)

def run_session(sock):
    pid, fd = pty.fork()
    if pid == 0:  # child: becomes session leader with the pty as controlling terminal
        env = {"TERM": "xterm-256color", "LANG": os.environ.get("LANG", "C.UTF-8"),
               "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
        try:
            os.execve(cfg["command"][0], cfg["command"], env)
        finally:
            os._exit(127)
    reader = WSReader()
    try:
        set_winsize(fd, 80, 24)
        while True:
            r, _, _ = select.select([sock, fd], [], [], 30)
            if not r:
                sock.sendall(ws_frame(9, b""))  # keepalive ping
                continue
            if fd in r:
                try:
                    data = os.read(fd, 65536)
                except OSError:  # EIO: shell/login exited
                    data = b""
                if not data:
                    break
                sock.sendall(ws_frame(2, data))
            if sock in r:
                data = sock.recv(65536)
                if not data:
                    break
                for op, payload in reader.feed(data):
                    if op == 2:
                        os.write(fd, payload)
                    elif op == 1:
                        msg = json.loads(payload)
                        if msg.get("type") == "resize":
                            set_winsize(fd, int(msg["cols"]), int(msg["rows"]))
                        elif msg.get("type") == "input":
                            os.write(fd, msg["data"].encode())
                    elif op == 9:
                        sock.sendall(ws_frame(10, payload))
                    elif op == 8:
                        return
    except (OSError, ValueError):
        pass
    finally:
        os.close(fd)
        end_child(pid)
        try:
            sock.sendall(ws_frame(8, struct.pack("!H", 1000)))
        except OSError:
            pass

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/ws":
            return self.websocket()
        if path not in STATIC:
            return self.send_error(404)
        name, ctype = STATIC[path]
        try:
            body = open(os.path.join(WWW, name), "rb").read()
        except OSError:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if "websocket" not in self.headers.get("Upgrade", "").lower() or not key:
            return self.send_error(400, "expected websocket")
        # block other websites from opening a terminal through a visitor's browser
        origin = self.headers.get("Origin")
        if cfg["check_origin"] and origin and urlsplit(origin).netloc != self.headers.get("Host"):
            return self.send_error(403, "cross-origin websocket refused")
        if not sessions.acquire(blocking=False):
            return self.send_error(503, f"all {cfg['max_sessions']} terminal sessions in use")
        try:
            accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.wfile.flush()
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            run_session(self.connection)
        finally:
            sessions.release()
            self.close_connection = True

    def log_message(self, *a):  # keep journal quiet
        pass

if __name__ == "__main__":
    ThreadingHTTPServer((cfg["bind"], cfg["port"]), H).serve_forever()
