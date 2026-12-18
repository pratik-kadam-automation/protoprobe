"""cross_check.py -- pair up two watched values that are meant to read the same real-world quantity from two
independent places (two register blocks, two strands of a line, a raw register vs. the HMI's own display value) and
flag it when they disagree by more than expected. Pure logic, no screen: it works on the {name: (value, error)} shape
`read_tags_once()` already returns, so it drops straight onto the existing Read a Value watch list without a new
reading path.

A disagreement is a reason to look closer (wrong word order, wrong scale, the wrong address, or one side is simply
stale) -- it is not proof either side is wrong.
"""


def compare_pair(results, name_a, name_b, tolerance=0.02, label=None):
    """One pair from a `read_tags_once()`-shaped `results` dict. `tolerance` is relative to the larger of the two
    values, with a flat 0.05 floor so two near-zero readings are not flagged apart by rounding. `ok` is True (agree),
    False (a real disagreement) or None (could not be compared at all: a read failed, or a value is not numeric --
    that is a different problem, not a cross-check finding)."""
    label = label or f"{name_a} vs {name_b}"
    value_a, error_a = results.get(name_a, (None, "not read"))
    value_b, error_b = results.get(name_b, (None, "not read"))
    if error_a or error_b:
        reasons = [f"{name_a}: {error_a}" for _ in [1] if error_a] + [f"{name_b}: {error_b}" for _ in [1] if error_b]
        return {"label": label, "name_a": name_a, "name_b": name_b, "value_a": value_a, "value_b": value_b,
                "diff": None, "ok": None, "reason": "; ".join(reasons)}
    try:
        a, b = float(value_a), float(value_b)
    except (TypeError, ValueError):
        return {"label": label, "name_a": name_a, "name_b": name_b, "value_a": value_a, "value_b": value_b,
                "diff": None, "ok": None, "reason": "not a number"}
    allowed = max(tolerance * max(abs(a), abs(b)), 0.05)
    diff = abs(a - b)
    ok = diff <= allowed
    return {"label": label, "name_a": name_a, "name_b": name_b, "value_a": a, "value_b": b, "diff": diff, "ok": ok,
            "reason": "" if ok else f"differ by {diff:g} (more than {allowed:g} allowed)"}


def compare_pairs(results, pairs, tolerance=0.02):
    """pairs: an iterable of (name_a, name_b) or (name_a, name_b, label). One compare_pair() row per pair, in order."""
    out = []
    for p in pairs:
        name_a, name_b, label = (p[0], p[1], p[2]) if len(p) == 3 else (p[0], p[1], None)
        out.append(compare_pair(results, name_a, name_b, tolerance, label))
    return out


def disagreements(rows):
    """From compare_pairs() rows, the ones actually worth looking at: a real numeric disagreement (ok is False). A
    row with ok is None (a read failed, or a value was not numeric) is a different problem, not a cross-check finding."""
    return [r for r in rows if r["ok"] is False]
