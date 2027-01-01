"""project_files.py -- signals for OEE from the files of a machine: the PLC program, its names, and the drawings. No screens, no network, nothing is written to the folder.

Reads: GX Works3 CSV exports (program listing, device comments, labels), tag lists (.csv .xlsx), STEP 7 classic symbol tables (SYMLIST.DBF), PDF drawings and pictures.
A program or symbol table that is protected is not opened. Everything found is a suggestion with its reason; a person confirms it on the running machine."""
import os
import re
import struct

import gx_logic
import tag_import
import win_ocr

KINDS = {"program": "PLC program", "names": "Tag names", "symbols": "STEP 7 symbols", "drawing": "Drawing", "picture": "Picture"}
MAX_FILES = 400
SKIP_FOLDERS = {"node_modules", ".git", "__pycache__"}
ROLES = {"state": "Run / stop / fault", "production": "Count", "predictive": "Condition"}
_LAMPS = {"lamp", "tower", "hooter", "buzzer", "green", "red", "yellow", "alm", "alarm", "trip", "tripped", "rdy", "overload"}
_COUNT_OPS = {"INC", "INCP", "DINC", "DINCP"}


# ---- the files ----------------------------------------------------------------------------------------------------------------------
def kind_of(path):
    name, ext = os.path.basename(path).lower(), os.path.splitext(path)[1].lower()
    if name == "symlist.dbf":
        return "symbols"
    if ext == ".pdf":
        return "drawing"
    if ext in win_ocr.PICTURES:
        return "picture"
    if ext in (".xlsx", ".xlsm"):
        return "names"
    if ext == ".csv":
        try:
            with open(path, "rb") as f:
                rows = tag_import.text_rows(tag_import.decode_text(f.read(6000)))
        except (OSError, ValueError, IndexError):
            return ""
        if tag_import.is_program_listing(rows):
            return "program"
        return "names" if any(c.strip().lower() in tag_import._HEAD["address"] for r in rows[:15] for c in r) else ""
    return ""


def find(folder):
    """([{"path", "kind", "rel", "bytes"}], True when the list was cut at MAX_FILES). Certificates, keys and every other kind of file are never opened."""
    out = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_FOLDERS)
        for name in sorted(names):
            path = os.path.join(base, name)
            kind = kind_of(path)
            if kind:
                if len(out) >= MAX_FILES:
                    return out, True
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                out.append({"path": path, "kind": kind, "rel": os.path.relpath(path, folder), "bytes": size})
    order = list(KINDS)
    return sorted(out, key=lambda f: (order.index(f["kind"]), f["rel"].lower())), False


def comment_list(path):
    """[(address, comment)] from a list with an address column and a column whose title only ENDS in comment / description / name ("PLC device comment")."""
    with open(path, "rb") as f:
        rows = tag_import.text_rows(tag_import.decode_text(f.read()))
    for i, row in enumerate(rows[:15]):
        low = [c.strip().lower() for c in row]
        at = next((k for k, c in enumerate(low) if c in tag_import._HEAD["address"]), None)
        say = next((k for k, c in enumerate(low) if k != at and re.search(r"(comment|description|name)$", c)), None)
        if at is not None and say is not None:
            return [(r[at].strip(), r[say].strip()) for r in rows[i + 1:] if len(r) > max(at, say) and r[at].strip() and r[say].strip()]
    return []


def step7_symbols(path):
    """[(address, name, type, comment)] from a STEP 7 classic symbol table (a dBase file inside the project folder)."""
    with open(path, "rb") as f:
        data = f.read()
    count, head, size = struct.unpack("<IHH", data[4:12])
    fields, at = [], 32
    while at < head and data[at] != 13:
        fields.append((data[at:at + 11].split(b"\0")[0].decode("ascii", "replace"), data[at + 16]))
        at += 32
    out = []
    for n in range(count):
        rec = data[head + n * size: head + (n + 1) * size]
        if len(rec) < size or rec[:1] == b"*":
            continue
        row, at = {}, 1
        for name, width in fields:
            row[name] = rec[at:at + width].decode("cp1252", "replace").strip()
            at += width
        address = re.sub(r"\s+", "", row.get("_OPIEC", ""))
        if re.match(r"^[IQM][BWD]?\d", address):                 # FB, FC, DB, UDT are blocks, not signals
            out.append((address, row.get("_SKZ", ""), row.get("_DATATYP", ""), row.get("_COMMENT", "")))
    return out


def drawing_text(path, use_ocr, progress=None, cancelled=None):
    """([(page, text line)], note). The PDF's own text is used when it has some; otherwise Windows reads the picture, if the person asked for that."""
    if path.lower().endswith(".pdf"):
        try:
            from pypdf import PdfReader
            reader = PdfReader(path)
            lines = []
            for n, page in enumerate(reader.pages, start=1):
                if cancelled and cancelled():
                    return lines, "stopped"
                lines += [(n, l.strip()) for l in (page.extract_text() or "").splitlines() if l.strip()]
                if progress:
                    progress(n, len(reader.pages))
            if lines:
                return lines, f"{len(reader.pages)} pages, text"
            if not use_ocr:
                return [], f"{len(reader.pages)} pages, a scan: tick Read scans"
        except Exception as exc:                                  # pypdf raises many kinds of error for damaged files
            if not use_ocr:
                return [], f"could not be read: {str(exc)[:80]}"
    elif not use_ocr:
        return [], "a picture: tick Read scans"
    pages, lines, err = win_ocr.read(path, progress=progress, cancelled=cancelled)
    return lines, err or f"{pages} pages, scan read by Windows"


# ---- putting it together --------------------------------------------------------------------------------------------------------------
def _words(text):
    return set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", (text or "").replace("_", " ")).lower()))


def judge(name, writes):
    """(role, score, [reasons]) from the name, the program's section titles, and how the program writes it."""
    points = {"state": 0, "production": 0, "predictive": 0}
    why = []
    role, reason, score = tag_import.rank(name)
    if role:
        points[role] += 2 * score
        why.append("name: " + reason.split("says ")[-1])
    lamps = sorted(_words(name) & _LAMPS)
    if lamps:
        points["state"] += 2
        why.append("name: " + ", ".join(lamps))
    for section in dict.fromkeys(w["section"] for w in writes if w["section"]):
        role, reason, score = tag_import.rank(section)
        if role:
            points[role] += 1
            why.append(f"section \"{section.strip()}\"")
    if any(w["op"] in _COUNT_OPS for w in writes):
        points["production"] += 2
        why.append("the program adds 1 to it")
    best = max(points, key=points.get)
    return (best, points[best], why) if points[best] else ("", 0, why)


class Reader:
    """Reads the chosen files into `signals`: {address: {"address", "name", "type", "comment", "role", "score", "why", "writes", "reads", "copies", "pages", "sources"}}."""

    def __init__(self):
        self.signals, self.notes, self.pages, self.unknown = {}, {}, [], {}
        self._cands = {}

    def _signal(self, address):
        key = address.upper().lstrip("%")
        return self.signals.setdefault(key, {"address": key, "name": "", "type": "", "comment": "", "role": "", "score": 0, "why": [], "writes": [], "reads": 0,
                                             "copies": [], "pages": [], "sources": []})

    def _name(self, address, name, type_text, comment, rel):
        s = self._signal(address)
        if name and name.upper() != s["address"]:
            if s["name"] and s["name"] != name and name not in s["comment"]:
                s["comment"] = (s["comment"] + f"; also called {name} in {rel}").strip("; ")     # two lists disagree: both are shown
            s["name"] = s["name"] or name
        s["type"] = s["type"] or type_text
        if comment and comment != name and comment not in s["comment"]:
            s["comment"] = (comment + "; " + s["comment"]).strip("; ")
        s["sources"].append(rel)

    def read(self, item, use_ocr=False, progress=None, cancelled=None):
        """Read one file; the note for its row in the table is returned and kept in `notes`."""
        path, kind, rel = item["path"], item["kind"], item["rel"]
        try:
            note = getattr(self, "_read_" + ("drawing" if kind == "picture" else kind))(path, rel, use_ocr, progress, cancelled)
        except Exception as exc:                                  # one damaged file must not stop the others
            note = f"could not be read: {type(exc).__name__}: {str(exc)[:80]}"
        self.notes[path] = note
        return note

    def _read_program(self, path, rel, *_):
        with open(path, "rb") as f:
            found = gx_logic.analyse(tag_import.text_rows(tag_import.decode_text(f.read())), rel)
        for device, writes in found["writes"].items():
            self._signal(device)["writes"] += writes
        for device, times in found["reads"].items():
            self._signal(device)["reads"] += times
        for device, targets in found["copies"].items():
            s = self._signal(device)
            s["copies"] += [t for t in targets if t not in s["copies"]]
        for name, times in found["unknown"].items():
            self.unknown[name] = self.unknown.get(name, 0) + times
        return f"{len(found['writes'])} devices written by the program"

    def _read_names(self, path, rel, *_):
        res = tag_import.load(path)
        if res["error"]:
            return res["error"]
        found = [(c["address"], c["name"], c["type"], c["comment"]) for c in res["candidates"] if c["address"]]
        plain = comment_list(path) if path.lower().endswith(".csv") else []
        if len(plain) > len(found):                                # a heading the tag import does not know: it only guessed some rows
            found = [(address, comment, "", "") for address, comment in plain]
        for address, name, type_text, comment in found:
            self._name(address, name, type_text, comment, rel)
        return f"{len(found)} names"

    def _read_symbols(self, path, rel, *_):
        rows = step7_symbols(path)
        for address, name, type_text, comment in rows:
            self._name(address, name, type_text, comment, rel)
        return f"{len(rows)} signals"

    def _read_drawing(self, path, rel, use_ocr, progress, cancelled):
        lines, note = drawing_text(path, use_ocr, progress, cancelled)
        self.pages += [(rel, page, text) for page, text in lines]
        return note

    def finish(self):
        """Give every signal its role and its drawing pages, best first."""
        where = {}
        for rel, page, text in self.pages:
            for token in re.findall(r"(?<![\w.])%?[A-Z]{1,2} ?\d{1,5}(?:\.\d)?(?![\w.])", text.upper()):
                key = token.replace(" ", "").lstrip("%")
                key = {"E": "I", "A": "Q"}.get(key[0], key[0]) + key[1:] if "." in key else key      # German drawings: E = input, A = output
                hits = where.setdefault(key, [])
                if (rel, page) not in [h[:2] for h in hits]:
                    hits.append((rel, page, text))
        for s in self.signals.values():
            s["pages"] = where.get(s["address"], [])
            s["role"], s["score"], s["why"] = judge(f"{s['name']} {s['comment'].split('; also')[0]}", s["writes"])
        return self.sorted()

    def sorted(self):
        return sorted(self.signals.values(), key=lambda s: (-s["score"], not s["name"], s["address"][:1], int(re.sub(r"\D", "", s["address"].split(".")[0]) or 0)))


def when_text(signal, limit=140):
    """One line for the table: what turns it on."""
    on = [w for w in signal["writes"] if w["op"] != "RST" and not w["op"].startswith("ZRST")]
    if not on:
        return "only reset by the program" if signal["writes"] else ("an input: the program only reads it" if signal["reads"] else "")
    text = on[0]["when"] + (f"   (+{len(on) - 1} more)" if len(on) > 1 else "")
    return text if len(text) <= limit else text[:limit - 3] + "..."


def named(text, signals):
    """The condition with each device's name behind it: X20 (StartPB) AND NOT M5."""
    def one(m):
        s = signals.get(m.group(0).upper())
        return f"{m.group(0)} ({s['name']})" if s and s["name"] else m.group(0)
    return re.sub(r"\b[A-Z]{1,2}\d{1,5}\b", one, text)


def detail(signal, signals):
    """The full evidence for one signal, as text."""
    s = signal
    lines = [f"{s['address']}  {s['name']}".strip() + (f"  ({s['comment']})" if s["comment"] else "")]
    if s["role"]:
        lines.append(f"Could be: {ROLES[s['role']]}   because of {'; '.join(s['why'])}")
    if s["copies"]:
        lines.append("Copied to: " + ", ".join(s["copies"]))
    for w in s["writes"]:
        extra = f" {w['with']}" if w["with"] else ""
        lines.append(f"{w['op']}{extra}  when  {named(w['when'], signals)}   [{w['source']} step {w['step'] or '?'}{', ' + w['section'].strip() if w['section'] else ''}]")
    for rel, page, text in s["pages"][:8]:
        lines.append(f"Drawing: {rel} page {page}: {text[:120]}")
    return "\n".join(lines)


def candidate(signal, protocol):
    """The signal as a tag_import candidate, so that it can be added to a connection the normal way."""
    return tag_import._candidate(signal["name"] or signal["address"], signal["address"], signal["type"], signal["comment"], "project files", protocol)


def to_csv(signals):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["Could be", "Address", "Name", "Comment", "Turned on when", "Why", "Drawing pages"])
    for s in signals:
        w.writerow([ROLES.get(s["role"], ""), s["address"], s["name"], s["comment"], when_text(s, 2000), "; ".join(s["why"]), "; ".join(f"{r} p{p}" for r, p, _t in s["pages"])])
    return out.getvalue()
