"""Capture mode: a small Wireshark for ONE PLC. It records the IP packets between this PC and the PLC's address, decodes the common
industrial protocols (Mitsubishi MC / SLMP, Siemens S7, Modbus TCP) and says in words why a read failed.

READ-ONLY and passive: it listens, it never sends anything and never changes a setting. On Windows it needs the program to run as
administrator (a raw socket, no Npcap or other driver); a normal user gets a clear message. Packets can be saved as a .pcap that
Wireshark opens (link type RAW IP). Parsing and analysis work on bytes and are tested without a network; only `Capture` touches a socket.
Limit: Windows may not show every OUTGOING packet on every version; the analysis says "no request seen" in that case, not "no answer".
"""
import socket
import struct
import sys
import threading
import time

PROTO_ICMP, PROTO_TCP, PROTO_UDP = 1, 6, 17
TCP_FLAGS = ((0x01, "FIN"), (0x02, "SYN"), (0x04, "RST"), (0x08, "PSH"), (0x10, "ACK"))


def parse_ipv4(data, ts=None):
    """A decoded packet dict, or None if the bytes are not an IPv4 packet."""
    if len(data) < 20 or data[0] >> 4 != 4:
        return None
    ihl = (data[0] & 0x0F) * 4
    total = struct.unpack("!H", data[2:4])[0]
    proto = data[9]
    pkt = {"ts": ts if ts is not None else time.time(), "src": socket.inet_ntoa(data[12:16]), "dst": socket.inet_ntoa(data[16:20]),
           "proto": proto, "raw": bytes(data[:total] if 0 < total <= len(data) else data), "payload": b"", "sport": None, "dport": None,
           "flags": "", "icmp": None, "seq": None, "ack": None, "win": None}
    body = data[ihl:total if 0 < total <= len(data) else len(data)]
    if proto == PROTO_TCP and len(body) >= 20:
        pkt["sport"], pkt["dport"] = struct.unpack("!HH", body[:4])
        off = (body[12] >> 4) * 4
        pkt["flags"] = "+".join(name for bit, name in TCP_FLAGS if body[13] & bit)
        pkt["seq"], pkt["ack"] = struct.unpack("!II", body[4:12])
        pkt["win"] = struct.unpack("!H", body[14:16])[0]
        pkt["payload"] = bytes(body[off:])
    elif proto == PROTO_UDP and len(body) >= 8:
        pkt["sport"], pkt["dport"] = struct.unpack("!HH", body[:4])
        pkt["payload"] = bytes(body[8:])
    elif proto == PROTO_ICMP and len(body) >= 2:
        pkt["icmp"] = (body[0], body[1])
        pkt["payload"] = bytes(body[8:])
    return pkt


# ---- protocol decoders: payload bytes -> short text ("" when not this protocol) --------------------------------------------------

def decode_slmp(p):
    if len(p) >= 15 and p[:2] == b"\x50\x00":
        cmd = struct.unpack("<H", p[11:13])[0] if len(p) >= 13 else 0
        return f"MC request, command 0x{cmd:04X}" + (" (batch read)" if cmd == 0x0401 else "")
    if len(p) >= 11 and p[:2] == b"\xD0\x00":
        end = struct.unpack("<H", p[9:11])[0]
        return "MC reply, OK" if end == 0 else f"MC reply, END CODE 0x{end:04X} (the PLC refused the request)"
    return ""


def decode_s7(p):
    if len(p) < 7 or p[0] != 3:
        return ""
    cotp = p[5]
    if p[4] and p[5] == 0xE0:
        return "S7 connection request (COTP)"
    if p[5] == 0xD0:
        return "S7 connection confirm (COTP): the PLC accepted the connection"
    if len(p) >= 17 and p[7] == 0x32:
        rosctr = p[8]
        if rosctr == 1:
            func = p[17] if len(p) > 17 else None
            return "S7 job" + {0xF0: " (setup communication)", 0x04: " (read)", 0x05: " (write)"}.get(func, "")
        if rosctr == 3 and len(p) >= 19:
            ecls, ecode = p[17], p[18]
            return "S7 ack, OK" if (ecls, ecode) == (0, 0) else f"S7 ack, ERROR class 0x{ecls:02X} code 0x{ecode:02X}"
    return f"S7/TPKT frame (COTP type 0x{cotp:02X})"


def decode_modbus(p):
    if len(p) >= 8 and p[2:4] == b"\x00\x00" and struct.unpack("!H", p[4:6])[0] == len(p) - 6:
        func = p[7]
        if func & 0x80:
            return f"Modbus exception reply, function {func & 0x7F}, code {p[8] if len(p) > 8 else '?'}"
        return f"Modbus, function {func}"
    return ""


# ---- field-by-field breakdown (Wireshark's left-pane tree, in words) for the three protocols this tool actually decodes -------------
# Deliberately NOT built for anything else (TLS, QUIC, plain TCP/UDP ...): rebuilding Wireshark's general Ethernet/IP/TCP dissector tree
# for every protocol is out of scope (see the module docstring and capture_screen's own explanation to the owner). The byte layouts below
# are the ones this tool already sends/parses and tests elsewhere (slmp_probe.read_frame/parse_reply, modbus_scan.FUNCTIONS/EXCEPTIONS,
# the ROSCTR/function-code names decode_s7 above already uses) -- nothing here is a new guess at a PLC protocol's wire format, except
# the plain S7comm header field NAMES (redundancy id, PDU reference, parameter/data length), which follow the widely documented S7comm
# layout but are NOT exercised by this tool's own S7 driver (that goes through python-snap7, which hides the wire format). S7 "item"
# level detail (which DB/address a read or write names) is NOT decoded: the exact transport-size and area-code byte values are not
# confirmed anywhere in this repo, and a wrong guess there would be worse than nothing.

S7_ROSCTR = {1: "Job", 2: "Ack", 3: "Ack-Data", 7: "Userdata"}
S7_FUNCTIONS = {0xF0: "Setup communication", 0x04: "Read Var", 0x05: "Write Var"}
MC_DEVICE_NAMES = {0xA8: "D (data register)"}            # the only device code this tool's own SLMP frame (slmp_probe.read_frame) actually sends and tests


def ip_header_fields(pkt):
    """The IP/TCP/UDP header fields already decoded into `pkt`, Wireshark-tree style (a short summary, not a byte-for-byte re-parse)."""
    lines = ["Internet Protocol Version 4", f"  Source: {pkt['src']}", f"  Destination: {pkt['dst']}"]
    if pkt["proto"] == PROTO_TCP:
        lines += ["Transmission Control Protocol", f"  Source port: {pkt['sport']}", f"  Destination port: {pkt['dport']}",
                  f"  Sequence number: {pkt['seq']}", f"  Acknowledgment number: {pkt['ack']}", f"  Window: {pkt['win']}",
                  f"  Flags: {pkt['flags'] or '(none)'}"]
    elif pkt["proto"] == PROTO_UDP:
        lines += ["User Datagram Protocol", f"  Source port: {pkt['sport']}", f"  Destination port: {pkt['dport']}"]
    return lines


def mc_detail_fields(p):
    """SLMP (MC) 3E frame, field by field. Same byte layout as slmp_probe.read_frame() (the request) and slmp_probe.parse_reply()
    (the response end code) -- both already sent to and read from real/simulated PLCs elsewhere in this tool. None when p is not a 3E frame."""
    if len(p) >= 9 and p[:2] == b"\x50\x00":
        network, pc = p[2], p[3]
        io_no = struct.unpack("<H", p[4:6])[0]
        station = p[6]
        reqlen = struct.unpack("<H", p[7:9])[0]
        lines = ["MC protocol (SLMP), 3E frame -- request", "  Subheader: 0x5000 (request)", f"  Network No.: {network}", f"  PC No.: {pc}",
                 f"  Request dest. module I/O No.: 0x{io_no:04X}", f"  Request dest. module station No.: {station}", f"  Request data length: {reqlen}"]
        if len(p) >= 15:
            timer = struct.unpack("<H", p[9:11])[0]
            cmd = struct.unpack("<H", p[11:13])[0]
            sub = struct.unpack("<H", p[13:15])[0]
            lines += [f"  Monitoring timer: {timer} (x250 ms)",
                      f"  Command: 0x{cmd:04X}" + (" (batch read)" if cmd == 0x0401 else " (batch write)" if cmd == 0x1401 else ""),
                      f"  Subcommand: 0x{sub:04X}" + (" (word units)" if sub == 0x0000 else " (bit units)" if sub == 0x0001 else "")]
        if len(p) >= 21:
            head = int.from_bytes(p[15:18], "little")
            code = p[18]
            points = struct.unpack("<H", p[19:21])[0]
            lines += [f"  Head device number: {head}", f"  Device code: 0x{code:02X}" + (f" ({MC_DEVICE_NAMES[code]})" if code in MC_DEVICE_NAMES else ""),
                      f"  Number of points: {points}"]
        return lines
    if len(p) >= 11 and p[:2] == b"\xD0\x00":
        network, pc = p[2], p[3]
        io_no = struct.unpack("<H", p[4:6])[0]
        station = p[6]
        replylen = struct.unpack("<H", p[7:9])[0]
        end = struct.unpack("<H", p[9:11])[0]
        lines = ["MC protocol (SLMP), 3E frame -- response", "  Subheader: 0xD000 (response)", f"  Network No.: {network}", f"  PC No.: {pc}",
                 f"  Response dest. module I/O No.: 0x{io_no:04X}", f"  Response dest. module station No.: {station}", f"  Response data length: {replylen}",
                 f"  End code: 0x{end:04X}" + (" (normal)" if end == 0 else " (the PLC refused the request)")]
        data = p[11:11 + replylen - 2] if replylen >= 2 else b""
        if data:
            lines.append(f"  Data: {data.hex()}")
        return lines
    return None


def s7_detail_fields(p):
    """TPKT + COTP + (when present) the S7comm header, field by field. The S7comm header-field layout (ROSCTR, redundancy id, PDU
    reference, parameter/data length, error class/code) is the standard documented one; item-level address decode is deliberately
    NOT attempted here (see the note above this section). None when p is not a TPKT frame."""
    if len(p) < 7 or p[0] != 3:
        return None
    lines = ["TPKT (RFC 1006)", f"  Version: {p[0]}", f"  Length: {struct.unpack('!H', p[2:4])[0]}",
             "COTP (ISO 8073 connection-oriented transport)", f"  Length indicator: {p[4]}"]
    if p[4] and p[5] == 0xE0:
        lines.append("  PDU type: 0xE0 (Connection Request)")
        if len(p) >= 11:
            dst_ref, src_ref = struct.unpack("!HH", p[6:10])
            lines += [f"  Destination reference: {dst_ref}", f"  Source reference: {src_ref}", f"  Class/options: 0x{p[10]:02X}"]
    elif p[5] == 0xD0:
        lines.append("  PDU type: 0xD0 (Connection Confirm): the PLC accepted the connection")
        if len(p) >= 11:
            dst_ref, src_ref = struct.unpack("!HH", p[6:10])
            lines += [f"  Destination reference: {dst_ref}", f"  Source reference: {src_ref}", f"  Class/options: 0x{p[10]:02X}"]
    else:
        lines.append(f"  PDU type: 0x{p[5]:02X}")
    if len(p) >= 17 and p[7] == 0x32:
        rosctr = p[8]
        lines += ["S7comm", "  Protocol ID: 0x32", f"  ROSCTR: {rosctr} ({S7_ROSCTR.get(rosctr, 'unknown')})",
                  f"  Redundancy identification: 0x{struct.unpack('!H', p[9:11])[0]:04X}",
                  f"  PDU reference: {struct.unpack('!H', p[11:13])[0]}",
                  f"  Parameter length: {struct.unpack('!H', p[13:15])[0]}",
                  f"  Data length: {struct.unpack('!H', p[15:17])[0]}"]
        if rosctr == 1 and len(p) > 17:
            func = p[17]
            lines.append(f"  Function: 0x{func:02X} ({S7_FUNCTIONS.get(func, 'unknown')})")
        elif rosctr == 3 and len(p) >= 19:
            ecls, ecode = p[17], p[18]
            lines += [f"  Error class: 0x{ecls:02X}" + (" (no error)" if ecls == 0 else ""), f"  Error code: 0x{ecode:02X}"]
    return lines


def modbus_detail_fields(p):
    """MBAP header + PDU, field by field, reusing modbus_scan.FUNCTIONS / exception_text (the same names this tool already shows
    elsewhere). Request vs. response for functions 1-4 is told apart by frame length (a read REQUEST's PDU is always exactly 5 bytes);
    that is a best-effort guess for an unusual byte count, not a certainty -- a write seen here is another device's, never this tool's own
    (standing rule 5: ProtoProbe itself never writes to a PLC). None when p is not a Modbus TCP frame."""
    if len(p) < 8 or p[2:4] != b"\x00\x00":
        return None
    length = struct.unpack("!H", p[4:6])[0]
    if length != len(p) - 6:
        return None
    import modbus_scan
    tid = struct.unpack("!H", p[0:2])[0]
    unit = p[6]
    fn = p[7]
    lines = ["Modbus TCP", "  MBAP header", f"    Transaction identifier: {tid}", "    Protocol identifier: 0", f"    Length: {length}",
              f"    Unit identifier: {unit}", "  PDU"]
    if fn & 0x80:
        base = fn & 0x7F
        code = p[8] if len(p) > 8 else None
        lines += [f"    Function code: {fn} (exception, function {base})",
                  f"    Exception code: {code}" + (f" -- {modbus_scan.exception_text(code)}" if code is not None else "")]
        return lines
    name = modbus_scan.FUNCTIONS.get(fn, f"function {fn}")
    lines.append(f"    Function code: {fn} ({name})")
    if fn in (1, 2, 3, 4) and len(p) == 12:                                   # a read request's PDU is always exactly 5 bytes
        addr, count = struct.unpack("!HH", p[8:12])
        lines += [f"    Starting address: {addr}", f"    Quantity: {count}"]
    elif fn in (1, 2, 3, 4) and len(p) >= 9:                                  # a read response
        bytecount = p[8]
        data = p[9:9 + bytecount]
        lines.append(f"    Byte count: {bytecount}")
        if fn in (3, 4) and bytecount and bytecount % 2 == 0 and len(data) == bytecount:
            lines.append(f"    Register values: {list(struct.unpack(f'!{bytecount // 2}H', data))}")
        elif len(data) == bytecount:
            lines.append(f"    Bit values: {[(data[i // 8] >> (i % 8)) & 1 for i in range(min(bytecount * 8, 64))]}")
    elif fn in (5, 6) and len(p) >= 12:                                       # write single coil/register -- another device's, reported only
        addr, value = struct.unpack("!HH", p[8:12])
        lines += [f"    Address: {addr}", f"    Value: {value}" + (" (ON)" if fn == 5 and value == 0xFF00 else " (OFF)" if fn == 5 else "")]
    elif fn == 16 and len(p) >= 13:                                           # write multiple registers -- another device's, reported only
        addr, count, bytecount = struct.unpack("!HHB", p[8:13])
        data = p[13:13 + bytecount]
        lines += [f"    Starting address: {addr}", f"    Quantity: {count}", f"    Byte count: {bytecount}"]
        if bytecount and bytecount % 2 == 0 and len(data) == bytecount:
            lines.append(f"    Register values: {list(struct.unpack(f'!{bytecount // 2}H', data))}")
    return lines


def protocol_fields(pkt):
    """Wireshark's left-pane tree, in words: the IP/TCP/UDP header plus a field-by-field breakdown, for MC/SLMP, S7 and Modbus TCP only.
    None for anything else (TLS, plain TCP/UDP, ...) -- see the note above this section for why."""
    pl = pkt["payload"]
    for fn in (mc_detail_fields, s7_detail_fields, modbus_detail_fields):
        detail = fn(pl)
        if detail:
            return ip_header_fields(pkt) + [""] + detail
    return None


def annotate(pkt):
    """Protocol name and a short text for a packet."""
    pl = pkt["payload"]
    if pkt["icmp"]:
        t, c = pkt["icmp"]
        if (t, c) == (3, 3):
            return "ICMP", "destination port unreachable (nothing listens on that UDP port)"
        if t == 3:
            return "ICMP", f"destination unreachable (code {c})"
        return "ICMP", {8: "echo request (ping)", 0: "echo reply"}.get(t, f"type {t}")
    if pkt["proto"] == PROTO_TCP and not pl:
        return "TCP", pkt["flags"]
    for name, fn in (("MC", decode_slmp), ("S7", decode_s7), ("Modbus", decode_modbus)):
        text = fn(pl)
        if text:
            return name, text
    return ("TCP" if pkt["proto"] == PROTO_TCP else "UDP" if pkt["proto"] == PROTO_UDP else str(pkt["proto"])), f"{len(pl)} bytes"


PORT_NAMES = {53: "DNS", 67: "DHCP", 68: "DHCP", 123: "NTP", 137: "NetBIOS", 138: "NetBIOS", 1900: "SSDP", 5353: "mDNS", 80: "HTTP", 443: "TLS", 8883: "MQTT/TLS",
              1883: "MQTT", 22: "SSH", 3389: "RDP", 445: "SMB", 4840: "OPC UA", 44818: "EtherNet/IP", 47808: "BACnet", 1194: "OpenVPN"}


def label_for(pkt):
    """A short protocol label for the Protocol column: an industrial decoder first, else the well-known port, else TCP/UDP."""
    name, _text = annotate(pkt)
    if name in ("MC", "S7", "Modbus", "ICMP"):
        return name
    for port in (pkt.get("dport"), pkt.get("sport")):
        if port in PORT_NAMES:
            return PORT_NAMES[port]
    return name


def conversations(packets, local_ip, limit=12):
    """Who talked to whom: lines like '10.0.0.31  <->  this PC   S7   42 packets, 3.1 KB'. Wireshark's Statistics > Conversations, in words."""
    stats = {}
    for p in packets:
        other = p["dst"] if p["src"] == local_ip else p["src"]
        key = (other, label_for(p))
        n, b = stats.get(key, (0, 0))
        stats[key] = (n + 1, b + len(p["raw"]))
    rows = sorted(stats.items(), key=lambda kv: -kv[1][0])[:limit]
    if not rows:
        return ["No packet was seen. Start the capture, then use the network (open a page, read a PLC value). If nothing shows on a Wi-Fi adapter, run ProtoProbe as administrator."]
    return [f"{ip:<16} {lab:<12} {n} packet(s), {b / 1024:.1f} KB" for (ip, lab), (n, b) in rows] + \
           ["", "Only IPv4 to and from this PC is listed. Other devices' traffic, ARP and IPv6 are not shown (a normal Wi-Fi card does not hand those to a program: use Wireshark with Npcap for that)."]


def hexdump(raw, width=16):
    """A classic hex + text dump of the bytes of one packet (Wireshark's bottom pane), whole IP packet."""
    out = []
    for i in range(0, len(raw), width):
        chunk = raw[i:i + width]
        out.append(f"{i:04x}  {' '.join(f'{b:02x}' for b in chunk):<{width * 3}} {''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)}")
    return "\n".join(out)


def matches_filter(pkt, text, local_ip=None):
    """A simple display filter: words separated by spaces, ALL must hit. A word hits the IP address, a port number, the protocol label or the decoded text.
    Examples: '10.0.0.31', 'S7', 'port 102', 'reset', 'error'. (Not Wireshark's filter language.)"""
    words = [w for w in (text or "").lower().replace("port ", "").split() if w]
    if not words:
        return True
    name, detail = annotate(pkt)
    hay = " ".join([pkt["src"], pkt["dst"], str(pkt["sport"] or ""), str(pkt["dport"] or ""), label_for(pkt), name, detail, pkt["flags"]]).lower()
    return all(w in hay for w in words)


def tcp_health(packets):
    """-> lines about the TCP connections: retransmissions (the same data sent again = a packet was lost or the other side was too slow), resets,
    zero-window (the receiver says 'stop sending') and how long the connection setup took. Counts only what the bytes show."""
    seen, retrans, resets, zero = set(), 0, 0, 0
    syn_at, setup = {}, []
    for p in packets:
        if p["proto"] != PROTO_TCP or p["seq"] is None:
            continue
        key = (p["src"], p["sport"], p["dst"], p["dport"])
        if p["payload"] or "SYN" in p["flags"] or "FIN" in p["flags"]:
            sig = (key, p["seq"], len(p["payload"]), p["flags"])
            if sig in seen:
                retrans += 1
            seen.add(sig)
        if "RST" in p["flags"]:
            resets += 1
        if p["win"] == 0 and "RST" not in p["flags"] and "SYN" not in p["flags"]:
            zero += 1
        if p["flags"] == "SYN":
            syn_at[key] = p["ts"]
        elif "SYN" in p["flags"] and "ACK" in p["flags"]:
            t0 = syn_at.get((p["dst"], p["dport"], p["src"], p["sport"]))
            if t0 is not None:
                setup.append((p["ts"] - t0) * 1000)
    out = []
    if retrans:
        out.append(f"TCP: {retrans} packet(s) were sent again (retransmission): the network is losing packets, or the other side answers too slowly. A wired cable and a short path usually fix this; on Wi-Fi check the signal.")
    if resets:
        out.append(f"TCP: {resets} reset(s): a side closed or refused the connection abruptly (wrong port, the PLC has no free connection, or a firewall).")
    if zero:
        out.append(f"TCP: {zero} 'window 0' packet(s): a receiver told the sender to wait (it is overloaded).")
    if setup:
        out.append(f"TCP connection set-up took {min(setup):.0f} to {max(setup):.0f} ms ({len(setup)} connection(s)).")
    return out


def reply_times(packets, local_ip):
    """Milliseconds from a request this PC sent (a packet with data) to the next packet WITH data coming back from the same address and port.
    -> (count, average_ms, worst_ms) or None. Pairing by order, not by protocol id, so it is a fair estimate, not an exact figure."""
    pending, times = {}, []
    for p in packets:
        if not p["payload"]:
            continue
        if p["src"] == local_ip:
            pending[(p["dst"], p["dport"])] = p["ts"]
        else:
            t0 = pending.pop((p["src"], p["sport"]), None)
            if t0 is not None:
                times.append((p["ts"] - t0) * 1000)
    if not times:
        return None
    return len(times), sum(times) / len(times), max(times)


def line(pkt, local_ip, t0):
    name, text = annotate(pkt)
    name = label_for(pkt)
    arrow = "->" if pkt["src"] == local_ip else "<-"
    ports = f"{pkt['sport']}>{pkt['dport']}" if pkt["sport"] is not None else ""
    flags = f" [{pkt['flags']}]" if pkt["flags"] and name not in ("TCP",) else ""
    return f"{pkt['ts'] - t0:8.3f}  {arrow} {name:6} {ports:12}{flags} {text}"


# ---- analysis: what do the packets say about why a read failed? --------------------------------------------------------------------

def analyze(packets, local_ip, plc_ip):
    """Plain-words findings from the packets between local_ip and plc_ip. Returns a list of lines."""
    mine = [p for p in packets if p["src"] == local_ip and p["dst"] == plc_ip]
    theirs = [p for p in packets if p["src"] == plc_ip and p["dst"] == local_ip]
    out = []
    if not mine and not theirs:
        return ["No packet to or from the PLC was seen. Start the capture first, then press Read (or Start in ProtoProbe). If nothing shows even "
                "then, ProtoProbe is not sending (a wrong IP) or this PC's adapter was not the one captured."]
    if theirs and not mine:
        out.append("Packets from the PLC were seen but none sent by this PC: this Windows may not show outgoing packets in a capture. Do not read "
                   "'no request' as a fault.")
    syns = [p for p in mine if p["proto"] == PROTO_TCP and "SYN" in p["flags"] and "ACK" not in p["flags"]]
    synacks = [p for p in theirs if p["proto"] == PROTO_TCP and "SYN" in p["flags"] and "ACK" in p["flags"]]
    rsts = [p for p in theirs if p["proto"] == PROTO_TCP and "RST" in p["flags"]]
    for port in sorted({p["dport"] for p in syns}):
        opened = any(p["sport"] == port for p in synacks)
        reset = any(p["sport"] == port for p in rsts)
        if opened:
            out.append(f"TCP port {port}: the connection opened (the PLC accepted it).")
        elif reset:
            out.append(f"TCP port {port}: the PLC answered with a reset: it is reachable but nothing listens on that port over TCP (wrong port, or the "
                       "PLC uses UDP there).")
        else:
            out.append(f"TCP port {port}: connection attempts got NO answer at all: a firewall (on this PC, on the way, or the PLC) drops them, or "
                       "the IP/port is wrong, or the PLC's Ethernet setting is not active (Open settings not written / PLC not power-cycled).")
    udp_req = [p for p in mine if p["proto"] == PROTO_UDP]
    for port in sorted({p["dport"] for p in udp_req}):
        reply = any(p["proto"] == PROTO_UDP and p["sport"] == port for p in theirs)
        unreach = any(p["icmp"] == (3, 3) for p in theirs)
        if unreach:
            out.append(f"UDP port {port}: the PLC said 'port unreachable': nothing listens on that UDP port.")
        elif reply:
            out.append(f"UDP port {port}: the PLC replied.")
        else:
            out.append(f"UDP port {port}: requests were sent and NOTHING came back: UDP is not enabled on that port in the PLC, or a firewall drops the "
                       "reply (for UDP the reply returns to a different port of this PC, so a rule for the program may be needed).")
    for p in theirs:
        name, text = annotate(p)
        if "END CODE" in text or "ERROR" in text or "exception" in text:
            out.append(f"The PLC answered but refused: {text}.")
            break
    if any(annotate(p)[1] == "S7 connection request (COTP)" for p in mine) and not any("connection confirm" in annotate(p)[1] for p in theirs):
        out.append("S7: a connection request was sent but the PLC did not confirm it (wrong rack/slot, or the connection is blocked).")
    if any(annotate(p)[1].startswith("MC reply, OK") or annotate(p)[1] == "S7 ack, OK" or annotate(p)[1].startswith("Modbus, function") for p in theirs):
        out.append("The PLC answered a request correctly, so the network and the PLC settings are fine for that request.")
    out += tcp_health(packets)
    rt = reply_times(packets, local_ip)
    if rt:
        n, avg, worst = rt
        out.append(f"The PLC took {avg:.0f} ms on average (worst {worst:.0f} ms) to answer {n} request(s)."
                   + (" That is slow: a poll interval below this will pile up requests." if worst > 500 else ""))
    return out or ["Packets were seen, but nothing that points to a cause: send the saved capture."]


# ---- pcap file (opens in Wireshark) ------------------------------------------------------------------------------------------------

def write_pcap(path, packets):
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101))      # link type 101 = raw IP
        for p in packets:
            sec = int(p["ts"])
            f.write(struct.pack("<IIII", sec, int((p["ts"] - sec) * 1e6), len(p["raw"]), len(p["raw"])) + p["raw"])


# ---- reading a capture file (Wireshark saves pcapng by default; ProtoProbe's own Save writes classic pcap) -------------------------------------------

def _ether_to_ip(frame, linktype):
    """The IPv4 bytes of one frame, or None (not IPv4: ARP, IPv6, ...). linktype 1 = Ethernet (an 802.1Q VLAN tag is skipped), 101 / 228 = raw IPv4."""
    if linktype in (101, 228):
        return frame
    if linktype == 1 and len(frame) >= 14:
        et, off = frame[12:14], 14
        if et == b"\x81\x00" and len(frame) >= 18:
            et, off = frame[16:18], 18
        return frame[off:] if et == b"\x08\x00" else None
    return None


def read_pcap_bytes(data):
    """-> (packets, skipped, error). Understands classic pcap (either byte order, micro / nanosecond) and pcapng (Section Header, Interface Description with
    if_tsresol, Enhanced and Simple Packet blocks), link types Ethernet and raw IP. Anything that is not IPv4 is counted in `skipped`, never guessed."""
    packets, skipped = [], 0
    if len(data) < 24:
        return [], 0, "The file is too short to be a capture."
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        endian = "<" if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
        nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
        linktype = struct.unpack(endian + "I", data[20:24])[0]
        if linktype not in (1, 101, 228):
            return [], 0, f"This capture uses link type {linktype}, which ProtoProbe cannot read (it reads Ethernet and raw IP). Wi-Fi monitor-mode captures need Wireshark."
        pos = 24
        while pos + 16 <= len(data):
            sec, frac, incl, _orig = struct.unpack(endian + "IIII", data[pos:pos + 16])
            frame = data[pos + 16:pos + 16 + incl]
            pos += 16 + incl
            ip = _ether_to_ip(frame, linktype)
            pkt = parse_ipv4(ip, ts=sec + frac / (1e9 if nano else 1e6)) if ip else None
            if pkt:
                packets.append(pkt)
            else:
                skipped += 1
        return packets, skipped, ""
    if magic == b"\x0a\x0d\x0d\x0a":
        endian, pos, ifaces = "<", 0, []
        while pos + 12 <= len(data):
            btype = struct.unpack("<I", data[pos:pos + 4])[0]
            if btype == 0x0A0D0D0A:                                   # section header: the byte-order magic decides how to read the rest
                endian = "<" if data[pos + 8:pos + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            btype, blen = struct.unpack(endian + "II", data[pos:pos + 8])
            if blen < 12 or pos + blen > len(data):
                break
            body = data[pos + 8:pos + blen - 4]
            if btype == 1 and len(body) >= 8:                         # interface description
                link = struct.unpack(endian + "H", body[:2])[0]
                resol, opts = 6, body[8:]
                while len(opts) >= 4:
                    code, olen = struct.unpack(endian + "HH", opts[:4])
                    if code == 0:
                        break
                    if code == 9 and olen >= 1:
                        r = opts[4]
                        resol = (r & 0x7F) if not r & 0x80 else None  # a power-of-two resolution is not supported: leave the time at 0
                    opts = opts[4 + ((olen + 3) & ~3):]
                ifaces.append((link, resol))
            elif btype == 6 and len(body) >= 20:                      # enhanced packet block
                iface, hi, lo, cap, _orig = struct.unpack(endian + "IIIII", body[:20])
                link, resol = ifaces[iface] if iface < len(ifaces) else (1, 6)
                ts = ((hi << 32) | lo) / (10 ** resol) if resol is not None else 0.0
                ip = _ether_to_ip(body[20:20 + cap], link)
                pkt = parse_ipv4(ip, ts=ts) if ip else None
                if pkt:
                    packets.append(pkt)
                else:
                    skipped += 1
            elif btype == 3 and ifaces:                               # simple packet block (no timestamp)
                ip = _ether_to_ip(body[4:], ifaces[0][0])
                pkt = parse_ipv4(ip, ts=0.0) if ip else None
                if pkt:
                    packets.append(pkt)
                else:
                    skipped += 1
            pos += blen
        return packets, skipped, ""
    return [], 0, "This is not a pcap or pcapng file."


def load_capture(path):
    try:
        with open(path, "rb") as f:
            data = f.read(300_000_000)
    except OSError as exc:
        return [], 0, f"Could not open the file: {exc}"
    return read_pcap_bytes(data)


def guess_local_ip(packets, plc_ip):
    """Which address is 'this PC' in a file captured elsewhere: the most frequent peer of the PLC. None when the PLC is not in the file."""
    peers = {}
    for p in packets:
        if p["src"] == plc_ip:
            peers[p["dst"]] = peers.get(p["dst"], 0) + 1
        elif p["dst"] == plc_ip:
            peers[p["src"]] = peers.get(p["src"], 0) + 1
    return max(peers, key=peers.get) if peers else None


# ---- the live capture (the only part that touches a socket) --------------------------------------------------------------------

def is_admin():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    import os
    return os.geteuid() == 0


def local_ip_for(plc_ip):
    """The address of this PC's adapter that routes to the PLC."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((plc_ip, 9))
        return s.getsockname()[0]
    finally:
        s.close()


class Capture:
    """start() -> None or an error text in words; packets to/from plc_ip are appended to self.packets (and passed to on_packet)."""

    def __init__(self, plc_ip=None, on_packet=None, local_ip=None, any_host=False):
        """plc_ip: keep only packets to / from it. any_host=True keeps every IPv4 packet the adapter delivers (local_ip chooses the adapter, as in
        Wireshark's interface list; without it the adapter that routes to plc_ip is used)."""
        self.plc_ip, self.on_packet, self.any_host, self._chosen_ip = plc_ip, on_packet, any_host, local_ip
        self.packets, self.local_ip, self.t0 = [], None, time.time()
        self._sock, self._stop, self._thread = None, threading.Event(), None

    def start(self):
        if not is_admin():
            return ("Capture needs the program to run as administrator (right-click ProtoProbe.exe > Run as administrator). "
                    "Without that, use the Connection doctor.")
        try:
            self.local_ip = self._chosen_ip or local_ip_for(self.plc_ip)
            if sys.platform.startswith("win"):
                s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
                s.bind((self.local_ip, 0))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
                s.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
                self._ethernet = False
            else:                                                       # Linux (testing, or a Linux laptop): needs root
                s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(3))
                self._ethernet = True
            s.settimeout(0.5)
        except Exception as exc:
            return f"Capture could not start: {exc}"
        self._sock = s
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return None

    def _loop(self):
        while not self._stop.is_set():
            try:
                data = self._sock.recv(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            if self._ethernet:
                if len(data) < 14 or data[12:14] != b"\x08\x00":
                    continue
                data = data[14:]
            pkt = parse_ipv4(data)
            if pkt and (self.any_host or self.plc_ip in (pkt["src"], pkt["dst"])):
                self.packets.append(pkt)
                if self.on_packet:
                    self.on_packet(pkt)

    def stop(self):
        self._stop.set()
        try:
            if self._sock is not None:
                if sys.platform.startswith("win"):
                    self._sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
                self._sock.close()
        except Exception:
            pass


COVERAGE_NOTE = (
    "What a capture on this PC can see (from the Wireshark wiki pages CaptureSetup, CaptureSetup/Ethernet and CaptureSetup/WLAN): "
    "the easiest capture is the traffic to and from this PC itself. On a switched Ethernet network a switch sends other devices' traffic only to their own port, "
    "so to see a conversation between two OTHER devices (for example a PLC and a gateway) you need the switch's monitor / mirror (SPAN) port, a network tap, "
    "or to capture on one of the two machines. On Wi-Fi a normal card gives a program only the traffic of this PC (promiscuous mode is often crippled on Windows); "
    "other devices' traffic and 802.11 management frames need monitor mode, which depends on the adapter and driver and may disconnect the adapter "
    "(Windows: `netsh wlan show wirelesscapabilities`, look at 'Network monitor mode'; it needs Npcap, which ProtoProbe does not use). "
    "Only capture on a network you are allowed to capture on, and do not change cabling without permission."
)
