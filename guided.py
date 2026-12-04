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

# Each step: key, title, what (one line), why, how (list), fallback (list, optional), open (screen key to jump to, optional), kind (special widget, optional).
STEPS = [
    {"key": "safety", "title": "0. Safety and permission (do this first)",
     "what": "Read the safety lines above and confirm you have permission for photos, video and audio.",
     "why": "Plants have rules, and operators' voices and faces are personal. Nothing else on this list is worth a safety or trust problem.",
     "how": ["Tell the customer's contact what you will photograph or record and where the files go.", "If phones are not allowed, tick this step and use the no-phone route: HMI screenshots, notes and PLC data.",
             "Write who gave permission and how (message, signed line, verbal) in the notes."],
     "kind": "safety"},
    {"key": "find_ip", "title": "1. Find the PLC IP (aim: within about 1 hour)",
     "what": "Get the PLC's IP address, make / model and protocol.",
     "why": "Every later step needs a working address. Do not keep guessing alone for hours.",
     "how": ["Ask whether a SCADA is running on site: look at which devices it connects to.", "Check the electrical drawing or panel documents for the PLC IP.",
             "Check the PLC program's hardware configuration.", "Optional: scan the subnet for the usual PLC ports (102 Siemens S7, 502 Modbus, 44818 EtherNet/IP, 4840 OPC UA): Connections > Find my PLC."],
     "fallback": ["Check the HMI's network settings and the PLC's own display or label.", "Check the managed switch's port list and ARP table, or the router's DHCP list.",
                  "Ask the customer's maintenance or IT person, or the machine OEM, for the IP.", "Call the office (phone or VPN). Do not keep guessing alone for hours."],
     "open": "connections", "open_label": "Open Connections (Find my PLC)"},
    {"key": "comms", "title": "2. Confirm communication",
     "what": "Connect, read a few addresses and see a clear communication OK / not OK.",
     "why": "Proves the address, port, rack/slot and PLC settings before any logging or evidence work.",
     "how": ["Add the connection (PLC type first: the app warns when a tag list is from another PLC family).", "Read one value: Connections > Read a Value.",
             "If it fails: run Connection doctor (Mitsubishi) or Capture traffic (as administrator) and read the plain-words verdict.",
             "As soon as it reads, start logging every readable address in the background so the waiting time is used (Scan for Live Tags, or Live values > Start All)."],
     "open": "connections", "open_label": "Open Connections"},
    {"key": "questions", "title": "3. Machine questions",
     "what": "Answer the short machine questions (about ten, the same every time).",
     "why": "They say what 'running', 'idle' and 'breakdown' mean on THIS machine, which decides which signals are OEE candidates.",
     "how": ["Machine type and process, upstream and downstream machines.", "What counts as running / idle / breakdown.", "Which alarms stop the machine, which are warnings, which mean a tool change.",
             "Stop reasons, product changes, shift timings, and what product is running now."],
     "open": "commission", "open_label": "Open Commissioning"},
    {"key": "evidence", "title": "4. Evidence capture (photos first)",
     "what": "Photograph the HMI and the machine in different states; keep the clock in the first photo of each batch.",
     "why": "The change between 'HMI running' and 'HMI stopped' is what is later matched to a bit that flipped in the PLC.",
     "how": ["Priority 1: one HMI photo while the machine runs and one right after it stops.", "Priority 2: machine side: sensors, beacon / stack lamp, guard doors, push buttons, selector switches.",
             "Priority 3: one photo per state: running, stopped, each alarm, product change, tool change.", "Priority 4: the alarm list / alarm screen whenever an alarm is active.",
             "If a sensor cannot be photographed, photograph the HMI and say aloud what the machine is doing.",
             "Time sync: put the big clock below on the laptop screen in the FIRST photo (or the first 2 seconds of a clip) of each batch, then walk to the machine without stopping the recording.",
             "A photo is one moment: use a short clip (about 1 minute) when the change is fast (an alarm appearing, a cycle start, a product change).",
             "For each photo note the machine state, for example 'machine stopped now'. Several photos over the session, in different states."],
     "kind": "clock"},
    {"key": "nameplates", "title": "5. Nameplates and drawings",
     "what": "Photograph the machine nameplate, the PLC model label and any electrical drawing page showing PLC IPs or I/O lists.",
     "why": "Quick to do and saves a lot of guessing later.", "how": ["Machine nameplate.", "PLC model label.", "Each electrical drawing page with IP addresses or an I/O list."]},
    {"key": "alarms", "title": "6. Alarm list and alarm history",
     "what": "Photograph or screenshot the HMI alarm list and the alarm history screen.",
     "why": "Gives alarm names and codes without asking anyone to type them.", "how": ["Alarm list (active).", "Alarm history screen."]},
    {"key": "voice", "title": "7. Operator voice note (about 1 minute)",
     "what": "Record the operator explaining the common stops in his own words. Only with permission (step 0).",
     "why": "Why it stops, what he does, what a tool change looks like. A transcript can be attached to the machine record.",
     "how": ["Record close to the speaker, away from machine noise: noise hurts accuracy more than the language does.",
             "Languages can be mixed (Hindi, Marathi, Tamil, Punjabi, English). Ask for the original-language transcript plus an English translation, and check machine words yourself.",
             "Keep your own spoken labels short and in English where possible, for example 'machine stopped now'."]},
    {"key": "phone_log", "title": "8. Phone log for shifts and changeovers",
     "what": "Stamp events with the laptop time: stop, restart, product change, tool change, alarm.",
     "why": "A tag change later needs a time to be matched to. The laptop clock is the reference.",
     "how": ["Press the button right when it happens (the time is the laptop's, with seconds).", "Add a short note if it helps. The list is saved with your progress."],
     "kind": "events"},
    {"key": "phone_settings", "title": "9. Phone recording settings (before you record)",
     "what": "Set the phone to 720p, 30 fps or lower, most-compatible format, so files stay small.",
     "why": "4K or 1080p 60 fps files are huge and slow to move. Text and lamps are readable at 720p if you stand close.",
     "how": ["Resolution 720p HD (1280x720); frame rate 30 fps or lower, never 60.", "iPhone: Settings > Camera > Record Video: 720p HD at 30 fps; Settings > Camera > Formats: Most Compatible.",
             "Android: Camera app > Settings > Video size: HD 720p, 30 fps; switch off HEVC / high efficiency video if you can.", "Menu names differ by brand. Keep the phone steady; if text is not readable, move closer instead of raising resolution.",
             "About 1 to 2 minutes of 720p/30 fps is roughly 50 to 150 MB. Keep clips under 5 minutes; store on the laptop first and upload later."]},
    {"key": "folders", "title": "10. Evidence folders",
     "what": "Create the folder tree customer / machine / date with photos, clips, audio and logs inside.",
     "why": "Everything for one visit in one place, named the same way every time.",
     "how": ["Type the customer and machine, press Create. Nothing is uploaded; the folders are on this PC."], "kind": "folders"},
    {"key": "good_enough", "title": "11. Good-enough check (do I have enough evidence?)",
     "what": "Tick what you have. If something is missing, write why (for example 'no product change during the visit').",
     "why": "Better to find a gap now than after leaving site.", "how": ["Tick or explain every line."], "kind": "items", "items_key": "good_enough"},
    {"key": "vpn_left", "title": "12. VPN left on site",
     "what": "Leave the VPN working so deeper analysis and the remaining configuration can be done from the office.",
     "why": "You are not stuck alone, and nobody needs to travel for a small change.", "how": ["Someone in the office confirms the VPN connection works before you leave."]},
    {"key": "final", "title": "13. Final check before leaving site",
     "what": "Confirm the data really flows and nothing test-related is left running.",
     "why": "A forgotten test value looks like live data and has fooled people before.", "how": ["Tick or explain every line."], "kind": "items", "items_key": "final"},
    {"key": "feedback", "title": "14. Feedback after the site (2 minutes)",
     "what": "Write what was missing, what took longest, and what this guide did not cover.",
     "why": "The guide improves with every visit.", "how": ["Use the notes box. These notes are collected to improve the guide."]},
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
    return {"schema": SCHEMA, "guide_version": GUIDE_VERSION, "steps": {}, "items": {"good_enough": {}, "final": {}}, "events": [], "customer": "", "machine": "", "folder": ""}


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
