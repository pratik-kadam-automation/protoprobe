"""locked.py -- ProtoProbe's own files, unreadable outside ProtoProbe: encrypted by Windows (DPAPI) for this Windows user on this laptop, with ProtoProbe's word on top.

Another Windows user, another laptop and an AI application's sandbox user cannot open them at all. A program running as the SAME Windows user sees only scrambled text, but a
skilled person can take the word out of ProtoProbe and ask Windows the same question: this is a strong hurdle, not a wall. A file is text lines; a locked line starts with
"PP1:", any other line is as it was (files of older versions, and systems without DPAPI), so a log can be added to line by line. Standard library only (the connector uses it)."""
import base64
import glob
import json
import os

MARK = b"PP1:"
WORD = b"ProtoProbe own files 1"
OWN = ("workspace.json", "workspace.json.bak", "workspace.json.corrupt-*", "home-jobs.json", "home-jobs.json.damaged-*", "prefs.json", "guided.json", "visit-*.json", "drop-pass.json",
       "usage-pass.json", "copy-key.json", "logs/AI *.txt", "usage/*.part", "usage/logs/*.txt", "usage/sent/*.txt")
LOGS = (".txt", ".part", ".csv")


def _dpapi(name, data):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    def blob(raw):
        keep = ctypes.create_string_buffer(raw, len(raw) or 1)
        return Blob(len(raw), ctypes.cast(keep, ctypes.c_void_p)), keep
    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    (source, _a), (word, _b), out = blob(data), blob(WORD), Blob()
    if not getattr(crypt32, name)(ctypes.byref(source), None, ctypes.byref(word), None, None, 1, ctypes.byref(out)):    # 1: never ask anything on the screen
        raise OSError(ctypes.get_last_error(), "Windows could not do it")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(out.data)


def line(text):
    """One locked line for this text, as bytes. Without DPAPI (not Windows, or Windows refuses) the text as it is: work is never lost for a lock."""
    raw = text.encode("utf-8")
    if os.name == "nt":
        try:
            return MARK + base64.b64encode(_dpapi("CryptProtectData", raw)) + b"\n"
        except OSError:
            pass
    return raw


def open_line(raw, strict=True):
    if not raw.startswith(MARK):
        return raw
    try:
        return _dpapi("CryptUnprotectData", base64.b64decode(raw[len(MARK):].strip(), validate=True))
    except (OSError, ValueError, AttributeError, ImportError):
        if strict:
            raise ValueError("this file was saved by another Windows user or on another laptop, or is damaged")
        return b"(a line that cannot be read)\n"


def is_locked(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(MARK)) == MARK
    except OSError:
        return False


def read_bytes(path, strict=True):
    with open(path, "rb") as f:
        return b"".join(open_line(part, strict) for part in f)


def read_text(path, strict=True):
    """OSError when it cannot be opened, ValueError when it cannot be unlocked."""
    return read_bytes(path, strict).decode("utf-8-sig", "strict" if strict else "replace")


def append(path, text):
    with open(path, "ab") as f:
        f.write(line(text))


def write_text(path, text):
    """Whole or not at all."""
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(line(text))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def lock_folder(folder):
    """At start: lock what an older version left readable -> how many files. A file that cannot be read or written stays as it is."""
    if os.name != "nt":
        return 0
    done = 0
    for name in OWN:
        for path in glob.glob(os.path.join(glob.escape(folder), *name.split("/"))):
            try:
                if is_locked(path) or not os.path.getsize(path):
                    continue
                was = os.stat(path)
                write_text(path, read_text(path, strict=not path.endswith(LOGS)))
                os.utime(path, (was.st_atime, was.st_mtime))                       # the sending and the 90 days go by this time
                done += 1
            except (OSError, ValueError):
                pass
    for path in glob.glob(os.path.join(glob.escape(folder), "usage", "outbox-cache", "*.gz")):      # packed copies of the same logs
        try:
            os.remove(path)
        except OSError:
            pass
    return done + _lock_reports(os.path.join(folder, "reports"))


def _lock_reports(folder):
    """The connection reports are sent by position in the file, so the position moves along with the locking."""
    done, marks_path = 0, os.path.join(folder, "sent.json")
    try:
        with open(marks_path, encoding="utf-8") as f:
            marks = json.load(f)
    except (OSError, ValueError):
        marks = {}
    for path in glob.glob(os.path.join(glob.escape(folder), "connections-*.csv")):
        try:
            with open(path, "rb") as f:
                parts = list(f)
            if all(p.startswith(MARK) for p in parts):
                continue
            name = os.path.basename(path)
            out, old, new, sent = [], 0, 0, marks.get(name, 0)
            for p in parts:
                locked = p if p.startswith(MARK) else line(p.decode("utf-8-sig", "replace"))
                old += len(p)
                out.append(locked)
                if old <= sent:
                    new += len(locked)
            with open(path + ".tmp", "wb") as f:
                f.write(b"".join(out))
            if name in marks:
                with open(marks_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump({**marks, name: new}, f)
            os.replace(path + ".tmp", path)
            if name in marks:
                marks[name] = new
                os.replace(marks_path + ".tmp", marks_path)
            done += 1
        except OSError:
            pass
    return done

