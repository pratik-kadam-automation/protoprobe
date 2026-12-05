"""interview.py -- the site interview list: what to film, photograph, collect and ask on the machine, and what is still missing. Pure Python, no screens (guided_screen.py draws it
on the laptop, phone_server.py shows the same list on the phone). It works with NO network and NO AI: the list is fixed rules, and an item counts as covered only when a file or
note with its label really exists in the visit folder (so a file that reaches the laptop later, after the phone was out of range, ticks it by itself). Nothing is ticked for the
engineer; an item the engineer cannot get is skipped with a written reason. A person, not this list, decides what the evidence means."""
import os
import re

SCHEMA = 1

# key, group, title, ask (what to do / ask), why, how (what the phone offers: video / photo / voice / file), labels (file or note labels that cover it)
ITEMS = [
    {"key": "run_video", "group": "Videos", "title": "Video: the machine running", "how": "video", "labels": ["video_running"],
     "ask": "Film the machine and its HMI while it runs normally, up to 3 minutes. Say the time aloud once.",
     "why": "Shows what 'running' looks like, to match with the run bit later."},
    {"key": "stop_video", "group": "Videos", "title": "Video: the machine stopping, HMI visible", "how": "video", "labels": ["video_stopped"],
     "ask": "Film the moment it stops (or ask the operator to stop it) with the HMI screen in the picture.",
     "why": "The change in the HMI at the stop is matched to a bit that flipped in the PLC."},
    {"key": "hmi_running", "group": "Photos", "title": "HMI while it runs", "how": "photo", "labels": ["hmi_running"],
     "ask": "Photograph each HMI page that shows status or counters while the machine runs.", "why": "Values on the HMI are the check for the PLC values."},
    {"key": "hmi_stopped", "group": "Photos", "title": "HMI right after it stops", "how": "photo", "labels": ["hmi_stopped"],
     "ask": "Photograph the same pages right after a stop.", "why": "The difference between running and stopped is the clue."},
    {"key": "alarms", "group": "Photos", "title": "Alarm list and alarm history", "how": "photo", "labels": ["alarm"],
     "ask": "Photograph the alarm list and the alarm history. Ask which alarms stop the machine.", "why": "Stop reasons and alarm bits are useful for downtime and predictive checks."},
    {"key": "nameplate", "group": "Photos", "title": "Nameplate and PLC label", "how": "photo", "labels": ["nameplate"],
     "ask": "Photograph the machine nameplate and the PLC label.", "why": "Make, model and PLC type decide the protocol and the likely signals."},
    {"key": "machine", "group": "Photos", "title": "The machine, sensors, lamp, buttons", "how": "photo", "labels": ["machine"],
     "ask": "Photograph the whole machine, the stack lamp, the buttons and the main sensors.", "why": "Gives the machine type and what physically signals running."},
    {"key": "drawing", "group": "Files", "title": "Electrical drawing pages", "how": "photo", "labels": ["drawing"],
     "ask": "Photograph or copy the electrical drawing pages for the PLC inputs and outputs.", "why": "Names the signals when the PLC tags have no names."},
    {"key": "program", "group": "Files", "title": "Ladder program, tag list or any file that names the registers", "how": "file", "labels": ["program"],
     "ask": "Ask for the PLC program export, a tag list (CSV, text, PDF) or a screenshot. For every tag with no name, share the file or screenshot where its register number appears.",
     "why": "Without a name the tag can only be guessed from how it moves."},
    {"key": "logbook", "group": "Files", "title": "Production log book or the HMI counter-reset page", "how": "photo", "labels": ["logbook"],
     "ask": "Photograph the production log book, or the HMI page where the production counts are shown and reset.", "why": "Tells which counter is the production count and when it resets."},
    {"key": "voice_running", "group": "Ask the operator (voice note or typed note)", "title": "What does 'running' mean on this machine?", "how": "voice", "labels": ["voice_running"],
     "ask": "Ask: how do you know the machine is running? Which lamp or screen shows it?", "why": "Defines the run state."},
    {"key": "voice_output", "group": "Ask the operator (voice note or typed note)", "title": "What does it make, and what counts as one piece?", "how": "voice", "labels": ["voice_output"],
     "ask": "Ask: what is the output, and what is counted as one good piece?", "why": "Defines the production count."},
    {"key": "voice_depends", "group": "Ask the operator (voice note or typed note)", "title": "What does it depend on?", "how": "voice", "labels": ["voice_depends"],
     "ask": "Ask: what must be there for it to run (air, material, interlocks, upstream or downstream machines)?", "why": "These are the parameters that explain stops."},
    {"key": "voice_stops", "group": "Ask the operator (voice note or typed note)", "title": "What makes it stop, and what does an alarm look like?", "how": "voice", "labels": ["voice_stops"],
     "ask": "Ask: what are the usual stops and alarms, and what do you do about each?", "why": "Stop conditions for downtime reasons."},
    {"key": "voice_reset", "group": "Ask the operator (voice note or typed note)", "title": "When do the counters reset?", "how": "voice", "labels": ["voice_reset"],
     "ask": "Ask: when are the production counts reset (shift, order, power-up) and who does it?", "why": "A reset looks like a count falling to zero: it must not be read as a fault."},
]

KEYS = [i["key"] for i in ITEMS]
ALL_LABELS = sorted({l for i in ITEMS for l in i["labels"]})


def item(key):
    return next(i for i in ITEMS if i["key"] == key)


def coverage(root):
    """{label: count} from the files and notes in a visit folder: a file is named '<label>_<time>_<name>' by the phone page, a typed note 'note_<label>_<time>.txt'.
    A missing folder gives {} (nothing is claimed)."""
    counts = {}
    if not root or not os.path.isdir(root):
        return counts
    for sub in ("photos", "clips", "audio", "logs"):
        folder = os.path.join(root, sub)
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            if n.endswith((".part", ".tmp")):
                continue
            m = re.match(r"^(?:note_)?([a-z_]+?)_(?:\d{6}|\d{4})", n)
            label = m.group(1) if m else None
            if label in ALL_LABELS:
                counts[label] = counts.get(label, 0) + 1
    return counts


def status(counts, skipped=None):
    """The list with its state: [{key, group, title, ask, why, how, labels, count, state}] where state is 'have', 'skipped' (with the reason in 'reason') or 'missing'."""
    skipped = skipped or {}
    out = []
    for i in ITEMS:
        n = sum(counts.get(l, 0) for l in i["labels"])
        row = dict(i, count=n, reason="")
        if n:
            row["state"] = "have"
        elif str(skipped.get(i["key"], "")).strip():
            row["state"], row["reason"] = "skipped", str(skipped[i["key"]]).strip()
        else:
            row["state"] = "missing"
        out.append(row)
    return out


def missing(counts, skipped=None):
    return [r for r in status(counts, skipped) if r["state"] == "missing"]


def summary(rows):
    have = sum(1 for r in rows if r["state"] == "have")
    skipped = sum(1 for r in rows if r["state"] == "skipped")
    return f"{have} of {len(rows)} collected" + (f", {skipped} skipped with a reason" if skipped else "") + f", {len(rows) - have - skipped} still missing"


def phone_list(counts, skipped=None):
    """What the phone page shows: the missing items first, each with what to ask and how to capture it (small, JSON-safe)."""
    rows = status(counts, skipped)
    rows.sort(key=lambda r: {"missing": 0, "have": 1, "skipped": 2}[r["state"]])
    return [{"key": r["key"], "group": r["group"], "title": r["title"], "ask": r["ask"], "how": r["how"], "label": r["labels"][0], "count": r["count"], "state": r["state"]} for r in rows]


def report_lines(rows):
    lines = ["Interview list: " + summary(rows)]
    for r in rows:
        mark = {"have": "x", "skipped": "-", "missing": " "}[r["state"]]
        lines.append(f"  [{mark}] {r['title']}" + (f" ({r['count']})" if r["state"] == "have" else f"  (skipped: {r['reason']})" if r["state"] == "skipped" else ""))
    return lines
