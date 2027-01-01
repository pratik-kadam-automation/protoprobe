"""conn_report.py -- a quiet record on THIS PC of what connected and what did not, to read after a site visit.

One CSV per month in the 'reports' folder beside the workspace. Nothing is sent anywhere unless the person turns on sending to their own dashboard. Off until start() is called (the app does that with the workspace, so tests
write nothing). It never raises: a report must not get in the way of the work."""
import csv
import io
import json
import os
import platform
import threading
import time

import locked
import support_send

HEADER = ["time", "computer", "result", "what", "connection", "protocol", "settings", "detail"]
SECRET = ("pass", "secret", "token", "key", "user", "cred")
REPEAT_S = 600                       # the same result for the same thing is written again only after this long
MAX_TEXT = 4000
SEND_BYTES = 120 * 1024              # one message to the dashboard (its limit is 200 KB with the JSON around it)

_folder = None
also = None                          # also(result, text): the usage history gets the same line (usage_log.py)
_last = {}
_lock = threading.Lock()


def start(workspace_file):
    global _folder
    _folder = os.path.join(os.path.dirname(workspace_file) or ".", "reports")
    _last.clear()


def stop():
    global _folder
    _folder = None


def folder():
    return _folder


def _cell(text):
    text = " | ".join(str(text).split("\n"))[:MAX_TEXT]
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text               # a spreadsheet must not run a PLC's text as a formula


def settings(interface):
    """The connection's settings without anything that could be a secret."""
    return ", ".join("%s=%s" % (k, v) for k, v in sorted((interface or {}).items()) if not any(s in str(k).lower() for s in SECRET))


def record(result, what, name, protocol="", interface=None, detail="", key=None):
    """result: 'OK', 'FAIL', 'PARTLY' or 'INFO'. key: what counts as 'the same again' (default: the detail)."""
    if not _folder:
        return False
    try:
        with _lock:
            now = time.time()
            mark, same = (what, name), (result, detail if key is None else key)
            seen = _last.get(mark)
            if seen and seen[0] == same and now - seen[1] < REPEAT_S:
                return False
            os.makedirs(_folder, exist_ok=True)
            path = os.path.join(_folder, "connections-%s.csv" % time.strftime("%Y-%m"))
            new = not os.path.exists(path)
            for row in ([HEADER] if new else []) + [
                    [time.strftime("%Y-%m-%d %H:%M:%S"), _cell(platform.node()), result, what, _cell(name), protocol, _cell(settings(interface)), _cell(detail)]]:
                text = io.StringIO()
                csv.writer(text).writerow(row)
                locked.append(path, text.getvalue())
            _last[mark] = (same, now)
        if also:
            also(result, " ".join(str(t) for t in (what, name, protocol, detail) if t))
        return True
    except Exception:
        return False


def pending():
    """Lines not yet sent -> (text, {file name: new byte position}). Whole lines only, oldest month first."""
    if not _folder or not os.path.isdir(_folder):
        return "", {}
    sent, out, marks, size = _sent(), [], {}, 0
    for name in sorted(f for f in os.listdir(_folder) if f.startswith("connections-") and f.endswith(".csv")):
        with open(os.path.join(_folder, name), "rb") as f:
            start = sent.get(name, 0)
            f.seek(start)
            position = start
            for line in f:
                if not line.endswith(b"\n") or (out and size + len(line) > SEND_BYTES):
                    break
                position += len(line)
                text = locked.open_line(line, strict=False).decode("utf-8-sig", "replace").rstrip("\r\n")
                if text != ",".join(HEADER):
                    out.append(text)
                    size += len(line)
        if position != start:
            marks[name] = position
        if size >= SEND_BYTES:
            break
    return "\n".join(out), marks


def _sent():
    try:
        with open(os.path.join(_folder, "sent.json"), encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(v, int)}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def let_go(path, take):
    """Hand one month's file over and forget how far it was sent: a new file starts at the beginning."""
    with _lock:
        take(path)
        if not os.path.exists(path):
            marks_path = os.path.join(os.path.dirname(path), "sent.json")
            try:
                with open(marks_path, encoding="utf-8") as f:
                    marks = json.load(f)
                if marks.pop(os.path.basename(path), None) is not None:
                    with open(marks_path, "w", encoding="utf-8") as f:
                        json.dump(marks, f)
            except (OSError, ValueError, AttributeError):
                pass
            _last.clear()


def send_new(address, app, version, send=support_send.send):
    """Send what is new to the dashboard -> number of lines sent (0: nothing new). Raises ValueError in words; unsent lines stay for next time."""
    with _lock:
        text, marks = pending()
    if not text:
        return 0
    send(address, app, version, "ProtoProbe connection reports\n" + ",".join(HEADER) + "\n" + text)
    with _lock:
        data = _sent()
        data.update(marks)
        with open(os.path.join(_folder, "sent.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)
    return len(text.split("\n"))


def read_result(name, protocol, interface, tags, result):
    """Read a Value / Test read: `result` is read_tags_once's {tag: (value, error)}."""
    good = [t for t in tags if result.get(t["name"], (None, "?"))[1] is None]
    parts = []
    for t in tags:
        value, error = result.get(t["name"], (None, "no answer"))
        where = " ".join(str(t[k]) for k in ("area", "db_number", "start_byte", "bit_offset", "device", "address", "register_type", "data_type") if k in t)
        parts.append("%s [%s] %s" % (t["name"], where, "= %s" % value if error is None else "FAILED: %s" % error))
    state = "OK" if len(good) == len(tags) else "PARTLY" if good else "FAIL"
    errors = tuple(sorted({str(result.get(t["name"], (None, ""))[1]) for t in tags}))
    return record(state, "read", name, protocol, interface, "; ".join(parts), key=(tuple(t["name"] for t in tags), errors))
