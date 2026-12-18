"""quick_diff.py -- a small, by-hand confirmation tool: compare two or more SNAPSHOTS taken at different, clearly
labelled machine states (for example "running" and "stopped") and list every address that moved between them. Pure
logic, no screen; works on the same {byte_addr: 0-255} snapshot shape as value_finder.py and discovery.word_series, so
a scan or a Read a Value watch-list can feed it straight in.

This is NOT the long discovery engine (discovery.py): it is a quick, on-purpose check -- "does this address really
drop to zero when the operator says the machine stopped?" -- over a handful of states the engineer captured on
purpose, not an unattended multi-hour probe.
"""
import value_finder as vf

DEFAULT_ENCODINGS = ("u8", "u16", "s16", "u16/10", "u32 ABCD", "u32 CDAB", "float32 ABCD", "float32 CDAB")


def diff_states(states, encodings=DEFAULT_ENCODINGS):
    """states: {label: snapshot} (at least 2 labelled snapshots). Returns one row per (address, encoding) that differs
    between at least two states: {"addr", "encoding", "values": {label: value}, "changed_between": [(a, b), ...]}.
    An address only some states can build (missing bytes) is skipped for that encoding, not guessed at."""
    labels = list(states)
    if len(labels) < 2:
        return []
    addrs = sorted(set.intersection(*(set(s) for s in states.values())))
    rows = []
    for addr in addrs:
        per_encoding = {}
        for label, snap in states.items():
            built = vf.encodings(snap, addr)
            for e in encodings:
                if e in built:
                    per_encoding.setdefault(e, {})[label] = built[e]
        for e, values in per_encoding.items():
            if len(values) != len(labels) or len(set(values.values())) < 2:
                continue
            changed_between = [(a, b) for i, a in enumerate(labels) for b in labels[i + 1:] if values[a] != values[b]]
            rows.append({"addr": addr, "encoding": e, "values": dict(values), "changed_between": changed_between})
    return rows


def follows_run_state(rows, running_labels, stopped_labels, near_zero=0.5):
    """From diff_states rows, the ones that look like they track run/stop: near zero in EVERY stopped state and
    clearly non-zero in EVERY running state. A speed or rate register often behaves this way even when it is not an
    obvious bit; `near_zero` is how close to 0 still counts as stopped."""
    out = []
    for row in rows:
        v = row["values"]
        if all(abs(v[s]) <= near_zero for s in stopped_labels) and all(abs(v[r]) > near_zero for r in running_labels):
            out.append(row)
    return out
