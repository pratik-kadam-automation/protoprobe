"""wireshark_tools.py -- open the real Wireshark on the adapter that talks to the PLC, already capturing, with a capture filter for that PLC.
ProtoProbe never installs Wireshark or Npcap (their licences): if Wireshark is not there, the screen says where to get it. Only options from Wireshark's own manual
page are used (-i interface, -k start capturing now, -f capture filter). The command is an argument list, never a shell string."""
import os
import re
import shutil
import subprocess
import sys

IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
NAME_RE = re.compile(r"^[\x20-\x7e]{1,120}$")
DOWNLOAD_HINT = "Wireshark is not installed. Get it from wireshark.org (the installer includes the capture driver, Npcap), then press this button again."


def candidate_paths(platform=None, env=None):
    platform, env = platform or sys.platform, env if env is not None else os.environ
    if platform.startswith("win"):
        roots = [env.get("ProgramFiles", r"C:\Program Files"), env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        return [os.path.join(r, "Wireshark", "Wireshark.exe") for r in roots if r]
    return ["/usr/bin/wireshark", "/usr/local/bin/wireshark", "/Applications/Wireshark.app/Contents/MacOS/Wireshark"]


def find_wireshark(which=shutil.which, exists=os.path.exists, platform=None, env=None):
    """The path of the Wireshark program or None. PATH first, then where its installer puts it."""
    return which("wireshark") or next((p for p in candidate_paths(platform, env) if exists(p)), None)


INTERFACE_RE = re.compile(r"^\s*(\d+)\.\s+(\S+)(?:\s+\((.*)\))?\s*$")


def parse_interfaces(text):
    """The output of `tshark -D` -> [{number, device, name}]: e.g. `5. \\Device\\NPF_{GUID} (Wi-Fi)` -> number "5", the device, the Windows friendly name "Wi-Fi".
    Lines that are not interfaces are skipped. Parsed from a real listing of a Windows laptop (see tests, synthetic GUIDs)."""
    out = []
    for line in str(text or "").splitlines():
        m = INTERFACE_RE.match(line)
        if m:
            out.append({"number": m.group(1), "device": m.group(2), "name": m.group(3) or ""})
    return out


def resolve_interface(adapter, interfaces):
    """The interface NUMBER for an adapter name from ProtoProbe's list ('Wi-Fi', 'Ethernet', ...): an exact friendly-name match (not just 'starts with':
    'Local Area Connection' and 'Local Area Connection* 1' are different adapters), else None."""
    wanted = str(adapter or "").strip().lower()
    return next((i["number"] for i in interfaces if wanted and i["name"].strip().lower() == wanted), None)


def list_interfaces(wireshark, runner=subprocess.run, hidden_kwargs=None):
    """Ask Wireshark's own tshark (same folder as Wireshark.exe) for its capture interfaces. [] when it cannot be run."""
    folder = os.path.dirname(wireshark)
    tshark = next((p for p in (os.path.join(folder, "tshark.exe"), os.path.join(folder, "tshark")) if os.path.exists(p)), None) or shutil.which("tshark")
    if not tshark:
        return []
    try:
        res = runner([tshark, "-D"], capture_output=True, text=True, timeout=15, **(hidden_kwargs or {}))
    except Exception:
        return []
    return parse_interfaces(getattr(res, "stdout", "") or "")


def build_command(wireshark, adapter="", plc_ip=""):
    """-> argument list. Raises ValueError (plain message) for an adapter name or IP that does not look right."""
    cmd = [wireshark]
    if adapter:
        if not NAME_RE.match(adapter):
            raise ValueError("The adapter name has characters Wireshark cannot be given safely: pick it in Wireshark instead.")
        cmd += ["-i", adapter, "-k"]
    if plc_ip:
        parts = plc_ip.split(".")
        if not IP_RE.match(plc_ip) or any(int(p) > 255 for p in parts):
            raise ValueError("The PLC address does not look like a normal IPv4 address.")
        cmd += ["-f", f"host {plc_ip}"]
    return cmd


def launch(adapter="", plc_ip="", finder=None, popen=subprocess.Popen, hidden_kwargs=None, interfaces_fn=None):
    """Start Wireshark and return immediately (it is its own window). -> (started, message). The adapter is turned into Wireshark's own interface number
    first (`tshark -D`); when no match is found the name is passed as typed and the message says so."""
    path = (finder or find_wireshark)()
    if not path:
        return False, DOWNLOAD_HINT
    note = ""
    chosen = adapter
    if adapter:
        number = resolve_interface(adapter, (interfaces_fn or (lambda: list_interfaces(path, hidden_kwargs=hidden_kwargs)))())
        if number:
            chosen = number
        else:
            note = " (Wireshark's own list had no adapter with that name, so the name was passed as it is: pick the adapter in Wireshark if it does not capture.)"
    try:
        cmd = build_command(path, chosen, plc_ip)
    except ValueError as exc:
        return False, str(exc)
    try:
        popen(cmd, **(hidden_kwargs or {}))
    except OSError as exc:
        return False, f"Wireshark could not be started: {exc}"
    what = f"capturing on {adapter}" if adapter else "opened"
    return True, f"Wireshark {what}" + (f", only traffic with {plc_ip}" if plc_ip else "") + ". Wireshark may ask for permission to capture the first time." + note
