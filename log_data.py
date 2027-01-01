"""log_data.py -- logs for the Log lab: gateway JSON, CSV (raw, whole day, dashboard export) and live readings become signals. No screens, no network; files are only read.

A missing reading stays missing: it is a gap, never a zero and never a guess."""
import bisect
import csv
import datetime
import json
import math
import os
import re
import statistics

TIME_NAMES = ("time", "time_ist", "timestamp", "datetime", "date_time", "date", "ts", "timestamp_ms", "created_at")
GROUP_NAMES = ("furnace", "machine", "machine_id", "strand", "line", "device", "gateway_id")
NOT_SIGNALS = {"ttl", "tk", "shift_date", "shift_name", "gateway_id", "deployment_id", "machine_id"}
FORMATS = ("%b %d, %Y, %I:%M:%S %p", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%Y, %I:%M:%S %p", "%Y/%m/%d %H:%M:%S")
MAX_LIVE = 200_000


class Signal:
    """Readings in time order. gaps: the indexes whose line must not be joined to the reading before."""

    def __init__(self, name):
        self.name, self.t, self.v, self.missing, self.gaps, self.step = name, [], [], [], set(), 1.0

    def finish(self):
        """Sort, drop a second reading of the same moment (the same day opened twice), and find the gaps."""
        if any(a >= b for a, b in zip(self.t, self.t[1:])):
            both = dict(zip(self.t, self.v))
            self.t = sorted(both)
            self.v = [both[t] for t in self.t]
        self.missing = sorted(set(self.missing) - set(self.t))
        steps = [b - a for a, b in zip(self.t, self.t[1:])]
        self.step = statistics.median(steps) if steps else 1.0
        self.gaps = {i + 1 for i, d in enumerate(steps) if d > 5 * self.step}
        for m in self.missing:
            i = bisect.bisect_left(self.t, m)
            if 0 < i < len(self.t):
                self.gaps.add(i)
        return self

    def add_live(self, t, v):
        if self.t and t <= self.t[-1]:
            return
        if v is None:
            self.missing.append(t)
            return
        if self.t:
            late = t - self.t[-1] > 5 * self.step if len(self.t) > 3 else False
            if late or (self.missing and self.missing[-1] > self.t[-1]):
                self.gaps.add(len(self.t))
        self.t.append(t)
        self.v.append(v)
        if len(self.t) < 60:
            steps = [b - a for a, b in zip(self.t, self.t[1:])]
            self.step = statistics.median(steps) if steps else 1.0
        if len(self.t) > MAX_LIVE:                                  # the oldest tenth goes
            cut = MAX_LIVE // 10
            del self.t[:cut], self.v[:cut]
            self.gaps = {g - cut for g in self.gaps if g > cut}

    def copy(self):
        """The readings so far, for work on another thread while live values keep coming."""
        s = Signal(self.name)
        s.t, s.v, s.missing, s.gaps, s.step = list(self.t), list(self.v), list(self.missing), set(self.gaps), self.step
        return s

    def nearest(self, t):
        """Index of the reading closest to t, or None inside a gap or outside the log."""
        i = bisect.bisect_left(self.t, t)
        near = [k for k in (i - 1, i) if 0 <= k < len(self.t)]
        if not near:
            return None
        k = min(near, key=lambda k: abs(self.t[k] - t))
        if 0 < i < len(self.t) and i not in self.gaps:
            return k
        return k if abs(self.t[k] - t) <= 2 * self.step else None

    def span(self, a, b):
        """(first, last + 1) of the readings between two times."""
        return bisect.bisect_left(self.t, a), bisect.bisect_right(self.t, b)

    def two_state(self):
        return len(set(self.v[:5000])) <= 2 and len(set(self.v)) <= 2


def number(x):
    """A float, or None for an empty or unreadable cell. Yes / no words count as 1 / 0."""
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    text = str(x if x is not None else "").strip().lower()
    if text in ("true", "on"):
        return 1.0
    if text in ("false", "off"):
        return 0.0
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def moment(x):
    """Seconds since 1970 from a date text or an epoch number (seconds or milliseconds), or None. A time without a zone is this laptop's own time; 03/04 is read day first."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return x / 1000 if 1e12 < x < 1e13 else float(x) if 1e9 < x < 1e10 else None
    text = str(x or "").strip()
    if re.fullmatch(r"\d{10}(\.\d+)?|\d{13}", text):
        return moment(float(text))
    try:
        return datetime.datetime.fromisoformat(text).timestamp() if len(text) > 10 else None
    except ValueError:
        pass
    for f in FORMATS:
        try:
            return datetime.datetime.strptime(text, f).timestamp()
        except ValueError:
            continue
    return None


def values_of(item):
    """{name: value} of one gateway message: its "data", or its own plain fields."""
    values = item.get("data") if isinstance(item.get("data"), dict) else {k: v for k, v in item.items() if not isinstance(v, (dict, list))}
    return {k: v for k, v in values.items() if k.lower() not in NOT_SIGNALS and k.lower() not in TIME_NAMES}


def _rows_json(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    try:
        data = json.loads(text)
    except ValueError:
        data = [json.loads(line) for line in text.splitlines() if line.strip()]           # one message per line
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [data])
    for item in data:
        if isinstance(item, dict):
            when = next((moment(item[k]) for k in TIME_NAMES if k in item and moment(item[k]) is not None), None)
            yield when, "", values_of(item)


def _rows_csv(path):
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
    head = text[:4000]
    sep = max(",;\t", key=head.count)
    rows = csv.reader(text.splitlines(), delimiter=sep)
    first = next(rows, [])
    if any(moment(c) is not None for c in first):                                         # no heading line: the columns get numbers
        names, rest = [f"column {i + 1}" for i in range(len(first))], [first]
        at = next(i for i, c in enumerate(first) if moment(c) is not None)
    else:
        names, rest = [c.strip() for c in first], []
        low = [n.lower() for n in names]
        at = next((low.index(k) for k in TIME_NAMES if k in low), None)
        if at is None:
            raise ValueError("no time column (time, timestamp, date ...)")
    group = next((i for i, n in enumerate(names) if n.lower() in GROUP_NAMES), None)
    use = [i for i, n in enumerate(names) if n and i not in (at, group) and n.lower() not in NOT_SIGNALS and n.lower() not in TIME_NAMES]
    for source in (rest, rows):
        for row in source:
            if len(row) > at:
                yield moment(row[at]), (row[group].strip() if group is not None and len(row) > group else ""), {names[i]: row[i] for i in use if i < len(row)}


def load(path, signals, progress=None, cancelled=lambda: False, empty=None):
    """Add one file to `signals` {name: Signal}. empty: a set that gets the names which never had a reading. Returns a short note. Raises ValueError / OSError when it is not a log."""
    rows = _rows_json(path) if os.path.splitext(path)[1].lower() in (".json", ".jsonl", ".ndjson") else _rows_csv(path)
    found, used, bad = {}, 0, 0
    for n, (when, group, values) in enumerate(rows, 1):
        if n % 2000 == 0:
            if cancelled():
                break
            if progress:
                progress(n)
        if when is None:
            bad += 1
            continue
        used += 1
        for name, x in values.items():
            key = f"{group} {name}" if group else name
            s = found.get(key) or found.setdefault(key, Signal(key))
            v = number(x)
            if v is None:
                s.missing.append(when)
            else:
                s.t.append(when)
                s.v.append(v)
    if not used:
        raise ValueError("no row with a readable time")
    for key, s in found.items():
        if not s.t:
            if empty is not None and key not in signals:
                empty.add(key)
            continue
        if empty is not None:
            empty.discard(key)
        old = signals.get(key)
        if old is not None:
            s.t, s.v, s.missing = old.t + s.t, old.v + s.v, old.missing + s.missing
        signals[key] = s.finish()
    return f"{used} rows" + (f", {bad} without a time" if bad else "")


def activity(s):
    """How much a signal says: 0 for a flat one, low for a counter that only climbs, high for one that moves up and down."""
    if len(s.v) < 3:
        return 0.0
    v = s.v if len(s.v) < 4000 else s.v[::len(s.v) // 4000 + 1]
    low, high = min(v), max(v)
    if low == high:
        return 0.0
    moves = [b - a for a, b in zip(v, v[1:]) if b != a]
    if not moves:
        return 0.0
    turns = sum(1 for a, b in zip(moves, moves[1:]) if (a > 0) != (b > 0))
    spread = statistics.pstdev(v) / (high - low)
    return spread * (0.1 + min(1.0, 20 * turns / len(v)) + min(1.0, len(moves) / len(v)))


def _alike(a, b):
    """True when two signals move together almost exactly (drawing both says nothing new)."""
    if len(a.t) != len(b.t) or a.t[:1] != b.t[:1]:
        return False
    k = len(a.v) // 2000 + 1
    try:
        return abs(statistics.correlation(a.v[::k], b.v[::k])) > 0.98
    except statistics.StatisticsError:
        return False


def best(signals, count=4):
    """The names Auto draw picks: the liveliest ones, without near copies of each other."""
    out = []
    for name in sorted(signals, key=lambda n: -activity(signals[n])):
        if activity(signals[name]) > 0 and not any(_alike(signals[name], signals[o]) for o in out):
            out.append(name)
        if len(out) == count:
            break
    return out


def pairs(a, b, start, end):
    """[(time, value of a, value of b)] for the scatter: each reading of a with b's reading of the same moment. No partner: left out."""
    out = []
    i, j = a.span(start, end)
    reach = max(a.step, b.step)
    for k in range(i, j):
        m = b.nearest(a.t[k])
        if m is not None and abs(b.t[m] - a.t[k]) <= reach:
            out.append((a.t[k], a.v[k], b.v[m]))
    return out


def starts(s):
    """(times, rule): the moments a batch begins, from one signal. On / off signal: it switches on. Otherwise a counter: it falls back (kWh of the batch) or steps up (batches done),
    whichever it does more often. ([], "") when the signal does neither."""
    v = s.v
    if len(v) < 3:
        return [], ""
    if s.two_state():
        low = min(v)
        on = [s.t[i] for i in range(1, len(v)) if v[i - 1] == low < v[i]]
        return (on, "switches on") if on else ([], "")
    ups = sum(1 for a, b in zip(v, v[1:]) if b > a)
    downs = sum(1 for a, b in zip(v, v[1:]) if b < a)
    if downs * 5 > ups:                                                                   # it moves both ways: not a counter
        return [], ""
    size, peak, back = max(v) - min(v), v[0], []
    for i in range(1, len(v)):
        if v[i] < 0.5 * peak and peak > 0.05 * size:
            back.append(s.t[i])
            peak = v[i]
        peak = max(peak, v[i])
    steps = [s.t[i] for i in range(1, len(v)) if v[i] > v[i - 1]]
    if len(steps) <= len(v) / 20 and len(steps) > len(back):
        return steps, "steps up"
    return (back, "starts again from zero") if back else ([], "")


def spans(s, times):
    """[(start, end, finished)] of the batches of a signal. What lies before the first start is left out; the last one is not finished."""
    if not s.t:
        return []
    times = [t for t in sorted(set(times)) if s.t[0] <= t < s.t[-1]]
    return [(a, b, n + 1 < len(times)) for n, (a, b) in enumerate(zip(times, times[1:] + [s.t[-1]]))]


def at(s, t, part=None):
    """The value at a time, or None. part: a batch; the reading that ends it already belongs to the next one."""
    i = s.nearest(t)
    if i is not None and part and part[2] and s.t[i] >= part[1]:
        i = i - 1 if i not in s.gaps and s.t[i - 1] >= part[0] else None
    return None if i is None else s.v[i]


def typical(s, parts, points=60):
    """(curve, odd): the middle value of the finished batches at each time after the start, [(seconds, value)], and the index of the batch that is furthest from it, or None.
    Four finished batches are needed to call one odd, and it must be three times further away than the middle batch is."""
    done = [n for n, p in enumerate(parts) if p[2]]
    if len(done) < 4:
        return [], None
    size = statistics.median(parts[n][1] - parts[n][0] for n in done)
    grid = [size * k / points for k in range(points + 1)]
    rows = {n: [at(s, parts[n][0] + g, parts[n]) if parts[n][0] + g < parts[n][1] else None for g in grid] for n in done}
    curve = []
    for k, g in enumerate(grid):
        have = [rows[n][k] for n in done if rows[n][k] is not None]
        curve.append((g, statistics.median(have)) if len(have) * 2 >= len(done) else None)
    far = {}
    for n in done:
        d = [abs(x - c[1]) for x, c in zip(rows[n], curve) if x is not None and c is not None]
        if len(d) * 4 >= points:                                                          # a batch that is mostly a gap says nothing
            far[n] = statistics.fmean(d)
    odd = max(far, key=far.get) if len(far) >= 4 else None
    if odd is not None and (far[odd] <= 3 * statistics.median(far.values()) or far[odd] == 0):
        odd = None
    return [c for c in curve if c], odd


def crossings(s, limit, above=True):
    """[(start, end, worst value, how it ended)] for each time the signal is beyond a limit. How: "back" (a reading inside the limit again), "gap" (no reading after it) or "end" (the log
    ends). A gap is never counted as beyond the limit."""
    out, first, worst = [], None, None
    for i, v in enumerate(s.v):
        if first is not None and i in s.gaps:
            out.append((first, s.t[i - 1], worst, "gap"))
            first = None
        if v > limit if above else v < limit:
            first, worst = (s.t[i], v) if first is None else (first, max(worst, v) if above else min(worst, v))
        elif first is not None:
            out.append((first, s.t[i], worst, "back"))
            first = None
    if first is not None:
        out.append((first, s.t[-1], worst, "end"))
    return out


def columns(s, start, end, width, part=None):
    """What to draw between two times: a list of lines, each [(time, value), ...]. With more readings than pixels, each pixel keeps its lowest and highest value, so a short spike
    is never lost. part: one batch, and nothing of the next one."""
    i, j = s.span(start, end)
    if part:
        j = bisect.bisect_left(s.t, part[1]) if part[2] else j
    else:
        i, j = max(0, i - 1), min(len(s.t), j + 1)                                        # one outside on each side, so the line reaches the edge
    if i >= j:
        return []
    cuts = [i] + sorted(g for g in s.gaps if i < g < j) + [j]
    lines, every = [], (end - start) / max(1, width)
    for a, b in zip(cuts, cuts[1:]):
        if b - a <= 2 * max(1, width * (s.t[b - 1] - s.t[a]) / max(1e-9, end - start)) + 4:
            lines.append(list(zip(s.t[a:b], s.v[a:b])))
            continue
        line, k = [], a
        while k < b:
            m = max(k + 1, bisect.bisect_right(s.t, s.t[k] + every, k, b))
            part = s.v[k:m]
            lo, hi = min(part), max(part)
            first, second = (lo, hi) if part.index(lo) <= part.index(hi) else (hi, lo)
            line.append((s.t[k], first))
            if lo != hi:
                line.append((s.t[k], second))
            k = m
        lines.append(line)
    return lines


def clock(t, fine=False):
    return datetime.datetime.fromtimestamp(t).strftime("%d %b %H:%M:%S" if fine else "%d %b %H:%M")


def length(seconds):
    """'2 h 05 min', '3 min 20 s', '12 s'."""
    s = int(round(abs(seconds)))
    if s >= 86400:
        return f"{s // 86400} d {s % 86400 // 3600} h"
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60:02d} min"
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def show(v):
    return f"{v:,.0f}" if abs(v) >= 1000 and v == int(v) else f"{v:.6g}"


def ticks(start, end, most=8):
    """Round clock times for the time axis."""
    for step in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800):
        if (end - start) / step <= most:
            break
    base = datetime.datetime.fromtimestamp(start).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    t = base + math.ceil((start - base) / step) * step
    out = []
    while t <= end and len(out) < 60:
        out.append(t)
        t += step
    return out, step
