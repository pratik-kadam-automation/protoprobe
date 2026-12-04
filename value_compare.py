"""value_compare.py -- 'which tags hold the number I see on the HMI?' (inline on Live values). Pure functions.

A tag matches when its value is within the tolerance of the typed number, or when a common scale (x10, /10, x100, /100) makes it match: the PLC
often holds 425 for the 42.5 on the screen. Several tags can match at the same moment, so the engineer re-checks after the value changes on the machine:
a tag that matched every time (with a DIFFERENT typed value each time) is much more likely the right one. `Tracker` keeps that count."""

SCALES = ((1, ""), (10, " (x10)"), (0.1, " (/10)"), (100, " (x100)"), (0.01, " (/100)"))


def number(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def match(value, target, tolerance):
    """-> '' for no match, else a short text such as 'matches' or 'matches if the register is x10'."""
    v = number(value)
    if v is None:
        return ""
    for factor, note in SCALES:
        scaled = v * factor
        allowed = tolerance if factor == 1 else max(tolerance * 0.2, abs(target) * 0.005)      # a scaled match must be tighter: it is a guess about the scale
        if abs(scaled - target) <= allowed:
            return "matches" + (f" if scaled{note}" if note else "")
    return ""


class Tracker:
    """Counts, per tag, how many DIFFERENT typed values it matched. Re-checking with the same number does not add."""

    def __init__(self):
        self.hits = {}                       # key -> set of targets it matched
        self.targets = set()

    def check(self, items, target, tolerance):
        """items: {key: value}. -> {key: (text, number_of_different_targets_matched)} for the keys that match now."""
        self.targets.add(target)
        out = {}
        for key, value in items.items():
            text = match(value, target, tolerance)
            if text:
                self.hits.setdefault(key, set()).add(target)
                out[key] = (text, len(self.hits[key]))
        return out

    def reset(self):
        self.hits.clear()
        self.targets.clear()
