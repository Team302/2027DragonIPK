"""Minimal NetworkTables 4 client: stdlib only (socket + json + hand-rolled WebSocket/MessagePack).

Spec: https://github.com/wpilibsuite/allwpilib/blob/main/ntcore/doc/networktables4.adoc
Only what the bridge needs: subscribe, publish, set, time sync, keepalive.
"""
import base64, json, os, socket, struct, time

PROTOCOLS = "v4.1.networktables.first.wpi.edu, networktables.first.wpi.edu"
TYPE_IDS = {"boolean": 0, "double": 1, "int": 2, "float": 3, "string": 4,
            "boolean[]": 16, "double[]": 17, "int[]": 18, "float[]": 19, "string[]": 20}

# ---- MessagePack (subset NT4 uses) ----

def mp_pack(v, out):
    if v is None:
        out += b"\xc0"
    elif v is True:
        out += b"\xc3"
    elif v is False:
        out += b"\xc2"
    elif isinstance(v, int):
        if 0 <= v < 0x80:
            out.append(v)
        elif -32 <= v < 0:
            out += struct.pack("b", v)
        elif v >= 0:
            out += b"\xcf" + struct.pack(">Q", v)
        else:
            out += b"\xd3" + struct.pack(">q", v)
    elif isinstance(v, float):
        out += b"\xcb" + struct.pack(">d", v)
    elif isinstance(v, str):
        s = v.encode()
        out += (bytes([0xA0 | len(s)]) if len(s) < 32 else b"\xdb" + struct.pack(">I", len(s))) + s
    elif isinstance(v, (bytes, bytearray)):
        out += b"\xc6" + struct.pack(">I", len(v)) + v
    elif isinstance(v, (list, tuple)):
        out += bytes([0x90 | len(v)]) if len(v) < 16 else b"\xdd" + struct.pack(">I", len(v))
        for x in v:
            mp_pack(x, out)
    else:
        raise TypeError(type(v))
    return out

def mp_unpack(b, i=0):
    c = b[i]; i += 1
    if c < 0x80: return c, i
    if c >= 0xE0: return c - 0x100, i
    if 0xA0 <= c <= 0xBF: n = c & 0x1F; return b[i:i + n].decode(errors="replace"), i + n
    if 0x90 <= c <= 0x9F: return _arr(b, i, c & 0x0F)
    if 0x80 <= c <= 0x8F: return _map(b, i, c & 0x0F)
    if c == 0xC0: return None, i
    if c == 0xC2: return False, i
    if c == 0xC3: return True, i
    fmt = {0xCC: ">B", 0xCD: ">H", 0xCE: ">I", 0xCF: ">Q", 0xD0: ">b", 0xD1: ">h",
           0xD2: ">i", 0xD3: ">q", 0xCA: ">f", 0xCB: ">d"}.get(c)
    if fmt:
        sz = struct.calcsize(fmt)
        return struct.unpack(fmt, b[i:i + sz])[0], i + sz
    lens = {0xC4: ">B", 0xC5: ">H", 0xC6: ">I", 0xD9: ">B", 0xDA: ">H", 0xDB: ">I",
            0xDC: ">H", 0xDD: ">I", 0xDE: ">H", 0xDF: ">I"}
    if c in lens:
        sz = struct.calcsize(lens[c])
        n = struct.unpack(lens[c], b[i:i + sz])[0]; i += sz
        if c <= 0xC6: return bytes(b[i:i + n]), i + n
        if c <= 0xDB: return b[i:i + n].decode(errors="replace"), i + n
        if c <= 0xDD: return _arr(b, i, n)
        return _map(b, i, n)
    raise ValueError(f"msgpack byte 0x{c:02x}")

def _arr(b, i, n):
    out = []
    for _ in range(n):
        v, i = mp_unpack(b, i); out.append(v)
    return out, i

def _map(b, i, n):
    out = {}
    for _ in range(n):
        k, i = mp_unpack(b, i); v, i = mp_unpack(b, i); out[k] = v
    return out, i

# ---- WebSocket client ----

class WebSocket:
    def __init__(self, host, port, path, timeout=2.0):
        self.timeout = timeout
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           f"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: {PROTOCOLS}\r\n\r\n").encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed during handshake")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.split(b"\r\n")[0].decode(errors="replace"))
        self.frag_op, self.frag = None, b""

    def send(self, op, payload):
        hdr = bytearray([0x80 | op])
        n = len(payload)
        if n < 126: hdr.append(0x80 | n)
        elif n < 65536: hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else: hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        body = bytes(p ^ mask[i & 3] for i, p in enumerate(payload))
        self.sock.sendall(bytes(hdr) + body)

    def _need(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("server closed")
            self.buf += chunk

    def recv(self):
        """Return (opcode, payload) for a complete message, or None on timeout."""
        while True:
            try:
                self._need(2)
            except socket.timeout:
                return None
            self.sock.settimeout(2.0)  # once a frame has started, read it whole
            try:
                b0, b1 = self.buf[0], self.buf[1]
                n, off = b1 & 0x7F, 2
                if n == 126:
                    self._need(4); n, off = struct.unpack(">H", self.buf[2:4])[0], 4
                elif n == 127:
                    self._need(10); n, off = struct.unpack(">Q", self.buf[2:10])[0], 10
                self._need(off + n)
            finally:
                self.sock.settimeout(self.timeout)
            payload, self.buf = self.buf[off:off + n], self.buf[off + n:]
            op, fin = b0 & 0x0F, b0 & 0x80
            if op == 0:  # continuation
                self.frag += payload
                if fin:
                    op, payload, self.frag_op, self.frag = self.frag_op, self.frag, None, b""
                    return op, payload
                continue
            if op in (1, 2) and not fin:
                self.frag_op, self.frag = op, payload
                continue
            return op, payload

    def settimeout(self, t):
        self.timeout = t
        self.sock.settimeout(t)

    def close(self):
        try:
            self.send(8, b"")
        except OSError:
            pass
        self.sock.close()

# ---- NT4 client ----

class NT4Client:
    """Call connect(), then poll() in a loop; on_value(name, value, server_time_us) fires per update.
    Subscriptions and publishers are re-sent automatically after a reconnect."""

    def __init__(self, host, port=5810, name="python-nt4", on_value=None):
        self.host, self.port, self.name, self.on_value = host, port, name, on_value
        self.ws = None
        self.subs = []          # (topics, options)
        self.pubs = {}          # name -> (pubuid, type)
        self.topics = {}        # server topic id -> (name, type)
        self.offset_us = None   # server time - local monotonic time
        self.last_rx = self.last_ping = self.last_sync = 0.0

    @staticmethod
    def now_us():
        return int(time.monotonic() * 1e6)

    def server_time_us(self):
        return self.now_us() + (self.offset_us or 0)

    @property
    def connected(self):
        return self.ws is not None

    def connect(self):
        self.ws = WebSocket(self.host, self.port, f"/nt/{self.name}")
        self.ws.settimeout(0.05)
        self.topics.clear()
        self.offset_us = None
        self.last_rx = time.monotonic()
        self._sync()
        msgs = [{"method": "subscribe", "params": {"topics": t, "subuid": i + 1, "options": o}}
                for i, (t, o) in enumerate(self.subs)]
        msgs += [{"method": "publish", "params": {"name": n, "pubuid": u, "type": ty, "properties": {}}}
                 for n, (u, ty) in self.pubs.items()]
        if msgs:
            self.ws.send(1, json.dumps(msgs).encode())

    def disconnect(self):
        if self.ws:
            self.ws.close()
        self.ws = None

    def subscribe(self, topics, **options):
        self.subs.append((list(topics), options))
        if self.ws:
            self.ws.send(1, json.dumps([{"method": "subscribe", "params": {
                "topics": list(topics), "subuid": len(self.subs), "options": options}}]).encode())

    def publish(self, name, type_):
        if name in self.pubs:
            return
        self.pubs[name] = (len(self.pubs) + 1, type_)
        if self.ws:
            self.ws.send(1, json.dumps([{"method": "publish", "params": {
                "name": name, "pubuid": self.pubs[name][0], "type": type_, "properties": {}}}]).encode())

    def set_many(self, values):
        """values: {topic_name: value}; topics must be published first. Sent as one binary frame."""
        if not self.ws or not values:
            return
        out, ts = bytearray(), self.server_time_us()
        for name, v in values.items():
            uid, ty = self.pubs[name]
            mp_pack([uid, ts, TYPE_IDS[ty], v], out)
        self.ws.send(2, bytes(out))

    def _sync(self):
        self.ws.send(2, bytes(mp_pack([-1, 0, TYPE_IDS["int"], self.now_us()], bytearray())))
        self.last_sync = time.monotonic()

    def poll(self, duration=0.05):
        """Process incoming messages for about `duration` seconds. Raises ConnectionError on loss."""
        end = time.monotonic() + duration
        while True:
            msg = self.ws.recv()
            now = time.monotonic()
            if msg:
                self.last_rx = now
                self._handle(*msg)
            if now - self.last_ping > 0.5:
                self.ws.send(9, b""); self.last_ping = now
            if now - self.last_sync > (1.0 if self.offset_us is None else 10.0):
                self._sync()
            if now - self.last_rx > 3.0:
                raise ConnectionError("no data from server for 3 s")
            if now >= end:
                return

    def _handle(self, op, payload):
        if op == 1:
            for m in json.loads(payload):
                p = m.get("params", {})
                if m.get("method") == "announce":
                    self.topics[p["id"]] = (p["name"], p["type"])
                elif m.get("method") == "unannounce":
                    self.topics.pop(p.get("id"), None)
        elif op == 2:
            i = 0
            while i < len(payload):
                (tid, ts, _type, val), i = mp_unpack(payload, i)
                if tid == -1:  # time sync reply: val is our send time
                    now = self.now_us()
                    self.offset_us = ts + (now - val) // 2 - now
                elif tid in self.topics and self.on_value:
                    self.on_value(self.topics[tid][0], val, ts)
        elif op == 9:
            self.ws.send(10, payload)
        elif op == 8:
            raise ConnectionError("server closed websocket")
