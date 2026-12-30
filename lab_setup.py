"""lab_setup.py -- "Set up for me" for the Test lab: fetch Node.js (Windows only), Node-RED and Grafana into the lab folder when the person has not installed them.
Everything goes into <workspace>/lab/tools, nothing is installed system-wide, nothing needs administrator rights, and the person is asked first (the screen shows what will
be downloaded and from where). Downloads are checked against the publisher's own checksum and refused if it is missing or wrong. The network and the child programs are
parameters, so the tests never touch either.
Sources: Node.js (one pinned version, NODE_VERSION) from nodejs.org, checked against its SHASUMS256.txt, Node-RED from the npm registry (npm install), Grafana OSS from dl.grafana.com (the .sha256 file beside the zip)."""
import hashlib
import os
import time
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

GRAFANA_VERSION = "11.3.0"                       # a release number to be confirmed on the first real run (see CLAUDE.md)
GRAFANA_URL = "https://dl.grafana.com/oss/release/grafana-%s.windows-amd64.zip"
NODE_VERSION = "v12.22.12"           # the M300 runs Node.js 12; pinned because Node-RED 2.2.3 crashes at start on new releases (seen on v26.15.1: util.log is not a function)
NODE_DIST = "https://nodejs.org/dist/%s/"
NODERED_SPEC = "node-red@2.2.3"       # the version the owner saw on the M300 (menu: v2.2.3, 2026-12-05); a local test must behave like the gateway, so it is pinned, not "latest"
ALLOWED_HOSTS = ("nodejs.org", "dl.grafana.com", "registry.npmjs.org")


class SetupError(Exception):
    pass


def tools_dir(base):
    return os.path.join(base, "tools")


def get_bytes(url, timeout=30, deadline_s=600):
    host = re.match(r"https://([^/]+)/", url)
    if not host or host.group(1) not in ALLOWED_HOSTS:
        raise SetupError("refused to download from " + url)
    req = urllib.request.Request(url, headers={"User-Agent": "ProtoProbe-lab"})
    end = time.monotonic() + deadline_s
    with urllib.request.urlopen(req, timeout=timeout) as r:
        parts = []
        while True:                               # read in pieces: a slow link must not keep the installer waiting for ever
            piece = r.read(1 << 20)
            if not piece:
                return b"".join(parts)
            parts.append(piece)
            if time.monotonic() > end:
                raise SetupError(f"the download of {url} took longer than {deadline_s // 60} minutes: stopped (try Set up for me in the Test lab later)")


def download(url, dest, fetch=get_bytes, say=lambda t: None):
    say("Downloading " + url)
    try:
        data = fetch(url)
    except SetupError:
        raise
    except Exception as exc:                      # URLError, HTTPError (a 404 means the file is not there), timeouts
        raise SetupError(f"could not download {url}: {getattr(exc, 'reason', exc)}") from None
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)
    return data


def check_sha256(data, expected_line, name):
    """expected_line is a SHASUMS file (several 'hash  name' lines) or a single hash; raises when it does not match or is not there."""
    want = ""
    for line in str(expected_line).splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name:
            want = parts[0]
    if not want and len(str(expected_line).split()) == 1:
        want = str(expected_line).strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", want or ""):
        raise SetupError(f"no checksum found for {name}: the download is refused")
    if hashlib.sha256(data).hexdigest().lower() != want.lower():
        raise SetupError(f"the checksum of {name} does not match: the download is refused and deleted")


def safe_extract(zip_path, dest):
    """Unzip, refusing any entry that would land outside dest."""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = os.path.realpath(os.path.join(dest, info.filename))
            if target != root and not target.startswith(root + os.sep):
                raise SetupError("the archive holds a file outside its folder: refused")
        z.extractall(dest)


def run_hidden(cmd, cwd, env=None, timeout=900):
    """-> (exit code, last lines of output). The window stays hidden on Windows (hidden_subprocess_kwargs)."""
    import protoprobe
    p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, **protoprobe.hidden_subprocess_kwargs())
    return p.returncode, p.stdout.decode("utf-8", "replace")[-1500:]


# ---- Node.js (Windows only: elsewhere the person's own node is used) -------------------------------------------------------------

def lab_node(base):
    """The pinned node.exe in the lab folder, or "". Another version left by an earlier setup does not count."""
    exe = os.path.join(tools_dir(base), "node", f"node-{NODE_VERSION}-win-x64", "node.exe")
    return exe if os.path.exists(exe) else ""


def setup_node(base, say=lambda t: None, fetch=get_bytes):
    say(f"Node.js {NODE_VERSION} (the version Node-RED 2.2.3 is used with on the M300)...")
    name = f"node-{NODE_VERSION}-win-x64.zip"
    try:
        sums = fetch(NODE_DIST % NODE_VERSION + "SHASUMS256.txt").decode("utf-8", "replace")
    except SetupError:
        raise
    except Exception as exc:
        raise SetupError(f"could not read the Node.js checksum file: {getattr(exc, 'reason', exc)}") from None
    dest = os.path.join(tools_dir(base), "downloads", name)
    data = download(NODE_DIST % NODE_VERSION + name, dest, fetch, say)
    try:
        check_sha256(data, sums, name)
    except SetupError:
        os.remove(dest)
        raise
    say("Unpacking Node.js...")
    safe_extract(dest, os.path.join(tools_dir(base), "node"))
    os.remove(dest)
    exe = lab_node(base)
    if not exe:
        raise SetupError("Node.js was unpacked but node.exe was not found")
    return exe


# ---- Node-RED ---------------------------------------------------------------------------------------------------------------------

def lab_red_js(base, platform=None):
    """The lab's Node-RED, or "". On Windows it counts only with the pinned Node.js beside it, so an earlier setup on a newer Node.js is offered again."""
    p = os.path.join(tools_dir(base), "nodered", "node_modules", "node-red", "red.js")
    if (platform or sys.platform).startswith("win") and not lab_node(base):
        return ""
    return p if os.path.exists(p) else ""


def npm_cli_for(node_exe):
    """node.exe from the Windows zip has npm beside it; elsewhere ask the PATH."""
    cand = os.path.join(os.path.dirname(node_exe), "node_modules", "npm", "bin", "npm-cli.js")
    return [node_exe, cand] if os.path.exists(cand) else None


def setup_nodered(base, say=lambda t: None, fetch=get_bytes, run=run_hidden, which=shutil.which, platform=None):
    """-> the node program to start it with. Raises SetupError in words."""
    windows = (platform or sys.platform).startswith("win")
    if windows:                                       # never the PC's own node: it may be too new for Node-RED 2.2.3
        node = lab_node(base) or setup_node(base, say, fetch)
    else:
        node = which("node") or ""
        if not node:
            raise SetupError("Node.js is not installed. Install Node.js (nodejs.org) and press Set up again.")
    npm = npm_cli_for(node) or ([which("npm")] if which("npm") else None)
    if not npm:
        raise SetupError("npm was not found next to Node.js")
    prefix = os.path.join(tools_dir(base), "nodered")
    os.makedirs(prefix, exist_ok=True)
    say("Installing Node-RED with npm (a few minutes; about 100 MB)...")
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(node) + os.pathsep + env.get("PATH", "")
    code, tail = run(npm + ["install", "--prefix", prefix, "--no-audit", "--no-fund", "--loglevel=error", NODERED_SPEC], prefix, env)
    if code != 0 or not lab_red_js(base, platform):
        raise SetupError("npm could not install Node-RED. Last output:\n" + tail.strip())
    return node


# ---- Grafana (Windows zip) -----------------------------------------------------------------------------------------------------------

def lab_grafana(base):
    d = os.path.join(tools_dir(base), "grafana")
    for root, _dirs, files in os.walk(d):
        if os.path.basename(root) == "bin" and "grafana-server.exe" in files:
            return os.path.join(root, "grafana-server.exe")
    return ""


def setup_grafana(base, say=lambda t: None, fetch=get_bytes, platform=None, version=GRAFANA_VERSION):
    if not (platform or sys.platform).startswith("win"):
        raise SetupError("The automatic Grafana download is only built for Windows. Install Grafana from grafana.com.")
    url = GRAFANA_URL % version
    name = url.rsplit("/", 1)[1]
    dest = os.path.join(tools_dir(base), "downloads", name)
    data = download(url, dest, fetch, say)
    try:
        sha = fetch(url + ".sha256").decode("utf-8", "replace")
        check_sha256(data, sha, name)
    except SetupError:
        os.remove(dest)
        raise
    except Exception as exc:
        os.remove(dest)
        raise SetupError(f"could not read Grafana's checksum file: {getattr(exc, 'reason', exc)}") from None
    say("Unpacking Grafana (this takes a minute)...")
    safe_extract(dest, os.path.join(tools_dir(base), "grafana"))
    os.remove(dest)
    exe = lab_grafana(base)
    if not exe:
        raise SetupError("Grafana was unpacked but grafana-server.exe was not found")
    return exe
