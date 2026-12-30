"""updater.py -- check for a newer ProtoProbe release, download it, check it against the release's own SHA256SUMS.txt, and start the installer.

Only the public GitHub release of this project is asked (one GET of the "latest release" page, nothing about the person or the PC is sent). The installer
is a per-user Inno Setup program, so running it again simply replaces the installed version in place: no second copy, no uninstall first.
The download is checked against SHA256SUMS.txt of the SAME release: that catches a broken or incomplete download. The build is not code-signed, so this
does not prove who made the file; it is only as trustworthy as the repository. The network functions take a `fetch` argument so tests never touch the internet.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request

OWNER_REPO = "pratik-kadam-automation/protoprobe-releases"      # public, installers only: the source repository can be private
LATEST_URL = f"https://api.github.com/repos/{OWNER_REPO}/releases/latest"
_ALLOWED_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
_SETUP_RE = re.compile(r"^ProtoProbe-Setup-(\d+)\.(\d+)\.(\d+)\.exe$")
_USER_AGENT = "ProtoProbe-update-check"
CHECK_EVERY_S = 4 * 3600          # one small GET; short enough that a new release is noticed the same day


def parse_version(text):
    """'v0.5.4' or '0.5.4' -> (0, 5, 4); None when it is not three numbers."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def _trusted(url):
    m = re.match(r"^https://([^/:]+)/", str(url or ""))
    return bool(m) and any(m.group(1) == h or m.group(1).endswith("." + h) for h in _ALLOWED_HOSTS)


def _open(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def _get_json(url):
    with _open(url) as r:
        return json.loads(r.read().decode("utf-8"))


def latest_release(fetch_json=_get_json):
    """-> {version, tag, notes, installer_name, installer_url, sums_url} for the newest release, or raises ValueError / OSError with words."""
    data = fetch_json(LATEST_URL)
    version = parse_version(data.get("tag_name"))
    if not version:
        raise ValueError("The latest release has a tag that is not a version number.")
    setup = sums = None
    size = 0
    for a in data.get("assets") or []:
        name, url = a.get("name", ""), a.get("browser_download_url", "")
        if _SETUP_RE.match(name) and _trusted(url):
            setup = (name, url)
            size = int(a.get("size") or 0)
        elif name == "SHA256SUMS.txt" and _trusted(url):
            sums = url
    if not setup or not sums:
        raise ValueError("The latest release has no installer or no SHA256SUMS.txt yet (it may still be building). Try again in a few minutes.")
    if parse_version(setup[0].split("Setup-")[1][:-4]) != version:
        raise ValueError("The installer in the latest release does not match its version tag.")
    return {"version": version, "tag": data["tag_name"], "notes": str(data.get("body") or "")[:1500],
            "installer_name": setup[0], "installer_url": setup[1], "installer_size": size, "sums_url": sums}


def check(current_version, fetch_json=_get_json):
    """The release dict when a NEWER version exists, else None."""
    cur = parse_version(current_version)
    info = latest_release(fetch_json)
    return info if cur and info["version"] > cur else None


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def expected_hash(sums_text, name):
    """The hash listed for `name` in a SHA256SUMS.txt (`<hash>  <name>` per line, with or without a * before the name); None if not listed."""
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return None


def format_size(n):
    """Bytes in the unit a person reads: '0 KB' .. '812 KB' below one megabyte, then '24.3 MB'. (KB = 1024 bytes, as Windows shows file sizes.)"""
    n = max(0, int(n or 0))
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024)) if n else 0} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def progress_text(done, total):
    """'45%  (10.9 MB of 24.3 MB)'; without a known total just '10.9 MB so far'."""
    if total:
        return f"{min(100, int(done * 100 / total))}%  ({format_size(done)} of {format_size(total)})"
    return f"{format_size(done)} so far"


def _download(url, dest, progress=None):
    with _open(url, timeout=30) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        for block in iter(lambda: r.read(1 << 16), b""):
            f.write(block)
            done += len(block)
            if progress:
                progress(done, total)


def download_verified(info, folder, progress=None, download=_download, fetch_text=None):
    """Download the installer into `folder` and check it against the release's SHA256SUMS.txt. -> the file's path. Raises ValueError when the check fails
    (the bad file is deleted); the installer is never started by this function."""
    os.makedirs(folder, exist_ok=True)
    if fetch_text is None:
        def fetch_text(url):
            with _open(url) as r:
                return r.read().decode("utf-8", "replace")
    want = expected_hash(fetch_text(info["sums_url"]), info["installer_name"])
    if not want:
        raise ValueError("SHA256SUMS.txt of this release does not list the installer, so it cannot be checked. Nothing was installed.")
    path = os.path.join(folder, info["installer_name"])
    download(info["installer_url"], path, progress)
    if sha256_of(path) != want:
        try:
            os.remove(path)
        except OSError:
            pass
        raise ValueError("The downloaded file does not match the checksum of the release (broken download?). It was deleted; nothing was installed.")
    return path


def can_self_update():
    """Only the installed Windows app: run from source (or on Linux) there is no installer to start."""
    return bool(getattr(sys, "frozen", False)) and sys.platform.startswith("win")


def installer_command(path):
    """Silent upgrade in place: close the running ProtoProbe, install over it. Does NOT ask the installer to
    restart ProtoProbe itself (no /RESTARTAPPLICATIONS): a user report showed "Failed to load Python DLL ...
    LoadLibrary: The specified module could not be found" happening specifically at that automatic relaunch,
    never on a later manual double-click of the freshly-installed exe -- consistent with the installer's
    immediate restart racing the file copy (or an antivirus on-access scan) before every file is settled on
    disk. The person is asked to reopen ProtoProbe themselves once the update finishes instead."""
    return [path, "/SILENT", "/CLOSEAPPLICATIONS"]
