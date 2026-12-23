"""crosswalk.py -- resolve the gap between a P&ID instrument tag (e.g. ScottDuncanAI/PID-to-Knowledge-Graph's
`Instrument.tag`, such as "FIT-0502") and the actual register a PLC or gateway exposes for it. The drawing names a
point; this module links that name to a proven address and a historian/SCADA tag, using ProtoProbe's own
`value_finder` (find a known reading in a snapshot) and `cross_check` (two tags that should agree) -- never by
guessing from the names alone.

A row's `match_method` is the honesty marker:
    "unresolved"          -- nothing links this P&ID tag to a register yet.
    "naming_convention"   -- the historian tag's own text embeds the P&ID tag (set by the caller, not here).
    "engineer_confirmed"  -- a person picked a value_finder candidate and typed the historian tag themselves.
A row never reaches "engineer_confirmed" on its own; `confirm_match` always needs a person's choice.
"""
import json

import value_finder

CONTROL_LOCATIONS = ("plc", "dcs", "scada", "sis")          # Instrument.location values worth resolving


def load_pid_instruments(path):
    """Every Instrument node of a P&ID graph.json (graph.schema.json's Node shape): {pid_tag, loop_key, location}.
    A node with no `tag` is skipped -- an untagged item has nothing for a historian to key on."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for node in data.get("nodes", []):
        if node.get("type") != "Instrument" or not node.get("tag"):
            continue
        out.append({"pid_tag": node["tag"], "loop_key": node.get("attributes", {}).get("loop_key"),
                     "location": node.get("attributes", {}).get("location")})
    return out


def new_row(pid_tag, loop_key=None, location=None):
    return {"pid_tag": pid_tag, "loop_key": loop_key, "location": location, "historian_tag": None,
            "source_register": None, "match_method": "unresolved", "confidence": 0.0, "evidence": None,
            "reviewed_by": None, "reviewed_at": None}


def new_crosswalk(instruments):
    """One unresolved row per P&ID instrument, in the order given."""
    return [new_row(i["pid_tag"], i.get("loop_key"), i.get("location")) for i in instruments]


def words_to_byte_snapshot(protocol, words):
    """`DriverReader.read_region()` returns {address: 16-bit word}; `value_finder` wants a true byte map. For
    Siemens (step 2, already byte-addressed) the key IS the byte address, so the word just splits in place. For
    MC/Modbus (step 1, word-addressed: consecutive words are consecutive REGISTERS, not consecutive bytes) address
    n is treated as byte pair (2n, 2n+1) -- the same big-endian-over-consecutive-bytes convention `value_finder`
    and `discovery.word_series` already use, just anchored at a register boundary instead of a real byte address.
    """
    byte_per_word = 2 if protocol == "s7comm" else 1
    out = {}
    for addr, value in words.items():
        b = addr if byte_per_word == 2 else addr * 2
        out[b] = (value >> 8) & 0xFF
        out[b + 1] = value & 0xFF
    return out


def resolve_candidates(snapshot, known_value, tolerance=0.02):
    """Every plausible register for one HMI/narrative reading, closest first -- see `value_finder.find_known_value`.
    These are candidates to show a person, never a fact to save on their own."""
    return value_finder.find_known_value(snapshot, known_value, tolerance)


def confirm_match(row, candidate, historian_tag, reviewed_by, evidence=None):
    """A person picked one candidate (a dict from `resolve_candidates`) and is typing the historian tag that reads
    it. Confidence comes from the candidate's own closeness (`diff`), never copied from anything on the P&ID side
    -- a drawing being hard to read and a tag match being uncertain are different kinds of doubt."""
    row["historian_tag"] = historian_tag
    row["source_register"] = f"{candidate['addr']} ({candidate['encoding']})"
    row["match_method"] = "engineer_confirmed"
    row["confidence"] = 1.0 if candidate["diff"] == 0 else max(0.0, 1.0 - min(candidate["diff"] / max(abs(candidate["value"]), 1.0), 1.0))
    row["evidence"] = evidence or f"value_finder match, diff {candidate['diff']:g}, confirmed by {reviewed_by}"
    row["reviewed_by"] = reviewed_by
    return row


def verify_pair(row_a, row_b, cross_check_result):
    """`cross_check_result` is one row from `cross_check.compare_pair()` (or `compare_pairs`) over the two rows'
    historian tags. Agreement raises both rows' confidence above a lone engineer_confirmed match (two independent
    readings of the same real quantity agreeing is the strongest evidence this module can show); a disagreement
    is a reason to look at the crosswalk itself, not at the PLC -- it is surfaced, never silently dropped."""
    if cross_check_result["ok"] is True:
        for row in (row_a, row_b):
            row["confidence"] = max(row["confidence"], 0.95)
            row["evidence"] = (row["evidence"] or "") + f"; cross-checked against {row_b['pid_tag'] if row is row_a else row_a['pid_tag']}, agreed"
    return cross_check_result


def missing_links(rows, control_locations=CONTROL_LOCATIONS):
    """QA finding: instruments the P&ID graph says live in the control system but that have no resolved historian
    link yet -- the crosswalk's equivalent of 'this item on the drawing was never checked'."""
    return [r for r in rows if r["location"] in control_locations and r["match_method"] == "unresolved"]


def save_crosswalk(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"schema": "pid-historian-crosswalk/1", "rows": rows}, f, indent=2)


def load_crosswalk(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["rows"]
