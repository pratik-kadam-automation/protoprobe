"""netstat_tools.py -- the connection-state view: which TCP connections this PC has right now, to whom, in what state, and which program owns them.

Read-only. Windows: `netstat -ano` plus `tasklist /FO CSV /NH` for the program names. Linux / macOS: `ss -tanH` (Linux). The point is the PLC question:
'is the connection ESTABLISHED, stuck in SYN_SENT (nothing answers), or refused?' Parsers work on text, so tests use captured samples; every process call is a parameter."""
import csv
import io
import re
import subprocess
import sys

STATE_WORDS = {
    "ESTABLISHED": "connected, data can flow",
    "SYN_SENT": "this PC asked to connect and nothing has answered yet (wrong IP or port, a firewall drops it, or the cable / network)",
    "SYN_RECEIVED": "a connection is being set up from the other side",
    "SYN_RECV": "a connection is being set up from the other side",
    "LISTENING": "waiting for connections (this PC is the server)",
    "LISTEN": "waiting for connections (this PC is the server)",
    "TIME_WAIT": "just closed normally, kept for a moment",
    "CLOSE_WAIT": "the other side closed it and this program has not closed its end yet",
    "FIN_WAIT_1": "closing", "FIN_WAIT_2": "closing", "FIN-WAIT-1": "closing", "FIN-WAIT-2": "closing",
    "LAST_ACK": "closing", "CLOSING": "closing", "CLOSED": "closed",
}
WINDOWS_STATES = {"ESTABLISHED", "SYN_SENT", "SYN_RECEIVED", "LISTENING", "TIME_WAIT", "CLOSE_WAIT", "FIN_WAIT_1", "FIN_WAIT_2", "LAST_ACK", "CLOSING"}


def split_endpoint(text):
    """'10.0.0.5:502' or '[::1]:80' or '*:*' -> (host, port)."""
    text = str(text or "").strip()
    if text.startswith("["):
        host, _, port = text[1:].partition("]:")
        return host, port
    host, _, port = text.rpartition(":")
    return host, port


def parse_netstat_windows(text):
    """`netstat -ano` -> [{proto, local, remote, state, pid}] (TCP rows only)."""
    rows = []
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[0].upper() == "TCP" and parts[3].upper() in WINDOWS_STATES:
            rows.append({"proto": "TCP", "local": parts[1], "remote": parts[2], "state": parts[3].upper(), "pid": parts[4], "process": ""})
    return rows


def parse_tasklist(text):
    """`tasklist /FO CSV /NH` -> {pid: image name}."""
    out = {}
    for rec in csv.reader(io.StringIO(str(text or ""))):
        if len(rec) >= 2 and rec[1].isdigit():
            out[rec[1]] = rec[0]
    return out


SS_PROC_RE = re.compile(r'users:\(\("([^"]+)",pid=(\d+)')


def parse_ss(text):
    """`ss -tanp` (no header) -> rows. State, Recv-Q, Send-Q, Local, Peer, [users:(("name",pid=N,fd=M))]."""
    rows = []
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0] in ("State", "Netid"):
            continue
        state = parts[0].upper().replace("-", "_")
        state = {"ESTAB": "ESTABLISHED", "LISTEN": "LISTENING", "SYN_RECV": "SYN_RECEIVED"}.get(state, state)
        m = SS_PROC_RE.search(line)
        rows.append({"proto": "TCP", "local": parts[3], "remote": parts[4], "state": state, "pid": m.group(2) if m else "", "process": m.group(1) if m else ""})
    return rows


def read_connections(platform=None, runner=subprocess.run, hidden_kwargs=None):
    """-> (rows, error). Runs the read-only listing command of this system."""
    platform = platform or sys.platform
    kw = hidden_kwargs or {}
    try:
        if platform.startswith("win"):
            res = runner(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20, **kw)
            rows = parse_netstat_windows(res.stdout)
            try:
                names = parse_tasklist(runner(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20, **kw).stdout)
            except Exception:
                names = {}
            for r in rows:
                r["process"] = names.get(r["pid"], "")
            return rows, ""
        res = runner(["ss", "-tanp"], capture_output=True, text=True, timeout=20, **kw)
        return parse_ss(res.stdout), ""
    except FileNotFoundError:
        return [], "The system program that lists connections (netstat / ss) was not found."
    except Exception as exc:
        return [], f"The connection list could not be read: {exc}"


def explain(state):
    return STATE_WORDS.get(str(state or "").upper(), "")


def matches(row, words="", plc_ip=""):
    """Words filter (all must appear) plus an optional 'only this PLC' address."""
    hay = " ".join((row["local"], row["remote"], row["state"], row["pid"], row["process"])).lower()
    if plc_ip and split_endpoint(row["remote"])[0] != plc_ip and split_endpoint(row["local"])[0] != plc_ip:
        return False
    return all(w in hay for w in str(words or "").lower().split())


def plc_verdict(rows, plc_ip):
    """Plain words about this PLC from the current connection table."""
    mine = [r for r in rows if split_endpoint(r["remote"])[0] == plc_ip]
    if not mine:
        return f"No TCP connection to {plc_ip} right now. If a read is running over UDP (Mitsubishi on UDP), that is normal: UDP has no connections. Otherwise the read has not started or already finished."
    out = []
    for r in mine:
        out.append(f"{r['remote']}: {r['state']} ({explain(r['state'])})" + (f", program {r['process']}" if r["process"] else ""))
    stuck = [r for r in mine if r["state"] == "SYN_SENT"]
    if stuck:
        out.append("A connection stuck in SYN_SENT means the PLC never answered: check the IP and port, the subnet, a firewall and the cable (the Connection doctor and Capture traffic show more).")
    return "\n".join(out)


def parse_port_users(netstat_text, port):
    """`netstat -ano` -> ([(proto, address, pid)] that hold the port open, {pid: number of connections to or from it}). Closed connections (pid 0) are left out."""
    holders, using = [], {}
    for line in str(netstat_text or "").splitlines():
        p = line.split()
        if len(p) < 4 or p[0] not in ("TCP", "UDP") or not p[-1].isdigit():
            continue
        pid = int(p[-1])
        here, there = p[1].rsplit(":", 1)[-1] == str(port), p[2].rsplit(":", 1)[-1] == str(port)
        if here and (p[0] == "UDP" or p[2].endswith(":0")):              # a listener's other side is 0.0.0.0:0, in every Windows language
            holders.append((p[0], p[1].rsplit(":", 1)[0], pid))
        elif (here or there) and pid:
            using[pid] = using.get(pid, 0) + 1
    return holders, using


def parse_services(text):
    """`tasklist /SVC /FO CSV /NH` -> {pid: (program, 'service, service' or '')}."""
    out = {}
    for row in csv.reader(io.StringIO(str(text or ""))):
        if len(row) >= 3 and row[1].strip().isdigit():
            out[int(row[1])] = (row[0], "" if row[2].strip().upper() in ("N/A", "") else row[2].strip())
    return out


def port_users(port, runner=None, hidden_kwargs=None):
    """Who uses a port of this PC, in words. Looks only: it closes nothing."""
    runner = runner or subprocess.run
    kw = hidden_kwargs or {}
    try:
        text = runner(["netstat", "-ano"], capture_output=True, text=True, timeout=20, **kw).stdout
        programs = parse_services(runner(["tasklist", "/SVC", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20, **kw).stdout)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Windows did not give the list: {exc}"
    holders, using = parse_port_users(text, port)

    def name(pid):
        program, service = programs.get(pid, ("Windows" if pid == 4 else "a program that has just ended", ""))
        return f"{program} (process {pid}" + (f", Windows service {service}" if service else "") + ")"
    lines = []
    for pid in dict.fromkeys(h[2] for h in holders):
        mine = [h for h in holders if h[2] == pid]
        only_here = all(h[1].startswith("127.") or h[1] == "[::1]" for h in mine)
        lines.append(f"Port {port} is in use: {name(pid)} holds it, {' and '.join(sorted({h[0] for h in mine}))}, " + ("for this PC only." if only_here else "open to the network too, if the firewall allows it."))
    if not holders:
        lines.append(f"Port {port} is free on this PC: no program holds it.")
    users = [f"  {name(pid)}: {n} connection(s)" for pid, n in using.items()]
    return "\n".join(lines + (["Connected through it now:"] + users if users else ["Nobody is connected through it now."] if holders else []))
