"""flow_client.py -- ask the dashboard to build the Node-RED flow for the connection you proved (POST /api/flow-draft of the private backend).

Why the dashboard builds it: the standard node bodies (tag processor, MQTT gate, raw-log batcher) belong to the private backend and must not be copied into this
public repository. ProtoProbe only turns a Modbus TCP connection and its tags into a pack (`commissioning-pack/1`), sends it, and shows what comes back.

Rules kept here: nothing is written to a PLC or a gateway (the result is text to copy); a tag the flow cannot read is listed with the reason, never guessed;
the dashboard address is typed by the person (a private VPN address: never written into this repository) and the flow code is never remembered.
The network call is a parameter so tests never touch a network."""
import json
import re
import time
import urllib.error
import urllib.request

import commissioning as cm
import gateway_nodes

PATH = "/api/flow-draft"
MAX_BYTES = 300 * 1024
IDS = ("client", "deployment_id", "gateway_id", "machine_id")

# what the engineer says a tag is: (role, type) in the pack. Default is a plain measurement.
KINDS = {
    "measurement": ("measurement", "instantaneous"),
    "counter (adds up)": ("counter", "delta"),
    "state (on / off)": ("state", "boolean"),
}
DEFAULT_KIND = "measurement"

STATE_WORDS = ("run", "running", "status", "state", "auto", "alarm", "fault", "enable", "on_off", "onoff", "start", "stop")
COUNT_WORDS = ("count", "counter", "parts", "pieces", "pcs", "produc", "total", "qty", "quantity", "cycles", "bars", "cuts", "kwh")


def suggest_kind(name):
    """A GUESS of what a tag is from its name: 'state (on / off)', 'counter (adds up)' or 'measurement'. The engineer must still check it: the screen only fills the choice in,
    it is never applied silently, and a name that matches nothing stays a plain measurement."""
    n = str(name or "").lower().replace("-", "_").replace(" ", "_")
    parts = [p for p in n.split("_") if p]
    if any(w in n for w in COUNT_WORDS):
        return "counter (adds up)"
    if any(p in STATE_WORDS or p.startswith("run") for p in parts):
        return "state (on / off)"
    return DEFAULT_KIND


SUPPORTED_TYPES = {"int16": ("int16", None), "uint16": ("uint16", None), "int32": ("int32", None), "uint32": ("uint32", None),
                   "float32_be": ("float32", "ABCD"), "float32_le": ("float32", "CDAB")}


def endpoint(address):
    """'http://host:3000' (with or without http://, a trailing slash or the path) -> the full URL; ValueError in words for an empty or odd address."""
    a = (address or "").strip().rstrip("/")
    if not a:
        raise ValueError("Type the dashboard address first (the address you open the dashboard with, for example http://<server>:3000).")
    bare = not re.match(r"^https?://", a, re.I)
    if bare:
        a = "http://" + a
        if not re.match(r"^http://[^/:]+(/|$)", a):       # no port typed: the dashboard listens on 3000
            pass
        else:
            host, _, rest = a[len("http://"):].partition("/")
            a = "http://" + host + ":3000" + ("/" + rest if rest else "")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?(/.*)?", a):
        raise ValueError("That does not look like a web address (http://host:port).")
    if a.lower().endswith(PATH):
        a = a[: -len(PATH)]
    return a + PATH


def tag_to_pack(tag):
    """One ProtoProbe Modbus tag -> (pack tag, None) or (None, reason). The address is the protocol address (0-based), so it goes as HR<n> / IR<n>."""
    name = str(tag.get("name", ""))
    rtype = tag.get("register_type", "holding")
    if rtype not in ("holding", "input"):
        return None, f"register type '{rtype}' is not read by this flow (only holding and input registers)"
    dt = SUPPORTED_TYPES.get(tag.get("data_type", ""))
    if not dt:
        return None, f"data type '{tag.get('data_type', '')}' is not read by this flow"
    try:
        addr = int(str(tag.get("address", "")).strip())
    except ValueError:
        return None, f"address '{tag.get('address', '')}' is not a register number"
    if not 0 <= addr <= 65535:
        return None, "address is outside 0..65535"
    role, ttype = KINDS.get(tag.get("flow_kind") or DEFAULT_KIND, KINDS[DEFAULT_KIND])
    out = {"name": name, "address": ("HR" if rtype == "holding" else "IR") + str(addr), "datatype": dt[0], "role": role, "type": ttype,
           "scale": tag.get("multiplier", tag.get("scale", 1)) or 1, "offset": tag.get("offset", 0) or 0}
    if dt[1]:
        out["byte_order"] = dt[1]
    if tag.get("unit"):
        out["unit"] = str(tag["unit"])[:40]
    return out, None


def missing_ids(ids):
    return [k for k in IDS if not str((ids or {}).get(k, "")).strip()]


def build_pack(conn, ids, answers=None, who=""):
    """-> (pack, skipped [(tag name, reason)]). Raises ValueError in words when the connection is not Modbus TCP, has no IP, or an ID is missing."""
    answers = answers or {}
    if conn.protocol != "modbus_tcp":
        raise ValueError(f"The flow is only built for Modbus TCP. This connection is '{conn.protocol}': the gateway has no proven direct reader for it yet.")
    ip = str((conn.interface or {}).get("ip", "")).strip()
    if not ip:
        raise ValueError("This connection has no IP address.")
    gone = missing_ids(ids)
    if gone:
        raise ValueError("Fill these in on the Commissioning screen first: " + ", ".join(gone) + ".")
    tags, skipped = [], []
    for t in conn.tags:
        p, why = tag_to_pack(t)
        (tags.append(p) if p else skipped.append((str(t.get("name", "")), why)))
    if not tags:
        raise ValueError("None of the tags can be read by this flow. " + ("; ".join(f"{n}: {w}" for n, w in skipped[:3]) if skipped else "Add tags first (Connections > Manage Tags)."))
    iface = conn.interface
    plc = {"id": "plc1", "protocol": "modbus_tcp", "ip": ip, "port": int(iface.get("port", 502) or 502), "unit_id": int(iface.get("unit_id", 1) or 1)}
    if answers.get("prefix"):
        plc["prefix"] = answers["prefix"]
    if answers.get("plc_model"):
        plc["model"] = answers["plc_model"]
    pack = {"schema": cm.SCHEMA, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "created_by": who, "tool": "ProtoProbe flow request",
            "site": {"client": ids["client"], "gateway_id": ids["gateway_id"], "deployment_id": ids["deployment_id"]},
            "machines": [{"machine_id": ids["machine_id"], "name": answers.get("machine_name", ""), "type": "", "plc": plc, "tags": tags}]}
    return pack, skipped


def _post(url, body, headers, timeout=20):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def _error_words(exc):
    reasons = {403: "The dashboard refused it: the flow code is missing or wrong.",
               413: "The dashboard refused it: the request is too large.",
               429: "The dashboard has had too many requests from this PC in the last hour. Try again later.",
               503: "The flow service is not switched on on the dashboard (the owner has to set FLOW_DRAFT_CODE there)."}
    if exc.code in reasons:
        return reasons[exc.code]
    try:
        body = json.loads(exc.read().decode("utf-8", "replace"))
        text = str(body.get("error", "")).strip()
        extra = "; ".join(str(e) for e in (body.get("errors") or [])[:5])
        if text:
            return text + (" " + extra if extra else "")
    except (ValueError, OSError, AttributeError):
        pass
    return f"The dashboard answered with an error ({exc.code})."


def request_flow(address, code, pack, machine_id, post=_post, options=None):
    """-> the dashboard's answer {flow, tags, skipped, blocks, notes, topic, warnings}. Raises ValueError with a plain-words reason."""
    url = endpoint(address)
    payload = {"pack": pack, "machine_id": machine_id}
    if options:
        payload["options"] = options
    body = json.dumps(payload).encode("utf-8")
    if len(body) > MAX_BYTES:
        raise ValueError("The request is larger than 300 KB, which the dashboard refuses. Use fewer tags.")
    headers = {"Content-Type": "application/json", "User-Agent": "ProtoProbe-flow"}
    if code:
        headers["X-Flow-Code"] = code
    try:
        status, reply = post(url, body, headers)
    except urllib.error.HTTPError as exc:
        raise ValueError(_error_words(exc)) from None
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("Could not reach the dashboard. Is the VPN connected, and is the address right? "
                         f"({getattr(exc, 'reason', exc) or exc.__class__.__name__})") from None
    try:
        data = json.loads(reply)
        if not isinstance(data.get("flow"), list):
            raise KeyError("flow")
        return data
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("The dashboard answered, but not in the expected way (is this the right address?).") from None


def flow_text(flow):
    return json.dumps(flow, indent=2)


def node_types(flow):
    """Sorted node types used in the flow, so the engineer can compare them with the gateway's palette (the M300's installed nodes are NOT known to this app)."""
    return sorted({str(n.get("type", "")) for n in flow if isinstance(n, dict)})


def describe(data):
    """Plain-words summary of the answer: what it reads, what it skipped, what to do next. No claim that it was tried on a gateway."""
    flow = data["flow"]
    size = len(flow_text(flow).encode("utf-8"))
    lines = [f"Flow ready: {data.get('tags', 0)} tag(s) in {data.get('blocks', 0)} read block(s), {len(flow)} nodes, {size / 1024:.1f} KB.",
             f"MQTT topic: {data.get('topic', '')}", "Node types used: " + ", ".join(node_types(flow)), gateway_nodes.verdict(flow)[1]]
    sk = data.get("skipped") or []
    if sk:
        lines += ["", f"{len(sk)} tag(s) are NOT read by this flow:"] + [f"  - {s.get('tag', '')}: {s.get('reason', '')}" for s in sk]
    if data.get("notes"):
        lines += ["", "Before you use it:"] + [f"  - {n}" for n in data["notes"]]
    lines += ["", "This flow has no test or dummy values. It was NOT run against a gateway by ProtoProbe: try it on a test gateway first, with the MQTT gate off, and compare one value with the machine's screen."]
    return "\n".join(lines)
