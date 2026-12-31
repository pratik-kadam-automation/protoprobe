"""site_backup.py -- one dated folder per machine holding what ProtoProbe made for it: the pack (answers, tags, readings), the message the gateway should send,
the CONFIG and SOURCES text, and whatever else is handed in (gateway settings, exported flow, report). Pure functions. No passwords go in: the pack has none,
and a flow keeps its broker passwords in Node-RED's separate credentials file, which is never copied."""
import json
import os
import re
import time

import standard_config


def _safe(text):
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", str(text or "")).strip("_")[:40] or "unnamed"


def save(root, pack, values=None, extra=None, tested=None, now=None):
    """-> the new folder. `extra` is {file name: text}. `tested` is None (never tested) or {"how", "when", "note"} of a test that really ran."""
    machine = pack["machines"][0]
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    base = os.path.join(root, f"{_safe(pack.get('site', {}).get('client'))}_{_safe(machine.get('machine_id'))}")
    folder, n = os.path.join(base, stamp), 1
    while os.path.exists(folder):
        n += 1
        folder = os.path.join(base, f"{stamp}-{n}")
    os.makedirs(folder)
    files = {"pack.json": json.dumps(pack, indent=2), "gateway-message.json": json.dumps(standard_config.message(pack, values), indent=2),
             "config.js": standard_config.export_text(pack)}
    files.update(extra or {})
    confirmed = sum(1 for t in machine["tags"] if t.get("confidence") == "confirmed")
    lines = [f"Machine {machine.get('machine_id', '')} {machine.get('name', '')}".strip(), f"Saved {stamp}",
             f"Tags: {len(machine['tags'])}, proved against the HMI: {confirmed}",
             f"Tested: {tested['how']} at {tested['when']}. {tested.get('note', '')}".strip() if tested else "Tested: NOT TESTED",
             "This folder holds what ProtoProbe made. It is not a copy of what is running on the gateway.", "Files: " + ", ".join(sorted(files))]
    files["README.txt"] = "\n".join(lines) + "\n"
    for name, text in files.items():
        with open(os.path.join(folder, os.path.basename(name)), "w", encoding="utf-8") as f:
            f.write(text)
    return folder
