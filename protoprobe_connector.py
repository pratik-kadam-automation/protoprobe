"""protoprobe_connector.py -- the small program an AI application starts to talk to ProtoProbe (Model Context Protocol over stdin / stdout, one JSON message per line).
It does no work itself: it hands each question to the ProtoProbe that is open on this laptop, over 127.0.0.1, with the key ProtoProbe wrote when the engineer switched the connector on.
Connector off or ProtoProbe closed: every question is answered with how to switch it on. Standard library only."""
import json
import os
import socket
import sys
import threading

import connector_tools as ct

HANDSHAKE = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")      # versions that begin with initialize
MODERN = "2026-07-28"                                                   # no handshake: every message says its version
OFF = "ProtoProbe's AI connector is off. The engineer switches it on in ProtoProbe: the AI button at the top right, then Switch on. Then ask again."


def key_file(env=None):
    """Next to workspace.json (the same rule as workspace.default_path, without loading ProtoProbe)."""
    env = os.environ if env is None else env
    if env.get("PROTOPROBE_HOME"):
        return os.path.join(env["PROTOPROBE_HOME"], "connector.json")
    if os.name == "nt" and env.get("APPDATA"):
        return os.path.join(env["APPDATA"], "ProtoProbe", "connector.json")
    return os.path.join(os.path.expanduser("~"), ".protoprobe", "connector.json")


def ask(tool, args, client="", path=None, hold=None):
    """(text, failed) from the open ProtoProbe. hold(socket): closing that socket stops the question."""
    try:
        with open(path or key_file(), encoding="utf-8") as f:
            k = json.load(f)
        s = socket.create_connection(("127.0.0.1", int(k["port"])), timeout=3)
    except (OSError, ValueError, KeyError, TypeError):
        return OFF, True
    with s:
        if hold:
            hold(s)
        try:
            s.settimeout(600)
            s.sendall((json.dumps({"key": k["key"], "tool": tool, "args": args, "client": client}) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                part = s.recv(65536)
                if not part:
                    return "ProtoProbe ended the question (stopped or switched off).", True
                data += part
            got = json.loads(data)
            return str(got["text"]), bool(got["failed"])
        except (OSError, ValueError, KeyError):
            return "ProtoProbe did not finish the question.", True


class Server:
    def __init__(self, out, version="1", asker=ask):
        self.out, self.version, self.asker = out, version, asker
        self.lock, self.running, self.client = threading.Lock(), {}, ""

    def send(self, msg):
        with self.lock:
            self.out.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
            self.out.flush()

    def handle(self, m):
        """One message. A question to a tool is answered from its own thread, so that a cancel can come in between."""
        if not isinstance(m, dict) or "method" not in m:
            return
        rid, method, p = m.get("id"), m["method"], m.get("params") if isinstance(m.get("params"), dict) else {}
        if method == "notifications/cancelled":
            s = self.running.pop(p.get("requestId"), None)
            if s:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            return
        if rid is None:
            return
        meta = p.get("_meta") if isinstance(p.get("_meta"), dict) else {}
        asked = meta.get("io.modelcontextprotocol/protocolVersion")
        if asked and asked != MODERN and asked not in HANDSHAKE:
            return self.send({"id": rid, "error": {"code": -32022, "message": "Unsupported protocol version", "data": {"supported": [MODERN, *HANDSHAKE], "requested": asked}}})
        about = {"name": "protoprobe", "title": "ProtoProbe", "version": self.version}
        fresh = {"ttlMs": 3600000, "cacheScope": "private"} if asked == MODERN else {}
        who = (p.get("clientInfo") or meta.get("io.modelcontextprotocol/clientInfo") or {})
        if isinstance(who, dict) and who.get("name"):
            self.client = str(who["name"])[:60]
        if method == "initialize":
            v = p.get("protocolVersion")
            result = {"protocolVersion": v if v in HANDSHAKE else HANDSHAKE[0], "capabilities": {"tools": {}}, "serverInfo": about, "instructions": ct.INSTRUCTIONS}
        elif method == "server/discover":
            fresh = {"ttlMs": 3600000, "cacheScope": "private", "resultType": "complete"}
            result = {"supportedVersions": [MODERN], "capabilities": {"tools": {}}, "serverInfo": about, "instructions": ct.INSTRUCTIONS}
        elif method == "ping":
            result, fresh = {}, {}
        elif method == "tools/list":
            result = {"tools": ct.TOOLS}
        elif method == "tools/call":
            name, args = p.get("name"), p.get("arguments") or {}
            if name not in ct.NAMES or not isinstance(args, dict):
                return self.send({"id": rid, "error": {"code": -32602, "message": f"Unknown tool: {name}" if name not in ct.NAMES else "arguments must be an object"}})
            self.running[rid] = None
            threading.Thread(target=self._call, args=(rid, name, args, asked == MODERN), daemon=True).start()
            return
        else:
            return self.send({"id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}})
        self.send({"id": rid, "result": {**result, **fresh, **({"resultType": "complete"} if asked == MODERN else {})}})

    def _call(self, rid, name, args, modern):
        def hold(s):
            if rid in self.running:
                self.running[rid] = s
        text, failed = self.asker(name, args, self.client, hold=hold)
        if rid not in self.running:
            return                                                       # cancelled: no answer is expected
        del self.running[rid]
        self.send({"id": rid, "result": {"content": [{"type": "text", "text": text}], "isError": failed, **({"resultType": "complete"} if modern else {})}})


def main(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin.buffer, stdout or open(sys.stdout.fileno(), "w", encoding="utf-8", newline="\n", closefd=False)
    server = Server(stdout)
    for line in stdin:
        try:
            m = json.loads(line)
        except ValueError:
            server.send({"id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        for one in m if isinstance(m, list) else [m]:
            server.handle(one)


if __name__ == "__main__":
    main()
