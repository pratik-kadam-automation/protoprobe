"""Find tag candidates in a file the engineer already has: an Excel/CSV tag list or export, or a PDF (a printed tag list, a
programme listing, an I/O list). Reads only text; nothing here talks to a PLC or the network.

What it can and cannot do (say this in the screen too):
- It finds LINES that carry an address (Siemens %I0.0 / %MW10 / DB1.DBW4, Mitsubishi D100, Modbus 40001) plus a name and a comment.
- A PDF cannot be turned back into ladder logic, and a scanned PDF (a picture of paper) has no text at all: it is refused with a message.
- Every candidate is a GUESS to confirm on the machine. The ranking comes only from the words in the name/comment.
"""
import csv
import io
import os
import re

import s7_address

# --- address patterns -------------------------------------------------------------------------------------------
_S7_ABS = re.compile(r"^%?([IQM])([BWD]?)(\d+)(?:\.([0-7]))?$", re.I)
_S7_DB = re.compile(r"^%?DB(\d+)\.DB([XBWD])(\d+)(?:\.([0-7]))?$", re.I)
_MC = re.compile(r"^([DWRM]|TN|TS|TC|CN|CS|CC)(\d{1,5})$")
_MC_XY = re.compile(r"^([XY])(\d[0-9A-F]{0,4})$")          # written in octal (FX) or hex (Q, L, iQ-R): the connection says which
_MODBUS = re.compile(r"^([34])(\d{4})$")
# Mitsubishi devices ProtoProbe can list but not read yet: X / Y are octal (X7, then X10), C / T are counters and timers.
_MC_UNREAD = re.compile(r"^(C|T|S|B|F|V|L)(\d{1,5})$")
_S7_TYPES = {"int": "int16", "uint": "uint16", "word": "uint16", "dint": "int32", "udint": "uint32", "dword": "uint32",
             "real": "float32_be"}
_TYPE_WORDS = {"bool", "byte", "int", "uint", "word", "dint", "udint", "dword", "real", "lreal", "string", "char", "time", "sint", "usint"}

# --- ranking by words -------------------------------------------------------------------------------------------
_ROLES = (
    ("state", "run state / status (OEE availability)", ("run", "running", "status", "state", "auto", "manual", "fault", "alarm", "error",
                                                         "stop", "stopped", "ready", "idle", "e-stop", "estop", "emergency", "mode", "start")),
    ("production", "production count (OEE performance / quality)", ("count", "counter", "qty", "quantity", "pieces", "parts", "produced",
                                                                     "good", "reject", "scrap", "bad", "cycle", "total", "batch", "output")),
    ("predictive", "condition value (predictive)", ("temp", "temperature", "pressure", "vibration", "current", "speed", "rpm", "hours",
                                                    "torque", "voltage", "power", "flow", "level", "load", "frequency", "amps")),
)


def rank(text):
    """(role, why, score) from the words of a name/comment. Letters-only word match, so 'Machine_Running' finds 'running'."""
    words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "").lower()))
    best = ("", "", 0)
    for role, why, keys in _ROLES:
        hit = sorted(words & set(keys))
        if hit and len(hit) > best[2]:
            best = (role, f"{why}: the text says {', '.join(hit)}", len(hit))
    return best


# --- one address -> a tag --------------------------------------------------------------------------------------
def parse_address(addr, name, type_text="", hint=None):
    """(protocol, tag dict, None) or (protocol or None, None, why_not). hint = the protocol of the connection the tags go to: a bare M10 is
    a Siemens flag in one PLC and a Mitsubishi relay in another, the connection decides."""
    a = (addr or "").strip().replace(" ", "")
    dtype = _S7_TYPES.get((type_text or "").strip().lower())
    is_bool = (type_text or "").strip().lower() == "bool"
    m = _S7_DB.match(a)
    if m:
        db, w, byte, bit = int(m.group(1)), m.group(2).upper(), int(m.group(3)), m.group(4)
        return _s7(name, "DB", db, w, byte, bit, dtype)
    m = _S7_ABS.match(a)
    bare_m = bool(m) and m.group(1).upper() == "M" and not m.group(2) and m.group(4) is None
    if m and not (bare_m and hint == "mc_protocol_3e"):
        area, w, byte, bit = m.group(1).upper(), m.group(2).upper() or ("X" if m.group(4) is not None else ""), int(m.group(3)), m.group(4)
        if not w:
            return "s7comm", None, "an address like I0 / M10 without B, W, D or a bit cannot say how wide it is"
        return _s7(name, area, 0, w, byte, bit, dtype)
    m = _MC.match(a.upper())
    if m:
        return _mc(name, m.group(1), int(m.group(2)), "bit" if m.group(1) in ("TS", "TC", "CS", "CC") or (m.group(1) == "M" and is_bool) else "int16")
    m = _MC_XY.match(a.upper())
    if m:
        return _mc(name, m.group(1), m.group(2), "bit")
    m = _MODBUS.match(a)
    if m:
        rtype = "holding" if m.group(1) == "4" else "input"
        return "modbus_tcp", {"name": name, "address": int(m.group(2)) - 1, "register_type": rtype, "data_type": "int16",
                              "multiplier": 1.0, "offset": 0.0, "mqtt_key": name}, None
    m = _MC_UNREAD.match(a.upper())
    if m:
        code, digits = m.group(1), m.group(2)
        if code in ("T", "C"):                                   # one name, two things: the running value and the contact
            if is_bool or dtype == "int16" or dtype == "uint16":
                return _mc(name, code + ("S" if is_bool else "N"), int(digits), "bit" if is_bool else "int16")
            what = "timer" if code == "T" else "counter"
            return "mc_protocol_3e", None, f"{what} {code}{digits}: add it by hand as {code}N{digits} (its value) or {code}S{digits} (its contact)"
        return "mc_protocol_3e", None, f"device {code}{digits}: ProtoProbe cannot read {code} devices yet"
    if is_bool:
        return None, None, "not an address ProtoProbe understands"
    return None, None, "not an address ProtoProbe understands"


def _mc(name, code, number, data_type):
    return "mc_protocol_3e", {"name": name, "device_code": code, "device_number": number, "data_type": data_type, "multiplier": 1.0, "offset": 0.0, "mqtt_key": name}, None


def _s7(name, area, db, letter, byte, bit, dtype):
    width = {"X": "bit", "B": "byte", "W": "word", "D": "dword"}[letter]
    if width == "bit" and bit is None:
        return "s7comm", None, "a bit address needs a bit number (0 to 7)"
    try:
        return "s7comm", s7_address.build_tag(name, area, width, db, byte, bit or 0, data_type=dtype if dtype in s7_address.data_types_for(width) else None), None
    except ValueError as exc:
        return "s7comm", None, str(exc)


def _clean_name(raw):
    return re.sub(r"[^A-Za-z0-9_.\-\[\]]+", "_", str(raw).strip()).strip("_")[:100]


def _is_address(tok):
    t = tok.strip().replace(" ", "")
    return bool(_S7_ABS.match(t) or _S7_DB.match(t) or _MC.match(t.upper()) or _MODBUS.match(t))


# --- candidates -------------------------------------------------------------------------------------------------
def _candidate(name, address, type_text, comment, source, hint=None):
    name = _clean_name(name) or _clean_name(address)
    proto, tag, why_not = parse_address(address, name, type_text, hint)
    role, why, score = rank(f"{name} {comment}")
    return {"name": name, "address": address.strip(), "type": (type_text or "").strip(), "comment": (comment or "").strip()[:200],
            "protocol": proto, "tag": tag, "why_not": why_not, "role": role, "why": why, "score": score, "source": source}


_HEAD = {
    "name": ("name", "symbol", "tag", "tag name", "variable", "signal", "designation", "symbolic name", "label", "label name"),
    "address": ("address", "logical address", "absolute address", "operand", "addr", "device", "register", "io address",
                "assign (device/label)"),
    "type": ("data type", "datatype", "type", "format"),
    "comment": ("comment", "description", "remark", "remarks", "note", "notes", "text", "meaning", "function", "english"),
}


def from_table(rows, source="table", hint=None):
    """Candidates from rows of text. The header row is found by its column names (any order); without one the rows are read as text lines."""
    rows = [[str(c).strip() for c in r] for r in rows if any(str(c).strip() for c in r)]
    for i, r in enumerate(rows[:15]):
        low = [c.lower() for c in r]
        col = {k: next((low.index(h) for h in hs if h in low), None) for k, hs in _HEAD.items()}
        if col["address"] is not None and (col["name"] is not None or col["comment"] is not None):
            com_cols = [j for j, c in enumerate(low) if c in _HEAD["comment"]]
            addr_cols = [j for j, c in enumerate(low) if c in _HEAD["address"]]
            out = []
            for n, row in enumerate(rows[i + 1:], start=i + 2):
                get = lambda k: row[col[k]] if col[k] is not None and col[k] < len(row) else ""
                addr = next((row[j] for j in addr_cols if j < len(row) and row[j].strip()), "")  # GX Works3 has an empty "Address" beside "Assign"
                if addr:
                    comment = next((row[j] for j in com_cols if j < len(row) and row[j].strip()), "")
                    comment = re.sub(r"^" + re.escape(addr) + r"\s*=\s*", "", comment, flags=re.I)  # GX Works3: "X0=Feed_Ready"
                    out.append(_candidate(get("name") or comment, addr, get("type"), comment, f"{source} row {n}", hint))
            return out
    return from_lines([" | ".join(r) for r in rows], source, hint)


def from_lines(lines, source="text", hint=None):
    out = []
    for n, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        toks = [t.strip() for t in re.split(r"\s{2,}|\t|\||;", line) if t.strip()]
        if len(toks) < 2:
            toks = line.split()
        a_i = next((i for i, t in enumerate(toks) if _is_address(t)), None)
        if a_i is None:
            continue
        rest = [t for i, t in enumerate(toks) if i != a_i]
        type_text = next((t for t in rest if t.lower() in _TYPE_WORDS), "")
        rest = [t for t in rest if t.lower() not in _TYPE_WORDS]
        before = [t for t in toks[:a_i] if t.lower() not in _TYPE_WORDS]
        name = before[0] if before else (rest[0] if rest else toks[a_i])
        comment = " ".join(t for t in rest if t != name)
        out.append(_candidate(name, toks[a_i], type_text, comment, f"{source} line {n}", hint))
    return out


def dedupe(cands):
    seen, out = set(), []
    for c in cands:
        key = (c["name"], c["address"].upper())
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


# --- files ------------------------------------------------------------------------------------------------------
def pdf_lines(path):
    """Text lines of a PDF, or (None, message). Needs the pypdf package; a PDF without text (a scan) says so."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None, "Reading a PDF needs the 'pypdf' package (it is in requirements.txt and in the installer)."
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                return None, "The PDF is password protected."
        lines = []
        for page in reader.pages:
            lines.extend((page.extract_text() or "").splitlines())
    except Exception as exc:  # pypdf raises many kinds of error for damaged files
        return None, f"The PDF could not be read: {exc}"
    if not any(l.strip() for l in lines):
        return None, "This PDF has no text in it (a scan or a picture). Read it on the Project files screen, or export the list to Excel/CSV."
    return lines, None


def decode_text(data):
    """Text from bytes. GX Works3 saves its CSV exports as UTF-16 (little endian, with a byte-order mark); Excel's CSV is often UTF-8 with a mark."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    sample = data[:200]
    if len(sample) >= 4 and sample.count(b"\x00") >= len(sample) // 4:  # UTF-16 without a mark: about half the bytes are zero
        return data.decode("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be", "replace")
    return data.decode("utf-8", "replace")


def text_rows(text):
    """Rows of a tab-, semicolon- or comma-separated export. The separator is the one used most over the first lines, so a title line
    with a comma above a tab-separated table does not fool it."""
    text = str(text)
    lines = [l for l in text.splitlines() if l.strip()][:10]
    delim = max(("\t", ";", ","), key=lambda d: sum(l.count(d) for l in lines))
    return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]


# --- a program listing (GX Works3 "Step No. / Instruction / I/O (Device)") ----------------------------------------
_PROG_DEVICE = re.compile(r"^(X|Y|M|D|C|T|S|B|W|R|F|V|L)(\d{1,5})$")
_PROG_WORD = {"D", "W", "R"}


def is_program_listing(rows):
    for r in rows[:15]:
        low = [c.strip().lower() for c in r]
        if "instruction" in low and any(c.startswith("i/o") for c in low):
            return True
    return False


def from_program_listing(rows, source="program", hint=None):
    """One candidate per device the program uses, with the rung comments it sits under and how it is used. A program only says where a
    device is used, never what it means: the section titles (e.g. 'AUTO CYCLE TIME') are the best hint it carries."""
    head_i = next(i for i, r in enumerate(rows[:15]) if "instruction" in [c.strip().lower() for c in r])
    low = [c.strip().lower() for c in rows[head_i]]
    ci = low.index("instruction")
    di = next(i for i, c in enumerate(low) if c.startswith("i/o"))
    li = next((i for i, c in enumerate(low) if c.startswith("line statement")), None)
    si = next((i for i, c in enumerate(low) if c.startswith("step")), None)
    section, seen, labels = "", {}, set()
    for row in rows[head_i + 1:]:
        cell = lambda k: row[k].strip() if k is not None and k < len(row) else ""
        if cell(li):
            section = cell(li)
        dev = cell(di).upper()
        if not dev or re.fullmatch(r"[KHEPN]\d+|SM\d+|SD\d+|ST\d+|LC\d+|LT\d+|LS\d+|Z\d+|U\S*", dev):
            continue
        m = _PROG_DEVICE.match(dev)
        if not m:
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", cell(di)):
                labels.add(cell(di))  # a label name: the program uses names, the addresses are in the label list
            continue
        e = seen.setdefault(dev, {"n": 0, "step": cell(si), "sections": [], "writes": False})
        e["n"] += 1
        if section and section not in e["sections"]:
            e["sections"].append(section)
        if cell(ci).upper() in ("OUT", "SET", "RST", "MOV", "DMOV", "INC", "DEC", "PLS", "PLF", "ADD", "SUB", "MUL", "DIV"):
            e["writes"] = True
    out = []
    for dev, e in seen.items():
        word = dev[0] in _PROG_WORD
        where = "; ".join(e["sections"][:3]) or "no section title"
        comment = f"used {e['n']} time(s), first at step {e['step'] or '?'}, {'written' if e['writes'] else 'only read'} by the program; under: {where}"
        out.append(_candidate(dev, dev, "Int" if word else "" if dev[0] in "TC" else "Bool", comment, f"{source} step {e['step'] or '?'}", hint))
    for name in sorted(labels):
        c = _candidate(name, "", "", "a label name used in the program; the address is in the global label list", f"{source}")
        c["tag"], c["protocol"], c["why_not"] = None, None, "a label name, not an address: import the global label list (X / Y / M / D) as well"
        out.append(c)
    return out


def load(path, hint=None):
    """-> {"candidates": [...], "error": str|None, "kind": "pdf"|"xlsx"|"csv"}"""
    import commissioning as cm
    ext = os.path.splitext(path)[1].lower()
    base = os.path.basename(path)
    try:
        if ext == ".pdf":
            lines, err = pdf_lines(path)
            if err:
                return {"candidates": [], "error": err, "kind": "pdf"}
            return {"candidates": dedupe(from_lines(lines, "PDF", hint)), "error": None, "kind": "pdf"}
        with open(path, "rb") as fh:
            data = fh.read()
        if ext in (".xlsx", ".xlsm"):
            return {"candidates": dedupe(from_table(cm.read_xlsx_rows(data), "Excel", hint)), "error": None, "kind": "xlsx"}
        if ext in (".csv", ".txt", ".tsv", ".asc", ".sdf"):
            rows = text_rows(decode_text(data))
            cands = from_program_listing(rows, hint=hint) if is_program_listing(rows) else from_table(rows, "text", hint)
            return {"candidates": dedupe(cands), "error": None, "kind": "csv"}
        return {"candidates": [], "error": f"{base}: ProtoProbe reads .xlsx, .csv, .txt and .pdf here.", "kind": ext}
    except Exception as exc:
        return {"candidates": [], "error": f"{base} could not be read: {exc}", "kind": ext}


# --- plain words: what the file looks like, and does that match the connection --------------------------------------
FAMILIES = {  # protocol -> (name for people, the letters it uses)
    "s7comm": ("Siemens S7", "I, Q, M and DB"),
    "mc_protocol_3e": ("Mitsubishi", "X, Y, M, D, W and R"),
    "modbus_tcp": ("Modbus", "numbers like 40001"),
}
_FAMILY_OF = {"modbus_rtu": "modbus_tcp"}


def _letters(cands, proto):
    seen = []
    for c in cands:
        if c["protocol"] != proto:
            continue
        m = re.match(r"^%?(DB|[A-Za-z]+)", c["address"].strip())
        t = m.group(1).upper() if m else ""
        if proto == "modbus_tcp":
            t = "4xxxx"
        if t and t not in seen:
            seen.append(t)
    return seen


def _join(words):
    return " and ".join([", ".join(words[:-1]), words[-1]]) if len(words) > 1 else (words[0] if words else "")


def explain(conn_protocol, cands, connections=None):
    """One short, plain paragraph for the import window: what was found, and whether it matches the selected connection.
    connections = {name: connection} lets it point at a connection of the right family that already exists."""
    mine = _FAMILY_OF.get(conn_protocol, conn_protocol)
    my_name = FAMILIES.get(mine, (conn_protocol, ""))[0]
    if not cands:
        return ("No address found. ProtoProbe looks for a column or lines with addresses such as Siemens %I0.0 / %MW10 / DB1.DBW4, "
                "Mitsubishi D100 / X0 / Y10 / M10 or Modbus 40001. Check that the file has them.")
    counts = {}
    for c in cands:
        if c["protocol"]:
            counts[c["protocol"]] = counts.get(c["protocol"], 0) + 1
    if not counts:
        if all(not c["address"] for c in cands):
            return ("These are label NAMES: the file has no device address (X, Y, M, D) for them, so ProtoProbe cannot say where they live in the PLC. "
                    "In GX Works3 export the global label list that shows the Assign (Device/Label) column, or the I/O list, and import that file too.")
        return "Names were found but none of them is an address ProtoProbe knows, so nothing can be added."
    top = max(counts, key=counts.get)
    top_name, top_letters = FAMILIES[top]
    fit = sum(1 for c in cands if fits(conn_protocol, c))
    if top != mine and counts[top] * 2 >= sum(counts.values()):
        text = (f"Detected {_join(_letters(cands, top))} addresses ({top_name} style, {counts[top]} of {len(cands)} rows). "
                f"The selected connection is {my_name}"
                + (f" (it uses {FAMILIES[mine][1]})" if mine in FAMILIES else "") + ". You may have the wrong PLC type or the wrong connection selected.")
        same = [n for n, c in (connections or {}).items() if _FAMILY_OF.get(c.protocol, c.protocol) == top]
        if same:
            text += f" Your connection \"{same[0]}\" is {top_name}: select it and import again."
        else:
            text += f" Add a {top_name} connection (Add Connection, choose the PLC type) and import again."
        return text
    text = f"{fit} of {len(cands)} rows can be added to this {my_name} connection."
    if fit < len(cands):
        text += " The others are listed with the reason in the last column (for example a timer T5 that needs TN5 or TS5, or an address of another PLC family)."
    return text


def sort_best_first(cands):
    return sorted(cands, key=lambda c: (-c["score"], c["tag"] is None, c["name"].lower()))


def fits(conn_protocol, cand):
    """Can this candidate become a tag of a connection with this protocol?"""
    if cand["tag"] is None:
        return False
    p = cand["protocol"]
    return p == conn_protocol or (p == "modbus_tcp" and conn_protocol == "modbus_rtu")


def add_to_connection(conn, cands, output=False):
    """Add the candidates that fit conn (new names only). With output=True every kept tag is also ticked for the output JSON under its name.
    -> (added, already_there, does_not_fit)"""
    added = already = misfit = 0
    for c in cands:
        if not fits(conn.protocol, c):
            misfit += 1
            continue
        old = next((t for t in conn.tags if t["name"] == c["tag"]["name"]), None)
        if old is not None:
            already += 1
            tag = old
        else:
            tag = dict(c["tag"])
            conn.tags.append(tag)
            added += 1
        if output:
            tag["output"] = tag.get("output") or tag["name"]
    return added, already, misfit
