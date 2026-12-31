"""prefs.py -- the few things ProtoProbe remembers about the person (not the PLC setup, that is workspace.py): whether the first-run tour was
shown (any way of closing it counts as seen) and the chosen colour scheme. A tiny JSON file next to workspace.json, in the user's own profile, never in the repository.

It must never stop the app: a missing, unreadable or newer file just means "defaults", and a write that fails is ignored.
"""
import json
import os

SCHEMA = 1
DEFAULTS = {"tour_done": False, "palette": "", "update_check": True, "last_update_check": 0.0, "update_available": "", "support_url": "", "find_options": {}, "scan_favourites": [], "scan_colours": {}, "opacity": 1.0, "font_family": "", "standard_flow": "", "send_reports": False}


def path_for(workspace_file):
    return os.path.join(os.path.dirname(workspace_file) or ".", "prefs.json")


def load(path):
    data = dict(DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and raw.get("schema", 0) <= SCHEMA:
            for key, default in DEFAULTS.items():
                if isinstance(raw.get(key), type(default)):         # the right kind of value only (a damaged file never breaks the app)
                    data[key] = raw[key]
    except (OSError, ValueError):
        pass
    return data


def save(path, data):
    """True if written. Never raises."""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"schema": SCHEMA, **{k: (data.get(k, v) if isinstance(data.get(k, v), type(v)) else v) for k, v in DEFAULTS.items()}}, f, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def dashboard_default(path):
    """The dashboard address to prefill: the one remembered in prefs.json, else the PROTOPROBE_DASHBOARD environment variable (set per laptop, never in the repository), else ''."""
    saved = load(path)["support_url"] if path else ""
    return saved or os.environ.get("PROTOPROBE_DASHBOARD", "").strip()


def remember_dashboard(path, address):
    """Remember the typed dashboard address (never the code). Called when the person presses Send / Build, even if the request then fails, so it is typed once."""
    address = (address or "").strip()
    if path and address:
        d = load(path)
        if d.get("support_url") != address:
            d["support_url"] = address
            save(path, d)
