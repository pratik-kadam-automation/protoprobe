"""lab_flow.py -- the standard gateway flow in the Test lab: load a PC test copy into the lab Node-RED, and export a gateway copy from it.

The standard flow's nodes are NOT kept in this repository: they are read from NodeRED_standard_v4.json (repository nodered-gateway-reference). This module only changes
which nodes are there and puts a CONFIG in. DEMO PLC ONLY: the PC copy always talks to 127.0.0.1."""
import copy
import json
import os
import re
import time

MARKER = "// ---------------- below this line: nothing to edit ----------------"
PC_BLOCK = "// ---- PC TEST ONLY"
FILE_NAME = "NodeRED_standard_v4.json"
NOT_ON_PC = ("edge get node", "s7 in", "s7 endpoint")
DROP_IDS = ("nrs_c0", "nrs_poll", "nrs_pg_i")                  # the edge get chain, and the hourly purge (gateway shell commands)
NEEDED = ("nrs_cfg", "nrs_calc", "nrs_mq_out")

DEMO_CONFIG = """// CONFIG - edit the lines above the "PC TEST ONLY" block. They are what "Export for M300" takes.
var site = {
  name: 'Demo PLC',
  deployment_id: 'DP_DEMO_001', gateway_id: 'GW_DEMO_001_000000',
  send_every_s: 30, log_every_s: 10, poll_s: 1, stale_s: 10,
  merge: true, timestamp: false, mqtt_on: false, auto_on_h: 4,
  log: {dir: '/usr/data/program/nr_log', max_mb: 600, min_free_mb: 500, batch: 3},
  vpn: null,
  modbus: [{ip: '192.0.2.10', port: 502, unit: 1, reply_timeout_ms: 1500, blocks: {all: {s: 1, n: 6}}, map: [
    {machine: 'L1', name: 'Speed', reg: 1},
    {machine: 'L1', name: 'Temp', reg: 2, type: 's16'},
    {machine: 'L1', name: 'Count', reg: 3, type: 'u32'},
    {machine: 'L1', name: 'Flow', reg: 5, type: 'f32', swap: true}
  ]}]
};
var machines = {
  L1: {type: 'line', prefix: 'L1_', in: {speed: 'Speed'}, tags: {
    Temp:  {src: 'Temp'},
    Count: {src: 'Count', kind: 'delta'},
    Flow:  {src: 'Flow', dec: 2}
  }}
};
"""


class FlowError(Exception):
    pass


def read_flow(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            flow = json.load(f)
    except (OSError, ValueError) as exc:
        raise FlowError("cannot read %s: %s" % (path, exc))
    if not isinstance(flow, list) or not all(isinstance(n, dict) for n in flow):
        raise FlowError("%s is not a Node-RED flow" % path)
    return flow


def read_standard(path):
    flow = read_flow(path)
    by_id = {n.get("id"): n for n in flow}
    if not all(i in by_id for i in NEEDED) or MARKER not in by_id["nrs_cfg"].get("func", ""):
        raise FlowError("%s is not the standard v4 flow" % path)
    return flow


def find_standard(remembered="", here=None):
    """The remembered file, else the reference repository beside ProtoProbe's folder, else ''."""
    here = here or os.path.dirname(os.path.abspath(__file__))
    beside = os.path.join(os.path.dirname(here), "nodered-gateway-reference", "standard", "v4", FILE_NAME)
    return next((p for p in (remembered, beside) if p and os.path.isfile(p)), "")


def pc_copy(standard, log_dir, sim_port, mqtt_port, config=DEMO_CONFIG):
    """The standard flow as it can run on this laptop."""
    by_id = {n["id"]: n for n in standard}
    examples = {n["id"] for n in standard if n.get("type") == "tab" and str(n.get("label", "")).startswith("EXAMPLES")}
    drop = {n["id"] for n in standard if n["id"] in examples or n.get("z") in examples or n.get("type") in NOT_ON_PC} | set(DROP_IDS)
    block = ("\n%s (added by ProtoProbe; never goes to a gateway) ----\n"
             "(site.modbus || []).forEach(function (s) { s.ip = '127.0.0.1'; s.port = %d; s.unit = 1; });\n"
             "site.topic = 'protoprobe-lab/' + site.deployment_id + '/data';\n"
             "site.mqtt_on = true; site.vpn = null;\n"
             "site.log.dir = %s; site.log.min_free_mb = 0;\n\n") % (PC_BLOCK, sim_port, json.dumps(log_dir.replace("\\", "/")))
    fixed = by_id["nrs_cfg"]["func"]
    out = []
    for node in standard:
        if node["id"] in drop:
            continue
        node = copy.deepcopy(node)
        if "wires" in node:
            node["wires"] = [[w for w in port if w not in drop] for port in node["wires"]]
        if node["id"] == "nrs_cfg":
            node["func"] = config.rstrip() + "\n" + block + fixed[fixed.index(MARKER):]
        elif node["id"] == "nrs_mq_out":
            node.update(broker="lab_mqtt", name="local lab broker")
        elif node.get("type") == "mqtt out":
            node = {"id": node["id"], "type": "debug", "z": node["z"], "name": "not sent from a PC", "active": True, "tosidebar": True,
                    "console": False, "complete": "payload", "x": node.get("x", 0), "y": node.get("y", 0), "wires": []}
        out.append(node)
    out.append({"id": "lab_mqtt", "type": "mqtt-broker", "name": "ProtoProbe broker (this PC)", "broker": "127.0.0.1", "port": str(mqtt_port),
                "clientid": "protoprobe-lab-nodered", "usetls": False, "protocolVersion": "4", "keepalive": "60", "cleansession": True})
    return out


def real_copy(standard, log_dir, mqtt_port, config, feed_prefix):
    """The standard flow for a test on this laptop against the REAL PLC: the PLC addresses in CONFIG are kept (Modbus TCP is read by the flow itself), and
    readings ProtoProbe publishes under `feed_prefix` enter CALC as the SOURCES tab would. Output goes only to the broker on this laptop."""
    flow = pc_copy(standard, log_dir, 502, mqtt_port, config)
    by_id = {n.get("id"): n for n in flow}
    cfg = by_id["nrs_cfg"]
    cfg["func"] = re.sub(r"(?m)^\(site\.modbus \|\| \[\]\)\.forEach.*\n", "", cfg["func"])
    z = by_id["nrs_calc"]["z"]
    flow.append({"id": "lab_feed_in", "type": "mqtt in", "z": z, "name": "real PLC values from ProtoProbe", "topic": feed_prefix + "#", "qos": "0",
                 "datatype": "auto", "broker": "lab_mqtt", "x": 120, "y": 40, "wires": [["lab_feed_fn"]]})
    flow.append({"id": "lab_feed_fn", "type": "function", "z": z, "name": "PC TEST ONLY: feed", "outputs": 1, "x": 360, "y": 40, "wires": [["nrs_calc"]],
                 "func": "msg.topic = msg.topic.slice(%d);\nreturn msg;" % len(feed_prefix)})
    return flow


def is_empty(flows_path):
    """True when the lab Node-RED holds nothing of the person's: no flows file, or only tabs."""
    if not os.path.exists(flows_path):
        return True
    try:
        return all(n.get("type") == "tab" for n in read_flow(flows_path))
    except FlowError:
        return False                                              # something is there that we cannot read: leave it alone


def write_flow(flows_path, flow):
    """Write the lab's flows file. What was there is kept beside it; -> that copy's path or ''."""
    os.makedirs(os.path.dirname(flows_path), exist_ok=True)
    backup = ""
    if os.path.exists(flows_path):
        stem = os.path.splitext(flows_path)[0]
        backup, n = "%s.backup-%s.json" % (stem, time.strftime("%Y%m%d-%H%M%S")), 1
        while os.path.exists(backup):
            n += 1
            backup = "%s.backup-%s-%d.json" % (stem, time.strftime("%Y%m%d-%H%M%S"), n)
        os.replace(flows_path, backup)
    with open(flows_path, "w", encoding="utf-8") as f:
        json.dump(flow, f, indent=1)
    return backup


def _warnings(own):
    text = re.sub(r"(?m)//.*$", "", own)

    def value(name):
        m = re.search(r"\b%s\s*:\s*(['\"])(.*?)\1" % name, text)
        return m.group(2) if m else None
    out = []
    ips = re.findall(r"\bip\s*:\s*['\"]([^'\"]*)['\"]", text)
    if any(ip.startswith(("127.", "192.0.2.")) or ip == "localhost" for ip in ips):
        out.append("the PLC address is still a test or placeholder address: %s" % ", ".join(ips))
    for name in ("deployment_id", "gateway_id"):
        v = value(name)
        if v and re.search(r"DEMO|TEST|XXXX", v, re.I):
            out.append("%s is still %s" % (name, v))
    if value("topic") and "protoprobe-lab" in value("topic"):
        out.append("the topic is a lab topic")
    if value("dir") and not value("dir").startswith("/usr/data/"):
        out.append("the log folder is not under /usr/data/ on the gateway: %s" % value("dir"))
    if re.search(r"\bmqtt_on\s*:\s*true\b", text):
        out.append("mqtt_on is true: the gateway sends from the first Deploy")
    return out


def export_gateway(lab_flows_path, standard):
    """-> (flow for the gateway, warnings): the standard flow with the lab's CONFIG (without the PC block) and CALC. Nothing else is taken."""
    if not os.path.exists(lab_flows_path):
        raise FlowError("the lab Node-RED has no saved flow yet: start it and press Deploy")
    lab = [n for n in read_flow(lab_flows_path) if n.get("type") == "function"]

    def one(node_id, name):
        found = [n for n in lab if n.get("id") == node_id] or [n for n in lab if str(n.get("name", "")).startswith(name)]
        if len(found) != 1:
            raise FlowError("the lab flow has %d '%s' nodes, it needs exactly one" % (len(found), name))
        return found[0]["func"]
    own = one("nrs_cfg", "CONFIG").split(PC_BLOCK)[0].split(MARKER)[0].rstrip()
    if "var site" not in own or "var machines" not in own:
        raise FlowError("the CONFIG node no longer has 'var site' and 'var machines' above the PC TEST ONLY block")
    calc = one("nrs_calc", "CALC")
    out = copy.deepcopy(standard)
    by_id = {n["id"]: n for n in out}
    fixed = by_id["nrs_cfg"]["func"]
    by_id["nrs_cfg"]["func"] = own + "\n\n" + fixed[fixed.index(MARKER):]
    by_id["nrs_calc"]["func"] = calc
    warnings = _warnings(own)
    other = sorted({n.get("name") or n["id"] for n in lab if n.get("id") in by_id and n["id"] not in ("nrs_cfg", "nrs_calc") and n["func"] != by_id[n["id"]].get("func")})
    added = sorted({n.get("name") or n.get("id") for n in read_flow(lab_flows_path) if n.get("id") not in by_id and not str(n.get("id", "")).startswith("lab_") and n.get("type") != "tab"})
    if other:
        warnings.append("changes in these nodes are NOT in the export: %s" % ", ".join(other))
    if added:
        warnings.append("nodes added in the lab are NOT in the export: %s" % ", ".join(added[:8]))
    return out, warnings
