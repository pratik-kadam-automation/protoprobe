"""standard_config.py -- a commissioning pack turned into what changes per site in the standard gateway flow: the CONFIG node's `site` and `machines`,
and the list of points for the SOURCES tab. Pure functions, no Tk.

Modbus TCP holding registers need no node edits: they go into `site.modbus` (register numbers 1-based, as the standard's scheduler expects).
Everything else is listed for the SOURCES tab, where the gateway's own nodes are added by hand."""
import json
import re

KINDS = {"boolean": "bool", "delta": "delta", "instantaneous": "inst", "cumulative": "cum", "string": "inst"}
_MODBUS = re.compile(r"^holding\[(\d+)\](?:\.(\d+))?$")
_WIDE = {"int32": "s32", "uint32": "u32", "float32": "f32"}


def machine_id(pack):
    """The standard accepts letters, digits and _ only."""
    return re.sub(r"[^A-Za-z0-9_]", "_", pack["machines"][0].get("machine_id") or "") or "M1"


def prefix(pack):
    return pack["machines"][0].get("plc", {}).get("prefix", "")


def message(pack, values=None):
    """What the gateway would send: {deployment_id, gateway_id, data: {prefix + name: value}}."""
    site = pack.get("site", {})
    values = values or {}
    return {"deployment_id": site.get("deployment_id", ""), "gateway_id": site.get("gateway_id", ""),
            "data": {prefix(pack) + t["name"]: values.get(t["name"], 0) for t in pack["machines"][0]["tags"]}}


def modbus_points(pack):
    """([map entry], [tags that cannot be read this way]) for a Modbus TCP pack; other protocols: everything is left for SOURCES."""
    machine = pack["machines"][0]
    mapped, left = [], []
    for t in machine["tags"]:
        m = _MODBUS.match(t["address"]) if machine["plc"].get("protocol") == "modbus_tcp" else None
        kind = t["datatype"]
        if not m or kind == "float64" or kind == "string":
            left.append(t)
            continue
        entry = {"machine": machine_id(pack), "name": t["name"], "reg": int(m.group(1)) + 1}
        if kind == "int16":
            entry["type"] = "s16"
        elif kind in _WIDE:
            order = t.get("byte_order", "ABCD")
            if order not in ("ABCD", "CDAB"):            # the standard decodes high word first, or swapped words
                left.append(t)
                continue
            entry["type"] = _WIDE[kind]
            if order == "CDAB":
                entry["swap"] = True
        if m.group(2) is not None:
            entry["bit"] = int(m.group(2))
        mapped.append(entry)
    return mapped, left


def _blocks(mapped):
    """Read blocks of at most 120 registers that cover every mapped register."""
    spans = sorted((e["reg"], e["reg"] + (1 if e.get("type") in ("s32", "u32", "f32") else 0)) for e in mapped)
    blocks = []
    for first, last in spans:
        if blocks and last - blocks[-1][0] < 120:
            blocks[-1][1] = max(blocks[-1][1], last)
        else:
            blocks.append([first, last])
    return {f"b{i}": {"s": first, "n": last - first + 1} for i, (first, last) in enumerate(blocks, 1)}


def config_text(pack, send_every_s=30):
    """The part of the CONFIG node above the 'nothing to edit' line. MQTT starts off (mqtt_on:false), as the standard says for testing."""
    j = json.dumps
    machine, site = pack["machines"][0], pack.get("site", {})
    plc = machine.get("plc", {})
    mapped, _left = modbus_points(pack)
    modbus = []
    if mapped:
        modbus = [{"ip": plc.get("ip", ""), "port": plc.get("port", 502), "unit": plc.get("unit_id", 1), "reply_timeout_ms": 1500,
                   "blocks": _blocks(mapped), "map": mapped}]
    tags = []
    for t in machine["tags"]:
        item = {"src": t["name"], "kind": KINDS.get(t.get("type"), "inst")}
        if t.get("scale", 1) != 1:
            item["scale"] = t["scale"]
        tags.append(f"      {j(t['name'])}: {j(item)}")
    name = machine.get("name") or machine_id(pack)
    return "\n".join([
        "var site = {",
        f"  name: {j(name)},",
        f"  deployment_id: {j(site.get('deployment_id', ''))}, gateway_id: {j(site.get('gateway_id', ''))},",
        f"  send_every_s: {int(send_every_s)}, log_every_s: 10,",
        "  poll_s: 1, stale_s: 10,",
        "  merge: true,",
        "  timestamp: false,",
        "  mqtt_on: false,",
        "  auto_on_h: 4,",
        "  log: {dir: '/usr/data/program/nr_log', max_mb: 600, min_free_mb: 500, batch: 3},",
        "  vpn: null,",
        f"  modbus: {j(modbus)}",
        "};",
        "",
        "var machines = {",
        f"  {machine_id(pack)}: {{type: 'plain', prefix: {j(prefix(pack))},",
        "    tags: {",
        ",\n".join(tags),
        "    }}",
        "};",
    ])


def sources_text(pack):
    """What to add on the SOURCES tab for the tags the CONFIG cannot read by itself."""
    _mapped, left = modbus_points(pack)
    if not left:
        return "SOURCES tab: nothing to add, every tag is read through site.modbus in CONFIG."
    mid = machine_id(pack)
    lines = ["SOURCES tab: add one edge get node and one Change node (set msg.topic) for each of these."]
    for t in left:
        order = f" {t['byte_order']}" if t.get("byte_order") else ""
        lines.append(f"  topic {mid}.{t['name']}   PLC address {t['address']}   {t['datatype']}{order}")
    return "\n".join(lines)


def export_text(pack, send_every_s=30):
    return ("// 1. CONFIG tab: replace everything in the CONFIG node ABOVE the 'nothing to edit' line with this.\n"
            "// The machine type is 'plain'; set furnace / line / cycle by hand if this machine needs that logic.\n\n"
            + config_text(pack, send_every_s) + "\n\n/*\n2. " + sources_text(pack).replace("*/", "* /") + "\n*/\n")
