# PUSR M300: Node-RED nodes installed (from the owner's screenshots, 2026-12-04)

Source: five screenshots of the M300's Node-RED palette (the node list on the left of the editor). Public repository: no addresses, logins or client names.
The code that uses this list is `gateway_nodes.py`; the Node-RED flow screen refuses to offer a flow that uses a node type not listed here.

**Node-RED version on the M300: v2.2.3** (read from the editor menu by the owner, 2026-12-05). The Test lab installs exactly `node-red@2.2.3` so a flow behaves locally as it does on the gateway. The Node.js version of the gateway is NOT known (Node-RED 2.2 needs Node 12 or newer); features added in Node-RED 3.x / 4.x must not be used in a generated flow.

| Category | Nodes |
|---|---|
| common | inject, debug, complete, catch, status, link in, link call, link out, comment |
| function | function, switch, change, range, template, delay, trigger, exec, filter |
| network | mqtt in, mqtt out, http in, http response, http request, websocket in, websocket out, tcp in, tcp out, tcp request, udp in, udp out |
| sequence | split, join, sort, batch |
| parser | csv, html, json, xml, yaml |
| storage | write file, read file, watch, sqlite |
| plc | s7 in, s7 out, s7 control |
| dashboard | button, dropdown, switch, slider, numeric, text input, date picker, colour picker, form, text, gauge, chart, audio out, notification, ui control, template |
| m300 | get sn, get mac, get iccid, get imei, get csq, edge get node, edge get nodes, edge set node, serial config, serial send, serial receive, sms send |

## What this tells us
- **There is no Modbus node and no Mitsubishi (MC / SLMP) node.** A direct Modbus TCP read has to use `tcp request` with hand-built frames (what the backend generator does); a Mitsubishi PLC has no direct route yet (the MC frame could be built the same way: not done).
- **There ARE `s7 in`, `s7 out`, `s7 control` nodes.** A Siemens S7 flow could use `s7 in` (read). Not built. `s7 out` and `s7 control` write to a PLC and are never used.
- **`edge get node` / `edge get nodes`** read the gateway's own configured data points (the Modbus RTU rule in the spec: use get nodes, at most about 20 to 40 tags each). **`edge set node`** writes a data point: never used by a generated flow.
- `exec` (runs a program), `sms send` and `serial send` are installed but a generated flow never uses them.
- The standard flow's node types (tab, comment, inject, function, tcp request, delay, write file, mqtt out, plus the mqtt-broker and tls-config config nodes) are all on this list.

## Not known (do not assume)
- The internal type ids of the `m300` nodes, and of the dashboard nodes (a flow using them is rejected rather than let through on a guess).
- The gateway's memory and CPU limits (the spec says a flow file too large once crashed a gateway).
- Whether the first screenshot was cut off above `inject` (anything above it is not listed).
- Node versions.
