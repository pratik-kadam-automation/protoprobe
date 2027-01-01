"""sample_record.py -- records the values of some tags into a CSV file for a few minutes, and says what each tag did. Reads only. No tkinter."""
import csv
import os
import re
import threading
import time
import types

import console

MINUTES, EVERY = 10, 5


class Sample:
    """One recording on its own thread. busy: a lock shared with the other reads, so that two questions never meet on one COM port."""

    def __init__(self, host, conn, tags, minutes, busy, every=EVERY, clock=time.time, sleep=time.sleep):
        self.name, self.tags, self.seconds, self.every = conn.name, list(tags), minutes * 60, every
        folder = host.folder()
        os.makedirs(folder, exist_ok=True)
        base = os.path.join(folder, time.strftime(f"sample {re.sub(r'[^A-Za-z0-9_-]', '_', conn.name)} %Y-%m-%d %H%M%S"))
        self.path = base + ".csv"
        n = 2
        while os.path.exists(self.path):
            self.path, n = f"{base} {n}.csv", n + 1
        self.end, self.rows, self.failed, self.error, self._clock = clock() + self.seconds, 0, 0, "", clock
        self._stop = threading.Event()

        def read(_conn, wanted):
            with busy:
                return host.read(conn, wanted)

        def work():
            try:
                self.rows, self.failed = console.log_to_file(types.SimpleNamespace(read=read), types.SimpleNamespace(tags=self.tags), self.seconds, every, self.path, self._said, self._stop.is_set, clock, sleep)
            except Exception as exc:                                     # the file or the driver; the window shows it
                self.error = f"{type(exc).__name__}: {exc}"
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def _said(self, text):
        self.error = self.error or text

    @property
    def running(self):
        return self.thread.is_alive()

    def left(self):
        return max(0, round(self.end - self._clock()))

    def stop(self):
        self._stop.set()


def _number(text):
    if text in ("True", "False"):
        return int(text == "True")
    try:
        return float(text)
    except ValueError:
        return None


def behaviour(values):
    """What a tag did, from its numbers in the order of reading."""
    if not values:
        return "no value"
    if len(set(values)) == 1:
        return "did not change"
    if set(values) <= {0, 1}:
        return f"on / off, changed {sum(a != b for a, b in zip(values, values[1:]))} times"
    down = sum(b < a for a, b in zip(values, values[1:]))
    if not down:
        return "only went up (as a running counter does)"
    return "went up and down"


def summary(path):
    """(readings, seconds from first to last, [(tag, good, missing, lowest, highest, last, behaviour)])"""
    with open(path, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.reader(f)]
    head, rows = rows[0][1:], [r for r in rows[1:] if len(r) == len(rows[0])]
    out = []
    for i, name in enumerate(head, 1):
        texts = [r[i] for r in rows if r[i] != ""]
        values = [v for v in map(_number, texts) if v is not None]
        show = lambda v: f"{v:g}" if abs(v) < 1e6 else f"{v:.0f}"
        out.append((name, len(texts), len(rows) - len(texts), show(min(values)) if values else "", show(max(values)) if values else "", texts[-1][:30] if texts else "", behaviour(values) if values or not texts else "text"))
    stamp = lambda r: time.mktime(time.strptime(r[0], "%Y-%m-%d %H:%M:%S"))
    return len(rows), round(stamp(rows[-1]) - stamp(rows[0])) if rows else 0, out
