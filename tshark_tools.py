"""tshark_tools.py -- use Wireshark's own command-line analyser (tshark) when it is installed, instead of copying its decoders.

Only options documented in Wireshark's manual page are used: `-r <file>` (read a capture), `-q` (no packet list), `-n` (no name lookups, so nothing goes to the
network), `-z expert` (Expert Information), `-z conv,tcp` / `-z conv,udp` (conversations), `-d tcp.port==N,<protocol>` (Decode As) and `-Y <display filter>`.
It never captures: it only reads a file ProtoProbe wrote. Every network and process action is a parameter, so tests use fakes (tshark is not installed where the tests run)."""
import os
import re
import shutil
import subprocess
import sys

DECODE_AS_RE = re.compile(r"^(tcp|udp)\.port==\d{1,5},[A-Za-z0-9_.]{1,40}$")
FILTER_RE = re.compile(r"^[\x20-\x7e]{1,200}$")


def candidate_paths(platform=None, env=None):
    platform, env = platform or sys.platform, env if env is not None else os.environ
    if platform.startswith("win"):
        roots = [env.get("ProgramFiles", r"C:\Program Files"), env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        return [os.path.join(r, "Wireshark", "tshark.exe") for r in roots if r]
    return ["/usr/bin/tshark", "/usr/local/bin/tshark", "/Applications/Wireshark.app/Contents/MacOS/tshark"]


def find_tshark(which=shutil.which, exists=os.path.exists, platform=None, env=None):
    """The path of tshark or None. Looks on PATH first, then where the Wireshark installer puts it."""
    found = which("tshark")
    if found:
        return found
    return next((p for p in candidate_paths(platform, env) if exists(p)), None)


def build_command(tshark, path, decode_as="", display_filter=""):
    """The argument list (never a shell string). Raises ValueError with a plain message for a Decode As or filter text that does not look right."""
    cmd = [tshark, "-r", path, "-q", "-n", "-z", "expert", "-z", "conv,tcp", "-z", "conv,udp"]
    decode_as = (decode_as or "").strip().replace(" ", "")
    if decode_as:
        if not DECODE_AS_RE.match(decode_as):
            raise ValueError("Decode As must look like tcp.port==5006,mbtcp (tcp or udp, the port, then the protocol name as Wireshark's Protocol column shows it).")
        cmd += ["-d", decode_as]
    display_filter = (display_filter or "").strip()
    if display_filter:
        if not FILTER_RE.match(display_filter):
            raise ValueError("The display filter has characters tshark cannot take here.")
        cmd += ["-Y", display_filter]
    return cmd


def analyse(path, tshark=None, decode_as="", display_filter="", runner=None, hidden_kwargs=None):
    """-> (text, error). text is tshark's own report (Expert Information and TCP / UDP conversations); error is a plain-words reason or ''."""
    tshark = tshark or find_tshark()
    if not tshark:
        return "", ("Wireshark is not installed here (tshark was not found). Install Wireshark from wireshark.org, or read the built-in verdict above. "
                    "ProtoProbe only reads files with it; it never starts a capture with it.")
    try:
        cmd = build_command(tshark, path, decode_as, display_filter)
    except ValueError as exc:
        return "", str(exc)
    try:
        res = (runner or subprocess.run)(cmd, capture_output=True, text=True, timeout=90, **(hidden_kwargs or {}))
    except Exception as exc:
        return "", f"tshark could not run: {exc}"
    out = (getattr(res, "stdout", "") or "").strip()
    err = (getattr(res, "stderr", "") or "").strip()
    if getattr(res, "returncode", 0) != 0 and not out:
        return "", f"tshark stopped with an error: {err[:400] or 'no message'}"
    return out + (("\n\n(tshark said: " + err[:400] + ")") if err and out else ""), ""
