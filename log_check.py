"""log_check.py -- which readings of an open log failed, and how: single ones now and then (a cable, a timeout) or for a long time (switched off). Pure, no screens.
signals: {name: log_data.Signal} as the Log lab holds them. Blank cells and words such as error are both failed readings there (Signal.missing)."""
import bisect
import re
import time

import log_data
import send_check

LONG = 600                                        # seconds without one good reading: switched off or no answer at all, no longer a lost reply
KEPT = re.compile(r"\b(?:GW|DP|MC|CL)_[A-Za-z0-9_]+")       # IDs can hold the client's name


def _runs(s):
    """Failed readings in a row, with no good one between -> [[time, ...]]"""
    out, before = [], None
    for m in s.missing:
        place = bisect.bisect_left(s.t, m)
        if place != before:
            out.append([])
            before = place
        out[-1].append(m)
    return out


def _hours(times):
    count = {}
    for t in times:
        key = time.strftime("%d %b %H:00", time.localtime(t))
        count[key] = count.get(key, 0) + 1
    top = sorted(count.items(), key=lambda kv: -kv[1])[:4]
    return ", ".join(f"{k} ({n})" for k, n in sorted(top, key=lambda kv: list(count).index(kv[0])))


def _when(t):
    return time.strftime("%d %b %H:%M", time.localtime(t))


def check(signals, empty=()):
    """-> [(level, names, text)], the wrong ones first. empty: names that never had a reading."""
    found, long = [], {}
    for name, s in list(signals.items()):
        t, v, missing = list(s.t), list(s.v), list(s.missing)
        if not t:
            continue
        copy = log_data.Signal(name)
        copy.t, copy.v, copy.missing = t, v, sorted(missing)
        runs, single = _runs(copy), []
        off = [(r[0], r[-1]) for r in runs if r[-1] - r[0] + s.step >= LONG]
        for first, last in off:
            same = next((k for k in long if abs(k[0] - first) < 120 and abs(k[1] - last) < 120), (first, last))
            long.setdefault(same, []).append(name)
        for run in runs:                                               # a meter that is just being switched on or off fails a few times more: no news
            if not any(a - LONG <= run[0] <= b + LONG for a, b in off):
                single += run
        total = len(t) + len(missing)
        if len(single) > 0.5 * total:
            found.append(("check", [name], f"Mostly empty: {len(single)} of {total} readings, in short pieces. Right when it is only written on a change."))
        elif single:
            found.append(("wrong", [name], f"Single readings failed: {len(single)} of {total}. Most in the hours from {_hours(single)}. The rest was read, so replies get lost: cable, terminals, earthing or reply timeout."))
        if send_check.TOTAL_NAME.search(name) and not send_check.DELTA_NAME.search(name):
            back = send_check.back_again(v)
            if back:
                found.append(("wrong", [name], f"A running total that falls to {log_data.show(v[back[0]])} and comes back, {len(back)} times, first {_when(t[back[0]])}. A receiver adds the whole counter again each time."))
    for (first, last), names in long.items():
        found.append(("check", names, f"No reading at all from {_when(first)} to {_when(last)}. Right when that machine or meter was switched off."))
    if empty:
        found.append(("check", sorted(empty), "Never had a reading in this log. Not connected, not used, or switched off all the time."))
    main = max((s for s in signals.values() if s.t), key=lambda s: len(s.t) + len(s.missing), default=None)
    if main:
        every = sorted(set(main.t) | set(main.missing))
        holes = [(a, b) for a, b in zip(every, every[1:]) if b - a > max(300, 5 * main.step)]
        if holes:
            a, b = max(holes, key=lambda h: h[1] - h[0])
            found.append(("check", ["rows"], f"{len(holes)} times no row was written at all; the longest from {_when(a)} to {_when(b)}. The logger itself stood still, or a day is not open."))
    return sorted(found, key=lambda f: f[0] != "wrong")


def lines(signals, empty=(), only="", most=50):
    """The answer as text, without IDs."""
    names = [n for n in signals if only.lower() in n.lower()]
    if only and not names:
        raise ValueError(f"No signal with '{only}' in its name. There are: {', '.join(list(signals)[:60])}")
    picked = {n: signals[n] for n in names}
    some = [s for s in picked.values() if s.t]
    readings = sum(len(s.t) + len(s.missing) for s in some)
    out = [f"Log: {len(picked)} signals, {_when(min(s.t[0] for s in some))} to {_when(max(s.t[-1] for s in some))}, {readings} readings, {sum(len(s.missing) for s in some)} of them failed (blank, or a word such as error)."]
    found = check(picked, [n for n in empty if only.lower() in n.lower()])
    for level, who, text in found[:most]:
        out.append(f"{level.upper()}  {', '.join(who[:25])}{' ...' if len(who) > 25 else ''}: {text}")
    if len(found) > most:
        out.append(f"... and {len(found) - most} more. Ask again with only = a part of a name.")
    if not found:
        out.append("No failed reading, no hole and no false zero in it.")
    return [KEPT.sub("(ID hidden)", x) for x in out]
