"""guided.py -- the guided on-site commissioning checklist: the steps (text and data), the engineer's progress (done / skipped / notes), the phone-log events and the
site report. Pure Python, no screens: guided_screen.py draws it. Source: the owner's spec "ProtoProbe: Guided On-Site Commissioning" v0.1 (2026-12-04).

Rules kept here on purpose: nothing is ticked for the engineer (the app only SHOWS what it noticed, the engineer decides); a step skipped or an item missing needs a reason;
no dummy / test value is ever suggested; the file holds no secrets. The progress file lives in the user's own profile (it may hold a customer or machine name the engineer typed),
never in the repository.
"""
import json
import os
import re
import time

import interview

GUIDE_VERSION = "0.1"
GUIDE_DATE = "2026-12-04"
SCHEMA = 1
CONTRACT = "guided-checklist/1"

STATUSES = ("pending", "done", "skipped")

SAFETY_LINES = [
    "Stay clear of guards, moving parts and live panels. Do not open panels and do not film or touch live terminals.",
    "Ask the site's permission BEFORE photos, video or audio. Some plants allow no phones at all: then use HMI screenshots, notes and PLC data only.",
    "Get the customer's okay (a message or a signed line is enough) to record video or audio on the shop floor, and tell them where the files are stored and who can see them. Avoid faces.",
]

NO_DUMMY = ("Only real values from the PLC or machine. Never send a demo, test, dummy, random, default or assumed value to the gateway, the broker or the dashboard. "
            "An unknown or unreadable tag is marked Unknown and nothing is sent for it. A missing value is better than a wrong one.")

# Each step: key, title, what (one line, always shown), why, how (list: shown under "How?"), fallback (list, optional), open (screen key to jump to, optional), kind (special widget, optional).
STEPS = [
    {"key": "safety", "title": "1. Safety and permission",
     "what": "Check you may take photos, video and audio, and tell the customer where the files go.",
     "why": "Plants have rules, and faces and voices are personal. Nothing else here is worth a safety or trust problem.",
     "how": ["Tell the customer's contact what you will photograph or record.", "If phones are not allowed: use HMI screenshots, notes and PLC data only.",
             "Write who gave permission and how (message, signed line, verbal) in the notes."]},
    {"key": "comms", "title": "2. Find the PLC and confirm it answers",
     "what": "Get the PLC's IP, make and protocol, then read one value.",
     "why": "Every later step needs a working address. Do not guess alone for hours: call the office.",
     "how": ["Look at the SCADA, the electrical drawing, the PLC program's hardware settings, the HMI network page or the switch / router list.",
             "Connections > Find my PLC scans your own subnet for the usual PLC ports.", "Add the connection, then Connections > Read a Value.",
             "If it fails: Connection doctor (Mitsubishi) or Capture traffic, and read the plain-words verdict.",
             "Once it reads, start logging in the background (Scan for Live Tags, or Live values > Start All) so waiting time is used."],
     "open": "connections", "open_label": "Open Connections"},
    {"key": "questions", "title": "3. Machine questions",
     "what": "Answer the short machine questions (about ten).",
     "why": "They say what 'running', 'idle' and 'breakdown' mean on THIS machine.",
     "how": ["What counts as running / idle / breakdown.", "Which alarms stop the machine.", "Stop reasons, product changes, shift timings."],
     "open": "commission", "open_label": "Open Commissioning"},
    {"key": "evidence", "title": "4. Photos, clips and voice notes",
     "what": "Take photos of the HMI and machine in different states, plus nameplates and the alarm list, then add the files here.",
     "why": "The change between 'HMI running' and 'HMI stopped' is later matched to a bit that flipped in the PLC.",
     "how": ["Must have: HMI while running and right after it stops; nameplate and PLC label; the alarm list and alarm history.",
             "Nice to have: sensors, stack lamp, doors, push buttons; one photo per state and per alarm; a 1-minute operator voice note about the common stops (with permission).",
             "Put the big clock below in the FIRST photo of each batch, so the photo times can be matched to the PLC data.",
             "For fast changes (an alarm appearing) use a short clip. Phone: 720p, 30 fps or lower, most-compatible format, under 5 minutes per clip.",
             "Say aloud or write what the machine is doing, for example 'machine stopped now'."],
     "kind": "evidence"},
    {"key": "phone_log", "title": "5. Log events as they happen",
     "what": "Press a button at each stop, restart, product change, tool change or alarm.",
     "why": "A tag change later needs a time to be matched to. The laptop clock is the reference.",
     "how": ["The time is the laptop's, with seconds.", "Add a short note if it helps. The list is saved with your progress."],
     "kind": "events"},
    {"key": "good_enough", "title": "6. Do I have enough?",
     "what": "Tick what you have. If something is missing, write why. Then, if you want, prepare it for the AI review.",
     "why": "Better to find a gap now than after leaving site. The AI review (OEE, downtime and predictive candidates) runs on the dashboard, from the Evidence screen.",
     "how": ["Tick or explain every line.", "Evidence screen: builds a redacted file (tags renamed T001.., no names or addresses) that you read and approve before anything is sent."],
     "kind": "items", "items_key": "good_enough", "open": "evidence", "open_label": "Open Evidence (AI review)"},
    {"key": "final", "title": "7. Final check before leaving",
     "what": "Confirm the data really flows, nothing test-related is left running, and the VPN works.",
     "why": "A forgotten test value looks like live data and has fooled people before. Leave the VPN on so the rest can be done from the office.",
     "how": ["Tick or explain every line.", "In the notes: what was missing, what took longest, what this guide did not cover (it is collected to improve the guide)."],
     "kind": "items", "items_key": "final"},
]

GOOD_ENOUGH = [
    ("run_stop", "At least one RUNNING and one STOPPED state (HMI and machine side)"),
    ("alarm", "At least one alarm"),
    ("change", "At least one product change or tool change (if one happens during the visit)"),
    ("plates", "Nameplate, PLC label and alarm list captured"),
    ("clock", "Clock sync shown in each batch of photos or clips"),
]

FINAL = [
    ("vpn", "VPN works from the office (someone there confirmed the connection)"),
    ("flowing", "Data is flowing to the dashboard (latest values updating, no stale timestamps)"),
    ("stored", "Evidence (photos, clips, audio, logs) is uploaded or safely stored, and the phone clock offset is noted"),
    ("no_test", "No test or dummy flows, inject nodes or hard-coded values are active on the gateway"),
    ("traced", "Every dashboard value traces back to a real PLC tag"),
    ("thresholds", "Logic rules (such as 'below 50 = stopped') were checked against real data: the live value can actually cross the threshold"),
]

ITEM_SETS = {"good_enough": GOOD_ENOUGH, "final": FINAL}

EVENT_BUTTONS = ["Stop", "Restart", "Product change", "Tool change", "Alarm", "Shift start", "Shift end"]


def step_keys():
    return [s["key"] for s in STEPS]


def step(key):
    return next(s for s in STEPS if s["key"] == key)


def export_definition():
    """The shared checklist definition (one source of truth for the desktop app and, later, the dashboard). Written to tests/fixtures/guided-checklist.json."""
    return {"contract": CONTRACT, "version": GUIDE_VERSION, "date": GUIDE_DATE, "safety": SAFETY_LINES, "no_dummy": NO_DUMMY, "steps": STEPS,
            "items": {k: [{"key": a, "text": b} for a, b in v] for k, v in ITEM_SETS.items()}, "event_buttons": EVENT_BUTTONS}


# ---- progress ---------------------------------------------------------------------------------------------------------------------

def new_state():
    return {"schema": SCHEMA, "guide_version": GUIDE_VERSION, "steps": {}, "items": {"good_enough": {}, "final": {}}, "events": [], "files": [], "customer": "", "machine": "", "folder": "", "interview_skipped": {}}


def _entry(state, key):
    return state["steps"].setdefault(key, {"status": "pending", "note": ""})


def set_status(state, key, status, note=None):
    """Mark a step. A SKIPPED step needs a note (why): returns an error text instead, and changes nothing."""
    if key not in step_keys():
        return "unknown step"
    if status not in STATUSES:
        return "unknown status"
    e = _entry(state, key)
    new_note = e["note"] if note is None else note
    if status == "skipped" and not new_note.strip():
        return "Write a short reason in the notes before skipping a step."
    e["status"], e["note"] = status, new_note
    return None


def set_note(state, key, note):
    _entry(state, key)["note"] = note


def set_item(state, set_key, item_key, done, note=None):
    """Tick a good-enough / final item. Un-ticked with no note = still open. Returns an error text for an unknown item."""
    if set_key not in ITEM_SETS or item_key not in dict(ITEM_SETS[set_key]):
        return "unknown item"
    it = state["items"].setdefault(set_key, {}).setdefault(item_key, {"done": False, "note": ""})
    it["done"] = bool(done)
    if note is not None:
        it["note"] = note
    return None


def item_state(state, set_key, item_key):
    return state["items"].get(set_key, {}).get(item_key, {"done": False, "note": ""})


def open_items(state, set_key):
    """Items neither ticked nor explained."""
    out = []
    for k, text in ITEM_SETS[set_key]:
        it = item_state(state, set_key, k)
        if not it["done"] and not it["note"].strip():
            out.append(text)
    return out


def status_of(state, key):
    return state["steps"].get(key, {}).get("status", "pending")


def progress(state):
    """(finished, total): done or skipped-with-reason steps count as finished."""
    keys = step_keys()
    return sum(1 for k in keys if status_of(state, k) in ("done", "skipped")), len(keys)


def next_step(state):
    for k in step_keys():
        if status_of(state, k) == "pending":
            return k
    return None


def add_event(state, what, note="", now=None):
    t = time.time() if now is None else now
    state["events"].append({"at": t, "clock": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "what": what, "note": note})
    return state["events"][-1]


FILE_KINDS = {"photos": (".jpg", ".jpeg", ".png", ".heic", ".bmp", ".gif", ".webp"), "clips": (".mp4", ".mov", ".avi", ".mkv", ".3gp", ".webm", ".m4v"),
              "audio": (".mp3", ".m4a", ".wav", ".aac", ".ogg", ".opus", ".amr")}
BIG_FILE_MB = 100


def file_kind(name):
    ext = os.path.splitext(name)[1].lower()
    for kind, exts in FILE_KINDS.items():
        if ext in exts:
            return kind
    return "logs"


def import_files(state, root, paths, now=None):
    """Copy the chosen photo / clip / audio / other files into root/photos|clips|audio|logs (the originals stay where they are; nothing is uploaded anywhere).
    A name that already exists gets a number. Returns (copied names, problems, warnings). Files over BIG_FILE_MB are copied but warned about."""
    import shutil
    copied, problems, warnings = [], [], []
    for src in paths:
        name = os.path.basename(src)
        kind = file_kind(name)
        folder = os.path.join(root, kind)
        try:
            os.makedirs(folder, exist_ok=True)
            base, ext = os.path.splitext(safe_name(name) or "file")
            dest, n = os.path.join(folder, base + ext), 2
            while os.path.exists(dest):
                dest, n = os.path.join(folder, f"{base}_{n}{ext}"), n + 1
            shutil.copy2(src, dest)
            size = os.path.getsize(dest)
        except OSError as e:
            problems.append(f"{name}: {e}")
            continue
        copied.append(os.path.basename(dest))
        state.setdefault("files", []).append({"name": os.path.basename(dest), "kind": kind, "bytes": size, "at": time.time() if now is None else now})
        if size > BIG_FILE_MB * 1024 * 1024:
            warnings.append(f"{name} is {size // (1024 * 1024)} MB: large for a later upload. Record at 720p / 30 fps or cut it shorter next time.")
    return copied, problems, warnings


def import_labelled(state, root, paths, label, now=None):
    """Like import_files, but each copy is named `<label>_<HHMMSS>_<name>` (the name the phone page uses), so interview.coverage and the sender know which interview line it is for.
    Returns (copied names, problems)."""
    import shutil
    copied, problems = [], []
    stamp = time.strftime("%H%M%S", time.localtime(now if now is not None else time.time()))
    for src in paths:
        name = os.path.basename(src)
        kind = file_kind(name)
        folder = os.path.join(root, kind)
        try:
            os.makedirs(folder, exist_ok=True)
            base, ext = os.path.splitext(safe_name(name) or "file")
            base = base.replace(" ", "_")
            dest, n = os.path.join(folder, f"{label}_{stamp}_{base}{ext}"), 2
            while os.path.exists(dest):
                dest, n = os.path.join(folder, f"{label}_{stamp}_{base}_{n}{ext}"), n + 1
            shutil.copy2(src, dest)
            size = os.path.getsize(dest)
        except OSError as e:
            problems.append(f"{name}: {e}")
            continue
        copied.append(os.path.basename(dest))
        state.setdefault("files", []).append({"name": os.path.basename(dest), "kind": kind, "bytes": size, "at": time.time() if now is None else now})
    return copied, problems


def save_note(root, label, text, now=None):
    """A typed answer as `note_<label>_<HHMMSS>.txt` in logs/. '' when saved, else the reason."""
    try:
        folder = os.path.join(root, "logs")
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%H%M%S", time.localtime(now if now is not None else time.time()))
        path, n = os.path.join(folder, f"note_{label}_{stamp}.txt"), 2
        while os.path.exists(path):
            path, n = os.path.join(folder, f"note_{label}_{stamp}_{n}.txt"), n + 1
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.strip()[:20000])
    except OSError as e:
        return str(e)
    return ""


def hints(facts):
    """What the app has noticed, as short texts per step (the engineer still decides). facts: connections (int), reads_ok (bool), tags (bool), polling (int), answers_missing (int or None),
    ports_found (bool). Never claims a step is done."""
    out = {}
    if not facts.get("connections"):
        out["comms"] = "No connection yet: Connections > Add Connection."
    elif not facts.get("reads_ok"):
        out["comms"] = "A connection exists, but no value has been read yet in this session: use Read a Value."
    else:
        out["comms"] = "A value was read in this session: communication looked OK." + ("" if facts.get("polling") else " Polling is not running yet.")
    miss = facts.get("answers_missing")
    if miss is None:
        pass
    elif miss:
        out["questions"] = f"{miss} required answer(s) are still empty."
    else:
        out["questions"] = "All required answers are filled in."
    return out


def safe_name(text):
    """A folder-safe name: letters, digits, space, dash, underscore, dot; nothing that climbs out of the folder."""
    s = re.sub(r"[^\w .-]", "_", (text or "").strip(), flags=re.UNICODE)
    s = s.strip(" .")
    return s[:60]


def make_folders(base, customer, machine, date=None):
    """Create base/customer/machine/date with photos, clips, audio, logs. Returns (path, error). Refuses an empty name; never leaves the base."""
    c, m = safe_name(customer), safe_name(machine)
    if not c or not m:
        return "", "Type both the customer and the machine name first."
    d = date or time.strftime("%Y-%m-%d")
    root = os.path.join(base, c, m, d)
    try:
        for sub in ("photos", "clips", "audio", "logs"):
            os.makedirs(os.path.join(root, sub), exist_ok=True)
    except OSError as e:
        return "", f"Could not create the folders: {e}"
    return root, ""


def report_text(state):
    """A plain-text site summary of the checklist: every step with its status and note, the open items, the events. Contains the notes the engineer typed
    (possibly customer names): it stays on this PC unless the engineer sends it."""
    done, total = progress(state)
    lines = [f"ProtoProbe guided checklist v{GUIDE_VERSION} ({GUIDE_DATE}): {done} of {total} steps finished", ""]
    for s in STEPS:
        e = state["steps"].get(s["key"], {"status": "pending", "note": ""})
        line = f"[{e['status']}] {s['title']}"
        if e["note"].strip():
            line += f"\n      note: {e['note'].strip()}"
        lines.append(line)
    for set_key, title in (("good_enough", "Good-enough check"), ("final", "Final check")):
        lines += ["", title + ":"]
        for k, text in ITEM_SETS[set_key]:
            it = item_state(state, set_key, k)
            mark = "x" if it["done"] else " "
            lines.append(f"  [{mark}] {text}" + (f"  (note: {it['note'].strip()})" if it["note"].strip() else ""))
    if state.get("files"):
        counts = {}
        for f in state["files"]:
            counts[f["kind"]] = counts.get(f["kind"], 0) + 1
        lines += ["", "Evidence files added: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))]
    rows = interview.status(interview.coverage(state.get("folder", "")), state.get("interview_skipped"))
    lines += [""] + interview.report_lines(rows)
    if state["events"]:
        lines += ["", "Phone log:"] + [f"  {e['clock']}  {e['what']}" + (f"  {e['note']}" if e.get("note") else "") for e in state["events"]]
    lines += ["", "Tags that stayed unknown are marked Unknown and are not sent: " + NO_DUMMY.split(".")[0] + "."]
    return "\n".join(lines)


# ---- saving -----------------------------------------------------------------------------------------------------------------------

def load(path):
    """The saved progress, or a new one. A damaged file is left alone (never deleted); a file from a NEWER schema is not read and not overwritten (state['read_only'] = True)."""
    state = new_state()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return state
    if not isinstance(raw, dict):
        return state
    if raw.get("schema", 0) > SCHEMA:
        state["read_only"] = True
        return state
    for k in ("customer", "machine", "folder"):
        if isinstance(raw.get(k), str):
            state[k] = raw[k]
    if isinstance(raw.get("steps"), dict):
        for k, v in raw["steps"].items():
            if k in step_keys() and isinstance(v, dict) and v.get("status") in STATUSES:
                state["steps"][k] = {"status": v["status"], "note": v.get("note") if isinstance(v.get("note"), str) else ""}
    if isinstance(raw.get("items"), dict):
        for sk, d in raw["items"].items():
            if sk in ITEM_SETS and isinstance(d, dict):
                valid = dict(ITEM_SETS[sk])
                for ik, v in d.items():
                    if ik in valid and isinstance(v, dict):
                        state["items"][sk][ik] = {"done": bool(v.get("done")), "note": v.get("note") if isinstance(v.get("note"), str) else ""}
    if isinstance(raw.get("files"), list):
        for f in raw["files"]:
            if isinstance(f, dict) and isinstance(f.get("name"), str) and f.get("kind") in ("photos", "clips", "audio", "logs"):
                state["files"].append({"name": f["name"], "kind": f["kind"], "bytes": f.get("bytes") if isinstance(f.get("bytes"), int) else 0,
                                       "at": f.get("at") if isinstance(f.get("at"), (int, float)) else 0})
    if isinstance(raw.get("interview_skipped"), dict):
        for k, v in raw["interview_skipped"].items():
            if k in interview.KEYS and isinstance(v, str) and v.strip():
                state["interview_skipped"][k] = v.strip()
    if isinstance(raw.get("events"), list):
        for e in raw["events"]:
            if isinstance(e, dict) and isinstance(e.get("at"), (int, float)) and isinstance(e.get("what"), str):
                state["events"].append({"at": e["at"], "clock": e.get("clock", "") if isinstance(e.get("clock"), str) else "", "what": e["what"],
                                        "note": e.get("note", "") if isinstance(e.get("note"), str) else ""})
    return state


def save(path, state):
    """True if written. Never raises; a read-only (newer-schema) state is not written."""
    if state.get("read_only"):
        return False
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        data = {k: v for k, v in state.items() if k != "read_only"}
        data["schema"], data["guide_version"] = SCHEMA, GUIDE_VERSION
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        return False
