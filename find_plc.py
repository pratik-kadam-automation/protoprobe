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
import time
import re

import arpscan
import slmp_probe

TCP_PORTS = (102, 502, 4840, 44818)
MC_PORTS = (1025, 1388, 4999, 5000, 5001, 5002, 5003, 5004, 5005, 5006, 5007, 5008, 5009, 5010)
# Ports ProtoProbe can find but has NO reader for (from the We-Con HMI protocol pages; TCP connect only, none tried on the real brand). The label is a hint.
OTHER_PORTS = {2004: "LS XGK (FEnet)", 2404: "IEC 60870-5-104", 3004: "Hitachi EHV", 3005: "Hitachi EHV", 3006: "Hitachi EHV", 3007: "Hitachi EHV",
               9600: "Omron FINS", 11740: "CODESYS V3", 12939: "Inovance H5U", 32769: "Panasonic FP (MEWTOCOL)", 33818: "We-Con LX6V", 48898: "Beckhoff TwinCAT"}
EXTRA_SERVICES = (("http", 80, "HTTP"), ("https", 443, "HTTPS"), ("ftp", 21, "FTP"), ("ssh", 22, "SSH"), ("rdp", 3389, "RDP"), ("vnc", 5900, "VNC"))   # like a scanner's "Resources" tab
SPEED_WORKERS = {1: 8, 2: 16, 3: 32, 4: 64, 5: 128}      # the "Scanning speed" slider: how many addresses are asked at the same time
DEFAULT_OPTIONS = {"speed": 3, "accurate": False, "services": [], "custom_ports": "", "web_titles": False}
MAX_HOSTS = 1024                     # stop looking at devices after this many (the rest is said, not hidden)
MAX_ADDRESSES = 4096                 # the most addresses one search may ask


def prefix_of(ip):
    """'a.b.c.d' -> 'a.b.c' (the /24 to sweep) or None."""
    parts = str(ip or "").split(".")
    if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return ".".join(parts[:3])
    return None


def parse_ranges(text):
    """'x.y.z.1-100, x.y.z.200' -> the addresses in order, without repeats. Also 'a.b.c.d-a.b.c.e' and 'a.b.c' (that whole .1 to .254).
    ValueError says in words what is wrong."""
    def number(ip):
        parts = ip.split(".")
        if len(parts) != 4 or not all(p.isdigit() and int(p) <= 255 for p in parts):
            raise ValueError(f"'{ip}' is not an IP address. Example: the first three numbers, then .1-100")
        return sum(int(p) << shift for p, shift in zip(parts, (24, 16, 8, 0)))

    found = {}
    for item in re.split(r"[,;\s]+", str(text or "").strip()):
        if not item:
            continue
        first, dash, last = item.partition("-")
        if not dash and len(first.split(".")) == 3:
            first, last, dash = first + ".1", first + ".254", "-"
        a = number(first)
        b = a
        if dash:
            b = number(last) if "." in last else number(first.rsplit(".", 1)[0] + "." + last)
        if b < a:
            raise ValueError(f"'{item}' ends before it starts.")
        if len(found) + b - a >= MAX_ADDRESSES:
            raise ValueError(f"That is more than {MAX_ADDRESSES} addresses. Search a smaller range.")
        for n in range(a, b + 1):
            found[".".join(str((n >> shift) & 255) for shift in (24, 16, 8, 0))] = True
    if not found:
        raise ValueError("Type the addresses to search, for example the first three numbers, then .1-254.")
    return list(found)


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
    seen = {}
    for p in open_ports:
        if p in OTHER_PORTS:
            seen.setdefault(OTHER_PORTS[p], p)                    # one line per brand, however many of its ports are open
    for label, p in seen.items():
        out.append({"key": None, "protocol": None, "interface": {}, "title": f"Maybe {label} (port {p} is open): found, not readable",
                    "why": "ProtoProbe has no reader for this, so it can be found but not read. An open port is a hint, not proof of the brand: check the nameplate.",
                    "can_add": False, "proven": False})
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


def custom_ports(text):
    """'8080, 9000-9002' -> [8080, 9000, 9001, 9002] (at most 20 numbers, 1-65535; anything else is ignored)."""
    out = []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip()
        try:
            if "-" in part:
                a, b = (int(x) for x in part.split("-", 1))
                out += [n for n in range(a, min(b, a + 19) + 1)]
            elif part:
                out.append(int(part))
        except ValueError:
            continue
    return [n for n in dict.fromkeys(out) if 1 <= n <= 65535][:20]


def scan(prefix, start, end, ping, tcp_open, read_arp, oui=None, probe=slmp_probe.probe, progress=None, stop=None, resolve=None, options=None, web_title=None, targets=None, pause=None):
    """-> {"devices": [ {ip, mac, vendor, status, open_ports, services, slmp, suggestions} ], "skipped": n}.
    ping(ip)->bool, tcp_open(ip, port)->bool, read_arp()->[{ip, mac}], progress(text) optional, stop() -> True to give up early.
    options (DEFAULT_OPTIONS): speed 1-5, accurate (ask twice), services (keys of EXTRA_SERVICES to try), custom_ports, web_titles (read the page title of an open
    web port with web_title(ip, port) -> text); the extra ports are listed as `services` and never change the PLC suggestions."""
    opts = dict(DEFAULT_OPTIONS, **(options or {}))
    say = progress or (lambda text: None)
    stopped = stop or (lambda: False)
    pinged = {}
    addresses = list(targets) if targets else [f"{prefix}.{n}" for n in range(start, end + 1)]

    def wait_while_paused():
        while pause and pause() and not stopped():
            time.sleep(0.1)

    def ask(ip):
        wait_while_paused()
        return False if stopped() else bool(ping(ip))
    extra = [(port, label) for key, port, label in EXTRA_SERVICES if key in opts["services"]] + [(n, f"port {n}") for n in custom_ports(opts["custom_ports"])]
    say(f"Step 1 of 3: asking {len(addresses)} addresses to answer...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=SPEED_WORKERS.get(int(opts["speed"]), 32)) as pool:
        futs = {pool.submit(ask, ip): ip for ip in addresses}
        for f in concurrent.futures.as_completed(futs):
            pinged[futs[f]] = bool(f.result())
        if opts["accurate"]:                                           # "high accuracy": a second try for every address that did not answer (slower)
            say("Asking the silent addresses a second time...")
            again = {pool.submit(ask, ip): ip for ip, ok in pinged.items() if not ok}
            for f in concurrent.futures.as_completed(again):
                pinged[again[f]] = bool(f.result())
    if targets:                                   # only addresses that were asked, whichever networks they are on
        rows = arpscan.merge(pinged, [e for e in read_arp() if e["ip"] in pinged], oui or {}, "")
    else:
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
        wait_while_paused()
        if stopped():
            break
        say(f"Step 2 of 3: looking at {row['ip']} ({i} of {len(rows)})...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ports = list(TCP_PORTS) + list(MC_PORTS) + list(OTHER_PORTS) + [p for p, _l in extra]
            found = [p for p, ok in zip(ports, pool.map(lambda p: tcp_open(row["ip"], p), ports)) if ok]
        opened = [p for p in found if p in TCP_PORTS or p in MC_PORTS or p in OTHER_PORTS]
        services = []
        for p, label in extra:
            if p in found:
                title = ""
                if opts["web_titles"] and web_title and p in (80, 443, 8080, 8443):
                    try:
                        title = web_title(row["ip"], p) or ""
                    except Exception:
                        title = ""
                services.append({"port": p, "label": label, "title": title})
        slmp = None
        if "mitsubishi" in (row["vendor"] + row["hint"]).lower() or any(p in opened for p in MC_PORTS):
            say(f"Step 3 of 3: asking {row['ip']} for one Mitsubishi value...")
            slmp = slmp_probe.best(probe(row["ip"], ports=MC_PORTS, timeout=0.8))
        devices.append({"ip": row["ip"], "name": names.get(row["ip"], ""), "mac": row["mac"], "vendor": row["vendor"], "status": row["status"], "open_ports": opened, "services": services, "slmp": slmp,
                        "suggestions": suggest(row["ip"], opened, slmp, row["hint"])})
    return {"devices": devices, "skipped": skipped}
