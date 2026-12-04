"""gateway_nodes.py -- the Node-RED palette installed on the PUSR M300, as the owner's screenshots of the gateway's palette showed it (2026-12-04), and the check that
a drafted flow uses only nodes that are installed there. The AI / the dashboard is not trusted to remember this: the tool checks every flow before it can be copied.

What is KNOWN: the display names below, by palette category (screenshots). What is NOT known: the internal type ids of the `m300` nodes (get sn ... sms send), the gateway's
memory / CPU limits, and nodes that may be installed but were not in the screenshots (the list may have been cut off at the top of `common`: it started at `inject`).
The core nodes' type ids below are the standard Node-RED ones. Config nodes (tab, mqtt-broker, tls-config) are not in the palette: they are always allowed.
"""

PALETTE = {
    "common": ["inject", "debug", "complete", "catch", "status", "link in", "link call", "link out", "comment"],
    "function": ["edge get nodes", "function", "switch", "change", "range", "template", "delay", "trigger", "exec", "filter"],
    "network": ["mqtt in", "mqtt out", "http in", "http response", "http request", "websocket in", "websocket out", "tcp in", "tcp out", "tcp request", "udp in", "udp out"],
    "sequence": ["split", "join", "sort", "batch"],
    "parser": ["csv", "html", "json", "xml", "yaml"],
    "storage": ["write file", "read file", "watch", "sqlite"],
    "plc": ["s7 in", "s7 out", "s7 control"],
    "dashboard": ["button", "dropdown", "switch", "slider", "numeric", "text input", "date picker", "colour picker", "form", "text", "gauge", "chart", "audio out",
                  "notification", "ui control", "template"],
    "m300": ["get sn", "get mac", "get iccid", "get imei", "get csq", "edge get node", "edge get nodes", "edge set node", "serial config", "serial send", "serial receive", "sms send"],
}

# Node-RED type ids (the `type` field of a node in the flow JSON) of the palette nodes that flows may use. The m300 / dashboard nodes are left out on purpose:
# their ids are not known here, so a flow that uses one is reported instead of being let through on a guess.
ALLOWED_TYPES = {
    "inject", "debug", "complete", "catch", "status", "link in", "link call", "link out", "comment",
    "function", "switch", "change", "range", "template", "delay", "trigger", "exec", "filter",
    "mqtt in", "mqtt out", "http in", "http response", "http request", "websocket in", "websocket out", "tcp in", "tcp out", "tcp request", "udp in", "udp out",
    "split", "join", "sort", "batch", "csv", "html", "json", "xml", "yaml", "file", "file in", "watch", "sqlite", "s7 in", "s7 out", "s7 control",
}
CONFIG_TYPES = {"tab", "subflow", "mqtt-broker", "tls-config", "websocket-listener", "websocket-client"}

# Installed on the gateway but never to be used by a generated flow: they act on the gateway or the outside world (this tool only reads PLCs).
NEVER_USE = {"exec": "runs a program on the gateway", "s7 out": "writes to a PLC", "s7 control": "controls a PLC", "sms send": "sends an SMS",
             "edge set node": "writes a gateway data point", "serial send": "sends on the serial line"}


def check_flow(flow):
    """-> (not_installed, not_allowed): type ids in the flow that are not on the gateway's list, and installed nodes this tool never puts in a flow. Both sorted lists of (type, why)."""
    unknown, banned = {}, {}
    for n in flow if isinstance(flow, list) else []:
        t = str(n.get("type", "")) if isinstance(n, dict) else ""
        if not t or t in CONFIG_TYPES:
            continue
        if t in NEVER_USE:
            banned[t] = NEVER_USE[t]
        elif t not in ALLOWED_TYPES:
            unknown[t] = "not in the M300 palette list, or its type id is not known here"
    return sorted(unknown.items()), sorted(banned.items())


def verdict(flow):
    """-> (ok, text). ok is False when the flow must not be copied."""
    unknown, banned = check_flow(flow)
    if not unknown and not banned:
        return True, "Every node type in this flow is on the M300's installed list."
    lines = ["This flow is REJECTED: it uses node types that must not go to the gateway."]
    lines += [f"  - {t}: {why}" for t, why in unknown + banned]
    lines.append("Nothing was copied. Ask the owner; do not edit the flow by hand to get around this.")
    return False, "\n".join(lines)
