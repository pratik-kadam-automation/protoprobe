"""logbook.py -- the operator's logbook against the machine's signals, for the Log lab. No screens, no network.

It answers one question: which signal tells the same story as the logbook? It measures and ranks; the engineer decides. Nothing is corrected, filled in or chosen for him."""
import bisect
import collections
import csv
import datetime
import io
import os
import re
import statistics

import log_data as ld

Entry = collections.namedtuple("Entry", "start end numbers text")                     # end may be None: only a start was written
Match = collections.namedtuple("Match", "kind signal rule score note parts bad")       # kind: run / start / amount. parts: [(from, to)] the rule is true. bad: [(from, to, what)] to look at
START_NAMES = ("on time", "on", "start", "start time", "from", "begin", "stop from", "time", "switch on", "in time")
END_NAMES = ("off time", "off", "end", "end time", "to", "stop", "stop time", "finish", "till", "until", "out time")
DAY_NAMES = ("date", "day")
MACHINE_NAMES = ("machine", "machine no", "machine name", "furnace", "furnace no", "fur no", "line", "strand", "unit", "press", "mc no")
CLOCK = re.compile(r"\s*(\d{1,2})\s*[:.;']\s*(\d{2})(?::(\d{2}))?\s*([ap])?\.?\s*(?:m\.?)?\s*$", re.I)
FEW = 4                                                                                # fewer entries than this can fit by chance


def clock_of(text):
    """(seconds after midnight, "a" / "p" / "") of 2:50, 14:50, 2.50 pm. None when it is not a time of day."""
    m = CLOCK.match(str(text or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    h, half = int(m.group(1)), (m.group(4) or "").lower()
    if half:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if half == "p" else 0)
    return h * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0), half


def day_of(text):
    """Midnight of a date such as 23/12/26, 23-12-2026 or 2026-12-23 (day first), or None."""
    text = str(text or "").strip()
    for f in ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(text, f).timestamp()
        except ValueError:
            continue
    return None


def rows_of(path):
    """The cells of a CSV or the first sheet of an Excel file, as text."""
    if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm"):
        import commissioning
        with open(path, "rb") as f:
            rows = commissioning.read_xlsx_rows(f.read())
        times = {i for row in rows[:15] for i, c in enumerate(row) if c.strip().lower() in START_NAMES + END_NAMES}
        return [[excel_cell(c, i in times) for i, c in enumerate(row)] for row in rows]
    with open(path, "rb") as f:
        raw = f.read()
    return split(raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace"))


def excel_cell(c, time_column=False):
    """Excel keeps a time as a part of a day and a date as a day number."""
    text = str(c if c is not None else "").strip()
    if re.fullmatch(r"0?\.\d+" if time_column else r"0?\.\d{3,}", text):
        s = round(float(text) * 86400)
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    if re.fullmatch(r"4\d{4}(\.\d+)?", text):
        when = datetime.datetime(1899, 12, 30) + datetime.timedelta(seconds=round(float(text) * 86400))
        return when.strftime("%d/%m/%Y" if "." not in text else "%d/%m/%Y %H:%M:%S")
    return text


def split(text):
    lines = [x for x in text.splitlines() if x.strip()]
    if not lines:
        return []
    head = "\n".join(lines[:20])
    sep = max("\t;,", key=head.count)
    if not head.count(sep):
        return [re.split(r"\s{2,}|\s+-\s+|\s+to\s+|(?<=\d)\s+(?=\d)", x.strip()) for x in lines]
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=sep)]


def _low(row):
    return [re.sub(r"[^a-z ]", "", c.lower()).strip() for c in row]


def machines(rows):
    """(column, [names]) when the book has a machine column with more than one machine in it, else (None, [])."""
    for n, row in enumerate(rows[:15]):
        low = _low(row)
        i = next((low.index(k) for k in MACHINE_NAMES if k in low), None)
        if i is not None and any(k in low for k in START_NAMES):
            names = list(dict.fromkeys(r[i].strip() for r in rows[n + 1:] if i < len(r) and r[i].strip()))
            return (i, names) if 1 < len(names) <= 50 else (None, [])
    return None, []


def read(rows, day, machine=""):
    """-> ([Entry], note). day: midnight of the first row's date, used where the rows have no date. machine: only the rows of this one.

    Each time without a date is the next one after the time before it, so a book that runs past midnight is right. Without am / pm and with no hour above 12, the same
    holds on a 12 hour clock; the first time is then taken as morning unless it is written as pm."""
    at, names = {}, []
    for n, row in enumerate(rows[:15]):
        low = _low(row)
        start = next((low.index(k) for k in START_NAMES if k in low), None)
        if start is not None:
            at = {"start": start, "end": next((low.index(k) for k in END_NAMES if k in low and low.index(k) != start), None), "day": next((low.index(k) for k in DAY_NAMES if k in low), None)}
            names, rows = [c.strip() for c in row], rows[n + 1:]
            break
    if not at:
        for row in rows:
            cells = [i for i, c in enumerate(row) if clock_of(c) or ld.moment(c) is not None and not re.fullmatch(r"\d+(\.\d+)?", c)]
            if cells:
                at = {"start": cells[0], "end": cells[1] if len(cells) > 1 else None, "day": next((i for i, c in enumerate(row) if day_of(c) is not None), None)}
                break
    if not at:
        return [], "No times found. Write one row per entry, for example:  9:45, 12:50, 14173"

    if machine:
        i = machines([names] + rows)[0]
        rows = [r for r in rows if i is not None and i < len(r) and r[i].strip() == machine]

    def cell(row, key):
        i = at[key]
        return row[i].strip() if i is not None and i < len(row) else ""
    clocks = [clock_of(c) for row in rows for c in (cell(row, "start"), cell(row, "end")) if c]
    clocks = [c for c in clocks if c]
    half_day = bool(clocks) and all(c[1] or c[0] < 13 * 3600 for c in clocks) and not any(c[0] < 3600 and not c[1] for c in clocks) and any(not c[1] for c in clocks)
    last, out, skipped, guessed, jumps = None, [], 0, False, 0

    def when(text, base):
        nonlocal last, guessed
        full = ld.moment(text)
        if full is not None and not re.fullmatch(r"\d+(\.\d+)?", text):
            last = full
            return full
        c = clock_of(text)
        if c is None:
            return None
        seconds, half = c
        roll = half_day and not half
        if roll:
            seconds %= 43200                                                          # 12:50 is just after noon or midnight
        if last is None or base is not None:
            t = (base if base is not None else day) + seconds
            guessed = guessed or roll
            if roll and last is not None and t < last - 3600:                          # a new date: some minutes of overlap are a rough note, not the afternoon
                t += 43200
        else:
            midnight = datetime.datetime.fromtimestamp(last).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            t = midnight + seconds
            while t < last:
                t += 43200 if roll else 86400
        last = t
        return t
    date = None
    for row in rows:
        new_day = day_of(cell(row, "day")) if at["day"] is not None else None
        if new_day == date:                                                            # the same date again: the book just goes on, also past midnight
            new_day = None
        else:
            date = new_day or date
        before = last
        a = when(cell(row, "start"), new_day)
        if a is None:
            skipped += any(c.strip() for c in row)
            continue
        b = when(cell(row, "end"), None) if cell(row, "end") else None
        numbers, words = {}, []
        for i, c in enumerate(row):
            if i in at.values() or not c:
                continue
            v = ld.number(c.replace(",", ""))
            if v is not None and clock_of(c) is None:
                numbers[names[i] if i < len(names) and names[i] else f"column {i + 1}"] = v
            elif v is None and clock_of(c) is None:
                words.append(c)
        if before is not None and half_day and a - before > 11 * 3600 and new_day is None:
            jumps += 1
        out.append(Entry(a, b, numbers, " ".join(words)))
    note = f"{len(out)} entries, {ld.clock(out[0].start)} to {ld.clock(out[-1].end or out[-1].start)}." if out else "No entry with a readable time."
    if skipped:
        note += f" {skipped} rows without a time are left out."
    if jumps:
        note += f" {jumps} rows start more than 11 hours after the row before: check those times."
    if guessed:
        note += " No am / pm: the first time (and the first after each new date) is taken as morning. If it was not, write pm after it."
    return out, note


# ---- what a signal says ----
def counter(s):
    """True when it mostly climbs (a count or an energy total, also one that starts again from zero)."""
    ups = sum(1 for a, b in zip(s.v, s.v[1:]) if b > a)
    downs = sum(1 for a, b in zip(s.v, s.v[1:]) if b < a)
    return ups >= 3 and downs * 20 <= ups and not s.two_state()


def _held(s, a, b):
    """[(from, to, index)]: each reading holds until the next one. A gap counts for nothing."""
    i, j = s.span(a, b)
    out = []
    for k in range(max(0, i - 1), min(j, len(s.t) - 1)):
        x, y = max(a, s.t[k]), min(b, s.t[k + 1])
        if y > x and k + 1 not in s.gaps:
            out.append((x, y, k))
    return out


def silences(entries):
    """[(from, to)] where the book says nothing for so long that pages are probably missing: over 8 hours and three times the usual step between entries. Nothing is compared there."""
    full = sorted((e.start, e.end or e.start) for e in entries)
    if len(full) < 3:
        return []
    usual, out, last = statistics.median(b[0] - a[0] for a, b in zip(full, full[1:])), [], full[0][1]
    for a, b in full[1:]:
        if a - last > max(8 * 3600, 3 * usual):
            out.append((last, a))
        last = max(last, b)
    return out


def book(entries):
    """(from, to, running) pieces of the time the logbook covers, or [] when no entry has an end."""
    silent = set(silences(entries))
    full = sorted((e.start, e.end) for e in entries if e.end and e.end > e.start)
    out = []
    for a, b in full:
        if out and a > out[-1][1] and (out[-1][1], a) not in silent:
            out.append((out[-1][1], a, False))
        if out and out[-1][2] and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]), True)
        else:
            out.append((a, b, True))
    return out


def true_parts(s, on):
    out = []
    for k in range(len(s.t) - 1):
        if on[k] and k + 1 not in s.gaps:
            if out and out[-1][1] == s.t[k]:
                out[-1][1] = s.t[k + 1]
            else:
                out.append([s.t[k], s.t[k + 1]])
    return [tuple(p) for p in out]


def compare_running(s, entries):
    """How well 'running' by the logbook is the same time as one simple rule on this signal, or None. The score is the middle of two shares: running time found, and stopped time found.
    0.5 is what a signal scores that says nothing."""
    pieces = book(entries)
    if not pieces:
        return None
    held = [(y - x, k, run) for a, b, run in pieces for x, y, k in _held(s, a, b)]
    yes, no = sum(w for w, _k, r in held if r), sum(w for w, _k, r in held if not r)
    if yes < 60 or no < 60 or no < 0.01 * (yes + no):
        return None                                                                    # no stop in the book, or none of it in the log: nothing to tell apart
    v = s.v
    if s.two_state():
        low, high = min(v), max(v)
        if low == high:
            return None
        rules = [(f"is {ld.show(high)}", [x == high for x in v]), (f"is {ld.show(low)}", [x == low for x in v])]
    elif counter(s):
        ups = [s.t[i] for i in range(1, len(v)) if v[i] > v[i - 1]]
        hold = 3 * max(s.step, statistics.median([b - a for a, b in zip(ups, ups[1:])]))
        on = []
        for t in s.t:                                                                  # it went up just before or goes up just after
            i = bisect.bisect_left(ups, t)
            on.append(i > 0 and i < len(ups) and ups[i] - ups[i - 1] <= hold or i < len(ups) and ups[i] == t)
        rules = [(f"goes up at least every {ld.length(hold)}", on)]
    else:
        weight = collections.defaultdict(lambda: [0.0, 0.0])
        for w, k, r in held:
            weight[v[k]][0 if r else 1] += w
        levels, above, below = sorted(weight), [yes, no], (0.0, None)
        best = (0.0, None, True)
        for a, b in zip(levels, levels[1:]):
            above[0] -= weight[a][0]
            above[1] -= weight[a][1]
            high = (above[0] / yes + 1 - above[1] / no) / 2
            for score, up in ((high, True), (1 - high, False)):
                if score > best[0]:
                    best = (score, (a + b) / 2, up)
        if best[1] is None:
            return None
        cut, up = float(f"{best[1]:.3g}"), best[2]
        rules = [(f"is {'above' if up else 'below'} {ld.show(cut)}", [x > cut if up else x < cut for x in v])]
    found = None
    for rule, on in rules:
        hit, quiet = sum(w for w, k, r in held if r and on[k]), sum(w for w, k, r in held if not r and not on[k])
        score = (hit / yes + quiet / no) / 2
        if found is None or score > found[0]:
            found = (score, rule, on, hit, quiet)
    score, rule, on, hit, quiet = found
    bad = []
    for a, b, run in pieces:
        for x, y, k in _held(s, a, b):
            if on[k] != run:
                what = "logbook: stopped, signal: running" if on[k] else "logbook: running, signal: stopped"
                if bad and bad[-1][1] == x and bad[-1][2] == what:
                    bad[-1][1] = y
                else:
                    bad.append([x, y, what])
    bad.sort(key=lambda p: p[0] - p[1])
    note = f"running time found {100 * hit / yes:.0f} %, stopped time found {100 * quiet / no:.0f} %"
    return Match("run", s.name, rule, score, note, true_parts(s, on), [tuple(p) for p in bad])


def pair(wanted, events, room):
    """Each wanted moment with the nearest event within `room` seconds, each event once. -> ({index of wanted: index of event}, {used event indexes})"""
    got, used = {}, set()
    for _d, i, k in sorted((abs(t - w), i, k) for i, w in enumerate(wanted) for k, t in enumerate(events) if abs(t - w) <= room):
        if i not in got and k not in used:
            got[i] = k
            used.add(k)
    return got, used


def compare_starts(s, entries):
    """How well the batch starts of a signal (log_data.starts) are the logbook's starts, or None. Score: share found, lowered by starts the book does not have."""
    events, rule = ld.starts(s)
    if not events:
        return None
    wanted = sorted(e.start for e in entries if s.t[0] <= e.start <= s.t[-1])
    if len(wanted) < 2:
        return None
    room = min(1800.0, statistics.median(b - a for a, b in zip(wanted, wanted[1:])) / 3)
    inside = [t for t in events if wanted[0] - room <= t <= max(wanted[-1], max((e.end or e.start) for e in entries)) + room]
    silent = silences(entries)
    inside = [t for t in inside if not any(a + room < t < b - room for a, b in silent)]
    close = sorted((abs(t - w), i, t) for i, w in enumerate(wanted) for t in inside if abs(t - w) <= room)
    got, used = {}, set()
    for _d, i, t in close:
        if i not in got and t not in used:
            got[i] = t
            used.add(t)
    if not got:
        return None
    late = statistics.median(got[i] - wanted[i] for i in got)
    extra = [t for t in inside if t not in used]
    note = f"{len(got)} of {len(wanted)} starts found, {len(extra)} extra; logbook is {ld.length(abs(late))} {'early' if late > 0 else 'late'}" if abs(late) >= 1 else f"{len(got)} of {len(wanted)} starts found, {len(extra)} extra"
    bad = [(w, w, "logbook start, no signal") for i, w in enumerate(wanted) if i not in got] + [(t, t, "signal start, not in the logbook") for t in extra]
    return Match("start", s.name, rule, 2 * len(got) / (len(wanted) + len(inside)), note, [(t, t) for t in events], bad)


def rise(s, a, b):
    """How much a counter climbed between two moments (a fall back to zero starts it again), or None when the log does not cover both ends."""
    i, j = s.nearest(a), s.nearest(b)
    if i is None or j is None or abs(s.t[i] - a) > 5 * s.step or abs(s.t[j] - b) > 5 * s.step or j <= i:
        return None
    return sum(max(0.0, y - x) if y >= x else max(0.0, y) for x, y in zip(s.v[i:j], s.v[i + 1:j + 1]))


def compare_amounts(s, entries):
    """[Match]: a column of the logbook against how much a counter climbed in the same entry. At least three entries; the factor between the two must stay the same."""
    if not counter(s):
        return []
    rows = [(e, rise(s, e.start, e.end)) for e in entries if e.end and e.end > e.start]
    rows = [(e, r) for e, r in rows if r]
    out = []
    for name in sorted({n for e, _r in rows for n in e.numbers}):
        have = [(e, r, e.numbers[name]) for e, r in rows if e.numbers.get(name)]
        if len(have) < 3 or len({x for _e, _r, x in have}) == 1:                       # the same number in every row fits anything
            continue
        k = statistics.median(x / r for _e, r, x in have)
        if k <= 0:
            continue
        off = [abs(r * k - x) / abs(x) for _e, r, x in have]
        usual = statistics.median(x for _e, _r, x in have)
        if statistics.fmean(off) >= 0.8 * statistics.fmean(abs(usual - x) / abs(x) for _e, _r, x in have):
            continue                                                                   # no better than writing the usual number in every row
        near = next((p for p in (1, 10, 100, 1000, 0.1, 0.01, 0.001) if abs(k / p - 1) < 0.05), None)
        note = f"'{name}' = rise x {near if near else f'{k:.4g}'}, off by {100 * statistics.median(off):.1f} % (worst {100 * max(off):.0f} %), {len(have)} entries"
        bad = [(e.start, e.end, f"logbook {ld.show(x)}, signal {ld.show(r * k)}") for (e, r, x), o in sorted(zip(have, off), key=lambda p: -p[1]) if o > 0.1]
        out.append(Match("amount", s.name, f"rise = {name}", max(0.0, 1 - 2 * statistics.fmean(off)) * (1 if near else 0.9), note, [], bad))
    return out


def compare(signals, entries, cancelled=lambda: False):
    """Every signal against the logbook -> [Match], the best first."""
    out = []
    for s in signals:
        if cancelled():
            return []
        if len(s.t) < 3 or min(s.v) == max(s.v):
            continue
        out += [m for m in (compare_running(s, entries), compare_starts(s, entries)) if m] + compare_amounts(s, entries)
    return sorted((m for m in out if m.score > (0.6 if m.kind == "run" else 0.3)), key=lambda m: (-round(m.score, 3), m.signal))


def why_nothing(signals, entries):
    """One plain line when a comparison could not be made."""
    if not entries:
        return "Write or open a logbook first."
    seen = [s for s in signals if s.t]
    if not seen:
        return "Open a log, or press Live chart."
    a, b = min(s.t[0] for s in seen), max(s.t[-1] for s in seen)
    last = max(e.end or e.start for e in entries)
    if last < a or entries[0].start > b:
        return f"The logbook ({ld.clock(entries[0].start)}) and the log ({ld.clock(a)} to {ld.clock(b)}) are of different times. Check the date."
    return ""


def limits_of(entries, signals):
    """What the comparison cannot tell, in plain words."""
    out, pieces = [], book(entries)
    silent = silences(entries)
    if silent:
        out.append(f"The logbook is silent from {ld.clock(silent[0][0])} to {ld.clock(silent[0][1])}" + (f" and {len(silent) - 1} more times" if len(silent) > 1 else "") + ": left out.")
    if len(entries) < FEW:
        out.append(f"Only {len(entries)} entries: a match can be chance.")
    if pieces and all(p[2] for p in pieces):
        out.append("The logbook has no stop, so running / stopped cannot be compared.")
    return " ".join(out)


def blind(s, a, b):
    """Seconds between two moments without readings."""
    return max(0.0, (b - a) - sum(y - x for x, y, _k in _held(s, a, b)))


# ---- OEE figures from what the engineer chose ----
def oee(a, b, run=None, count=None, reject=None, cycle=None):
    """{name: (value or None, how it was made)} between two moments. run: the parts from a Match; count, reject: counters; cycle: ideal seconds per part. What is not given is not known."""
    planned = b - a
    out = {}
    ran = sum(max(0.0, min(b, y) - max(a, x)) for x, y in run) if run is not None else None
    out["Availability"] = (ran / planned, f"{ld.length(ran)} running of {ld.length(planned)}") if ran is not None and planned > 0 else (None, "choose a Running signal")
    made = rise(count, max(a, count.t[0]), min(b, count.t[-1])) if count is not None else None
    if made is None:
        out["Performance"] = (None, "choose a Count signal")
    elif not cycle:
        out["Performance"] = (None, f"{ld.show(made)} made; type the ideal seconds per part")
    elif not ran:
        out["Performance"] = (None, "choose a Running signal")
    else:
        out["Performance"] = (made * cycle / ran, f"{ld.show(made)} x {cycle:g} s in {ld.length(ran)}")
    lost = rise(reject, max(a, reject.t[0]), min(b, reject.t[-1])) if reject is not None else None
    out["Quality"] = ((made - lost) / made, f"{ld.show(lost)} rejected of {ld.show(made)}") if made and lost is not None else (None, "choose a Reject signal")
    have = [out[k][0] for k in ("Availability", "Performance", "Quality")]
    out["OEE"] = (have[0] * have[1] * have[2], "all three multiplied") if None not in have else (None, "needs all three")
    return out
