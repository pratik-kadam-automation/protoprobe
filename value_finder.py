"""value_finder.py -- turn a known HMI reading, or just several snapshots over time, into a short list of candidate register
addresses. Pure functions, no screens, no driver import: a snapshot is a plain {byte_addr: 0-255} dict (one entry per byte,
big-endian over consecutive addresses, the same convention as discovery.word_series), so this works equally for a byte pulled
straight off an S7 driver read and for a 16-bit Modbus register split into two bytes.

These are candidates, not facts: several encodings of unrelated bytes can land inside tolerance by accident, and a value that
changes during a scan is not proven to be the tag you think it is. A person still confirms on the machine.
"""
import struct


def encodings(snapshot, addr):
    """Every plausible interpretation of the value starting at byte `addr`: unsigned/signed byte, unsigned/signed word (plus
    scaled /10 and /100, the usual PLC convention for one decimal place), and unsigned/signed 32-bit int and float32 in both
    word orders (ABCD = big-endian as stored, CDAB = the two 16-bit words swapped, same convention as data_type names
    elsewhere in this app). A label this snapshot cannot build (bytes missing) is simply left out."""
    out = {}
    if addr in snapshot:
        b0 = snapshot[addr]
        out["u8"] = b0
        out["s8"] = b0 - 256 if b0 >= 128 else b0
    if addr in snapshot and addr + 1 in snapshot:
        u16 = (snapshot[addr] << 8) | snapshot[addr + 1]
        out["u16"] = u16
        out["s16"] = u16 - 65536 if u16 >= 32768 else u16
        out["u16/10"] = u16 / 10
        out["u16/100"] = u16 / 100
    if all(addr + i in snapshot for i in range(4)):
        abcd = sum(snapshot[addr + i] << (8 * (3 - i)) for i in range(4))
        cdab = ((abcd & 0xFFFF) << 16) | (abcd >> 16)              # the two words swapped, bytes within each word unchanged
        for label, u32 in (("ABCD", abcd), ("CDAB", cdab)):
            out[f"u32 {label}"] = u32
            out[f"s32 {label}"] = u32 - (1 << 32) if u32 >= (1 << 31) else u32
            out[f"u32 {label}/10"] = u32 / 10
            try:
                out[f"float32 {label}"] = struct.unpack(">f", u32.to_bytes(4, "big"))[0]
            except (OverflowError, ValueError):
                pass
    return out


def find_known_value(snapshot, known_value, tolerance=0.02):
    """Every (address, encoding) in one snapshot whose value is close to `known_value` read off the HMI (relative tolerance;
    a flat 0.05 near zero, where a relative tolerance means almost nothing). Sorted closest first."""
    allowed = max(tolerance * abs(known_value), 0.05)
    matches = []
    for addr in sorted(snapshot):
        for label, value in encodings(snapshot, addr).items():
            diff = abs(value - known_value)
            if diff <= allowed:
                matches.append({"addr": addr, "encoding": label, "value": value, "diff": diff})
    return sorted(matches, key=lambda m: m["diff"])


def find_known_pair(snapshot, value1, value2, tolerance=0.02, radius=12):
    """Pin down a DB/offset from TWO known HMI readings seen close together (a set point and a nearby constant, often): every
    pair of matches for value1 and value2 at most `radius` bytes apart, sorted by distance then closeness. Use this when a
    single known value alone turns up too many candidates."""
    m1, m2 = find_known_value(snapshot, value1, tolerance), find_known_value(snapshot, value2, tolerance)
    out = []
    for a in m1:
        for b in m2:
            if a["addr"] != b["addr"] and abs(a["addr"] - b["addr"]) <= radius:
                out.append({"addr1": a["addr"], "encoding1": a["encoding"], "value1": a["value"],
                            "addr2": b["addr"], "encoding2": b["encoding"], "value2": b["value"],
                            "distance": abs(a["addr"] - b["addr"]), "diff": a["diff"] + b["diff"]})
    return sorted(out, key=lambda m: (m["distance"], m["diff"]))


def scan_varying(samples, plausible_range=None, min_distinct=2):
    """Blind search across several time-ordered snapshots, no known value needed: every (address, encoding) that changed at
    least `min_distinct` times and, if `plausible_range` (low, high) is given, never left it. Good for spotting a live value
    without knowing in advance what it should read; expect noise -- confirm a hit with Read a Value before trusting it."""
    if not samples:
        return []
    addrs = sorted(set.intersection(*(set(s) for s in samples)))
    out = []
    for addr in addrs:
        per_label = {}
        for s in samples:
            for label, value in encodings(s, addr).items():
                per_label.setdefault(label, []).append(value)
        for label, values in per_label.items():
            if len(values) != len(samples):
                continue
            if plausible_range and not all(plausible_range[0] <= v <= plausible_range[1] for v in values):
                continue
            if len(set(values)) < min_distinct:
                continue
            out.append({"addr": addr, "encoding": label, "values": values, "first": values[0], "last": values[-1]})
    return out
