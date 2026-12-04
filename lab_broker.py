"""lab_broker.py -- a small MQTT 3.1 / 3.1.1 broker that lives inside ProtoProbe, so the Test lab has an MQTT broker even when Mosquitto is not installed.
Listens on 127.0.0.1 only (this laptop). Supports CONNECT, PUBLISH QoS 0 / 1 / 2 (delivered to subscribers at QoS 0), retained messages, SUBSCRIBE with + and #,
UNSUBSCRIBE, PINGREQ, DISCONNECT. NOT supported (on purpose, it is a practice broker): MQTT 5, passwords / TLS, persistence, will messages, sessions."""
import socket
import threading

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def topic_matches(filt, topic):
    """MQTT topic filter match: + is one level, # is the rest (also the parent level); a topic starting with $ is not matched by a leading wildcard."""
    f, t = filt.split("/"), topic.split("/")
    if t[0].startswith("$") and f[0] in ("+", "#"):
        return False
    for i, part in enumerate(f):
        if part == "#":
            return i == len(f) - 1
        if i >= len(t):
            return False
        if part != "+" and part != t[i]:
            return False
    return len(f) == len(t)


def _varint(n):
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (128 if n else 0))
        if not n:
            return bytes(out)


def _packet(first, body=b""):
    return bytes([first]) + _varint(len(body)) + body


def _str(data, i):
    n = int.from_bytes(data[i:i + 2], "big")
    return data[i + 2:i + 2 + n].decode("utf-8", "replace"), i + 2 + n


class LabBroker:
    def __init__(self, port=1883, host="127.0.0.1"):
        if host not in LOOPBACK:
            raise ValueError("the built-in lab broker only listens on this laptop")
        self.host, self.port = host, port
        self.srv = None
        self.clients = {}                 # socket -> {"subs": set, "lock": Lock}
        self.retained = {}                # topic -> payload
        self.lock = threading.Lock()
        self.messages = 0

    # ---- lifecycle ---------------------------------------------------------------------------------------------------------
    def start(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((self.host, self.port))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        return self.port

    def running(self):
        return self.srv is not None

    def stop(self):
        srv, self.srv = self.srv, None
        if srv:
            try:
                srv.shutdown(socket.SHUT_RDWR)       # wakes the thread waiting in accept(), so the port really closes
            except OSError:
                pass
            try:
                srv.close()
            except OSError:
                pass
        with self.lock:
            socks = list(self.clients)
        for s in socks:
            try:
                s.close()
            except OSError:
                pass

    def _accept(self):
        srv = self.srv
        while srv is not None and self.srv is srv:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    # ---- one client --------------------------------------------------------------------------------------------------------
    def _read_packet(self, c):
        first = c.recv(1)
        if not first:
            return None
        mult, length = 1, 0
        for _ in range(4):
            b = c.recv(1)
            if not b:
                return None
            length += (b[0] & 127) * mult
            mult *= 128
            if not b[0] & 128:
                break
        body = b""
        while len(body) < length:
            chunk = c.recv(length - len(body))
            if not chunk:
                return None
            body += chunk
        return first[0], body

    def _send(self, c, data):
        info = self.clients.get(c)
        if info is None:
            return
        try:
            with info["lock"]:
                c.sendall(data)
        except OSError:
            pass

    def _serve(self, c):
        try:
            pkt = self._read_packet(c)
            if not pkt or pkt[0] >> 4 != 1:
                return
            proto, i = _str(pkt[1], 0)
            level = pkt[1][i] if i < len(pkt[1]) else 0
            if proto not in ("MQTT", "MQIsdp") or level not in (3, 4):
                c.sendall(_packet(0x20, bytes([0, 1])))            # refused: unacceptable protocol version (MQTT 5 clients land here)
                return
            with self.lock:
                self.clients[c] = {"subs": set(), "lock": threading.Lock()}
            self._send(c, _packet(0x20, bytes([0, 0])))
            while self.srv is not None:
                pkt = self._read_packet(c)
                if pkt is None:
                    return
                first, body = pkt
                kind = first >> 4
                if kind == 3:
                    self._on_publish(c, first, body)
                elif kind == 8:
                    self._on_subscribe(c, body)
                elif kind == 10:
                    pid = body[:2]
                    filters = []
                    j = 2
                    while j < len(body):
                        f, j = _str(body, j)
                        filters.append(f)
                    self.clients[c]["subs"].difference_update(filters)
                    self._send(c, _packet(0xB0, pid))
                elif kind == 12:
                    self._send(c, _packet(0xD0))
                elif kind == 6:                                     # PUBREL -> PUBCOMP
                    self._send(c, _packet(0x70, body[:2]))
                elif kind == 14:
                    return
        except (OSError, IndexError):
            pass
        finally:
            with self.lock:
                self.clients.pop(c, None)
            try:
                c.close()
            except OSError:
                pass

    def _on_publish(self, c, first, body):
        qos, retain = (first >> 1) & 3, bool(first & 1)
        topic, i = _str(body, 0)
        pid = b""
        if qos:
            pid, i = body[i:i + 2], i + 2
        payload = body[i:]
        self.messages += 1
        if qos == 1:
            self._send(c, _packet(0x40, pid))
        elif qos == 2:
            self._send(c, _packet(0x50, pid))
        if retain:
            if payload:
                self.retained[topic] = payload
            else:
                self.retained.pop(topic, None)
        out = _packet(0x30, len(topic.encode()).to_bytes(2, "big") + topic.encode() + payload)
        with self.lock:
            targets = [s for s, info in self.clients.items() if any(topic_matches(f, topic) for f in info["subs"])]
        for s in targets:
            self._send(s, out)

    def _on_subscribe(self, c, body):
        pid, j, granted = body[:2], 2, bytearray()
        new = []
        while j < len(body):
            f, j = _str(body, j)
            j += 1                                                   # the requested QoS byte
            new.append(f)
            granted.append(0)                                        # everything is delivered at QoS 0
        self.clients[c]["subs"].update(new)
        self._send(c, _packet(0x90, pid + bytes(granted)))
        for f in new:                                                # retained messages go to the new subscriber
            for topic, payload in list(self.retained.items()):
                if topic_matches(f, topic):
                    self._send(c, _packet(0x31, len(topic.encode()).to_bytes(2, "big") + topic.encode() + payload))
