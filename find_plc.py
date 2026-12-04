"""find_plc.py -- "Find my PLC": from nothing but this PC's network to a list of devices and the connection each one probably needs.

Steps (all read-only, nothing is written to any device, no administrator rights):
  1. ping every address of the chosen /24 and read this PC's ARP table (so devices that ignore ping still show up, with their MAC and, if the IEEE
     list is installed, the vendor);
  2. for every device found, try a normal TCP connect to the ports PLCs use (102 Siemens S7, 502 Modbus TCP, 4840 OPC UA, 44818 EtherNet/IP and the
     Mitsubishi MC range);
  3. for a Mitsubishi-looking device (vendor, or a port in the MC range) send ONE read-only SLMP read of D0 over UDP and TCP (`slmp_probe`);
  4. turn what answered into suggestions: the PLC type and the connection settings to add. An open port is only a hint, not proof: the proof is the
     first Read a Value on the connection that gets added.
Every network action is a parameter, so tests use fakes and never touch a network."""
import concurrent.futures

import arpscan
import slmp_probe

TCP_PORTS = (102, 502, 4840, 44818)
MC_PORTS = (1388, 5000, 5001, 5002, 5003, 5004, 5005, 5006, 5007, 5010)
MAX_HOSTS = 64                       # a /24 full of PCs and printers: stop after this many devices (the rest is said, not hidden)


def prefix_of(ip):
    """'a.b.c.d' -> 'a.b.c' (the /24 to sweep) or None."""
    parts = str(ip or "").split(".")
    if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return ".".join(parts[:3])
    return None


def suggest(ip, open_ports, slmp=None, vendor_hint=""):
    """-> [suggestion]. A suggestion: key (PLC type or None), protocol, interface (strings), title, why, can_add, proven (an answer, not just an open port)."""
    out = []
    if 102 in open_ports:
        out.append({"key": "S7_1200", "protocol": "s7comm", "interface": {"ip": ip, "rack": "0", "slot": "1"}, "title": "Siemens S7 (port 102 is open)",
                    "why": "S7-1200 / S1500 use rack 0 slot 1 (set in the PLC type: S7-300 and S7-400 use slot 2). The PLC must allow PUT/GET and the data "
                           "blocks must be non-optimized.", "can_add": True, "proven": False})
    if 502 in open_ports:
        out.append({"key": "Modbus_TCP", "protocol": "modbus_tcp", "interface": {"ip": ip, "port": "502"}, "title": "Modbus TCP (port 502 is open)",
                    "why": "Many devices besides PLCs speak Modbus (meters, drives). The register addresses come from the device's manual.",
                    "can_add": True, "proven": False})
    if 4840 in open_ports:
        out.append({"key": None, "protocol": "opcua", "interface": {"endpoint": f"opc.tcp://{ip}:4840"}, "title": "OPC UA server (port 4840 is open)",
                    "why": "An OPC UA server lists its own tag names: after adding, use Connections > Browse.", "can_add": True, "proven": False})
    if 44818 in open_ports:
        out.append({"key": None, "protocol": None, "interface": {}, "title": "EtherNet/IP (Allen-Bradley / Rockwell style, port 44818)",
                    "why": "ProtoProbe has no reader for EtherNet/IP yet, so this device can be found but not read.", "can_add": False, "proven": False})
    if slmp:
        say = "the PLC answered and D0 is readable" if slmp["status"] == "ok" else f"the PLC speaks SLMP ({slmp['text']})"
        out.append({"key": "Q_TCP", "protocol": "mc_protocol_3e",
                    "interface": {"ip": ip, "port": str(slmp["port"]), "transport": slmp["transport"]},
                    "title": f"Mitsubishi MC / SLMP on {slmp['transport'].upper()} port {slmp['port']}",
                    "why": f"{say.capitalize()}. FX5U and Q series use the same protocol: change the PLC type to FX5U_TCP in Edit if it is an FX5U.",
                    "can_add": True, "proven": True})
    elif any(p in open_ports for p in MC_PORTS):
        p = next(p for p in MC_PORTS if p in open_ports)
        out.append({"key": None, "protocol": None, "interface": {}, "title": f"Port {p} is open but did not answer SLMP",
                    "why": "It may be a Mitsubishi PLC with the Open settings not written, or something else. Try Connection doctor on a connection with this IP.",
                    "can_add": False, "proven": False})
    if not out:
        out.append({"key": None, "protocol": None, "interface": {}, "title": "Answers the network, but no known PLC port is open",
                    "why": "It may not be a PLC, or its communication is switched off (Siemens: PUT/GET; Mitsubishi: Open settings written and power-cycled; "
                           "Modbus: server enabled), or it uses a protocol ProtoProbe does not know."
                           + (f" The vendor looks like: {vendor_hint}." if vendor_hint else ""), "can_add": False, "proven": False})
    return out


def check_mitsubishi(ip, probe=slmp_probe.probe, ports=MC_PORTS):
    """One read-only SLMP check of one device. -> the best result dict or None."""
    return slmp_probe.best(probe(ip, ports=ports, timeout=0.8))


def scan(prefix, start, end, ping, tcp_open, read_arp, oui=None, probe=slmp_probe.probe, progress=None, stop=None, resolve=None):
    """-> {"devices": [ {ip, mac, vendor, status, open_ports, slmp, suggestions} ], "skipped": n}.
    ping(ip)->bool, tcp_open(ip, port)->bool, read_arp()->[{ip, mac}], progress(text) optional, stop() -> True to give up early."""
    say = progress or (lambda text: None)
    stopped = stop or (lambda: False)
    pinged = {}
    say(f"Step 1 of 3: asking {end - start + 1} addresses to answer...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        futs = {pool.submit(ping, f"{prefix}.{n}"): f"{prefix}.{n}" for n in range(start, end + 1)}
        for f in concurrent.futures.as_completed(futs):
            pinged[futs[f]] = bool(f.result())
    rows = arpscan.merge(pinged, read_arp(), oui or {}, prefix + ".")
    skipped = max(0, len(rows) - MAX_HOSTS)
    rows = rows[:MAX_HOSTS]
    names = {}
    if resolve and rows:                  # the name this device announces (like a scanner's Name column); '' when it has none
        say("Reading the names of the devices...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            for r_, f in [(r_, pool.submit(resolve, r_["ip"])) for r_ in rows]:
                try:
                    names[r_["ip"]] = f.result(timeout=3) or ""
                except Exception:
                    names[r_["ip"]] = ""
    devices = []
    for i, row in enumerate(rows, 1):
        if stopped():
            break
        say(f"Step 2 of 3: looking at {row['ip']} ({i} of {len(rows)})...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ports = list(TCP_PORTS) + list(MC_PORTS)
            opened = [p for p, ok in zip(ports, pool.map(lambda p: tcp_open(row["ip"], p), ports)) if ok]
        slmp = None
        if "mitsubishi" in (row["vendor"] + row["hint"]).lower() or any(p in opened for p in MC_PORTS):
            say(f"Step 3 of 3: asking {row['ip']} for one Mitsubishi value...")
            slmp = slmp_probe.best(probe(row["ip"], ports=MC_PORTS, timeout=0.8))
        devices.append({"ip": row["ip"], "name": names.get(row["ip"], ""), "mac": row["mac"], "vendor": row["vendor"], "status": row["status"], "open_ports": opened, "slmp": slmp,
                        "suggestions": suggest(row["ip"], opened, slmp, row["hint"])})
    return {"devices": devices, "skipped": skipped}
