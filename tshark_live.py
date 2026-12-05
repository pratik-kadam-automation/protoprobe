"""tshark_live.py -- use Wireshark's own capture engine (tshark) in the background and show what it sees inside ProtoProbe's window.

ProtoProbe installs neither Wireshark nor Npcap (licences). When they are installed, tshark does the capturing and decoding (every protocol Wireshark knows);
ProtoProbe starts it, shows its packet lines, and when you press Stop reads the saved .pcap with its own verdict (why a PLC read failed).
Only options from Wireshark's manual page are used: -i interface, -n (no name lookups), -l (flush each line), -P (print the packet summary while writing),
-w file, -f capture filter. The command is an argument list, never a shell string. Every process action is a parameter, so tests use fakes."""
import queue
import re
import subprocess
import threading

import wireshark_tools

LINE_RE = re.compile(r"^\s*(\d+)\s+([\d.]+)\s+(\S+)\s+(?:→|->|→)\s+(\S+)\s+(\S+)\s+(\d+)\s*(.*)$")


def parse_line(text):
    """One line of `tshark -P` -> {no, time, src, dst, proto, length, info}, or None when it is not a packet line (a status message). Wireshark 4.x prints
    ` 4 0.000067 10.0.0.1 → 10.0.0.2 HTTP 143 GET / HTTP/1.1`; older versions print `->`."""
    m = LINE_RE.match(str(text or ""))
    if not m:
        return None
    no, t, src, dst, proto, length, info = m.groups()
    return {"no": int(no), "time": float(t), "src": src, "dst": dst, "proto": proto, "length": int(length), "info": info.strip()}


def format_line(p):
    return f"{p['no']:>5} {p['time']:>9.3f}  {p['src']:<15} -> {p['dst']:<15} {p['proto']:<8} {p['length']:>5}  {p['info']}"


def build_command(tshark, interface, pcap_path, plc_ip=""):
    """-> the argument list. `interface` is Wireshark's interface NUMBER (from `tshark -D`). Raises ValueError for anything that does not look right."""
    if not re.fullmatch(r"\d{1,3}", str(interface or "")):
        raise ValueError("Wireshark's interface number is needed (it comes from `tshark -D`).")
    cmd = [tshark, "-i", str(interface), "-n", "-l", "-P", "-w", pcap_path]
    if plc_ip:
        if not wireshark_tools.IP_RE.match(plc_ip) or any(int(o) > 255 for o in plc_ip.split(".")):
            raise ValueError("The PLC address does not look like an IPv4 address.")
        cmd += ["-f", f"host {plc_ip}"]
    return cmd


def find_tshark_for_live():
    import tshark_tools
    return tshark_tools.find_tshark()


class LiveCapture:
    """tshark running in the background. `lines` is a queue of parsed packet dicts; `stderr_text()` is what tshark said (permission errors, 'Capturing on ...')."""

    def __init__(self, tshark, interface, pcap_path, plc_ip="", popen=subprocess.Popen, hidden_kwargs=None):
        self.cmd = build_command(tshark, interface, pcap_path, plc_ip)
        self.pcap_path = pcap_path
        self.lines = queue.Queue()
        self._popen, self._hidden = popen, hidden_kwargs or {}
        self.proc = None
        self._err = []
        self._threads = []

    def start(self):
        """-> '' when started, else a plain-words reason."""
        try:
            self.proc = self._popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, **self._hidden)
        except Exception as exc:
            return f"tshark could not be started: {exc}"
        for stream, sink in ((self.proc.stdout, self._read_out), (self.proc.stderr, self._read_err)):
            t = threading.Thread(target=sink, args=(stream,), daemon=True)
            t.start()
            self._threads.append(t)
        return ""

    def _read_out(self, stream):
        for raw in stream:
            p = parse_line(raw)
            if p:
                self.lines.put(p)

    def _read_err(self, stream):
        for raw in stream:
            self._err.append(raw.rstrip())

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stderr_text(self):
        return "\n".join(self._err[-20:])

    def failure(self):
        """A plain-words reason when tshark ended by itself (no admin / no Npcap / wrong interface), else ''."""
        if self.proc is None or self.running():
            return ""
        text = self.stderr_text()
        low = text.lower()
        if "permission" in low or "access is denied" in low or "you don't have permission" in low:
            return "Wireshark's capture driver refused: run ProtoProbe as administrator, or reinstall Npcap with 'Restrict to administrators' unticked.\n" + text
        return "tshark stopped by itself.\n" + (text or "No message. Is Npcap installed, and does `tshark -D` list this adapter?")

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        for t in self._threads:
            t.join(timeout=1)
