"""drop_client.py -- the laptop side of the visit drop box (docs/DROP-API.md of the private dashboard repo, contract `drop-api/0`): a small SQLite outbox of what was collected on a visit
(photos, clips, audio, logs, notes, machine events), and a sender that works through it in small steps (one chunk or one call at a time), resumes where a dropped link stopped, and never
sends anything twice (every item has a client id; the server keeps an item once).

Nothing here is secret: the visit pass (a token) and the server address are typed by the person, kept in the person's profile (drop-pass.json, owner-only where the system allows) and never written
in this public repository, a log, a crash file or the diagnostics report. Only files in the visit folder's photos / clips / audio / logs folders are queued; nothing is sent until the person presses
Start sending. Standard library only (urllib, sqlite3); the network is a parameter so tests never touch a real one. NOT tried against the real server, a real phone or Windows."""
import base64
import gzip
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import locked

CHUNK = 1024 * 1024
FOLDERS = ("photos", "clips", "audio", "logs")
SKIP_NAMES = {"drop-outbox.sqlite", "guided.json", "desktop.ini", "thumbs.db"}
SKIP_SUFFIX = (".part", ".tmp", ".partial", ".crdownload")
SETTLE_SECONDS = 3                                   # a file changed in the last seconds may still be written
MAX_TRIES_FAILED = 4
GZIP_MIN = 4096                                      # a text log at least this big is sent gzipped (the server unzips it for the review, backend ADR-037)
GZIP_EXT = (".csv", ".txt", ".json")
CACHE_DIR = "outbox-cache"                           # the gzipped copies live here, next to (not inside) the folders that are scanned
BACKOFF_MAX = 300
PASS_FILE = "drop-pass.json"
OUTBOX_FILE = "drop-outbox.sqlite"


class DropError(Exception):
    """A failed call: status 0 = no network / no answer; otherwise the server's HTTP status and its one-sentence reason."""
    def __init__(self, status, message, body=None, retry_after=None):
        super().__init__(message)
        self.status, self.message, self.body, self.retry_after = status, message, body or {}, retry_after


# ------------------------------------------------------------------------------------------------------------------ the pass and the address

def parse_visit_key(text):
    """(address, pass) from a one-piece visit key 'PPV1.<base64url of {"u":address,"t":pass}>' made by the dashboard, else None. The address still goes through normalise_url."""
    t = (text or "").strip()
    if not t.startswith("PPV1."):
        return None
    try:
        part = t[5:]
        d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        return (str(d["u"]), str(d["t"])) if isinstance(d, dict) and d.get("u") and d.get("t") else None
    except (ValueError, KeyError, UnicodeDecodeError):
        return None


def parse_enrol_key(text):
    """(address, secret) from an enrolment key 'PPE1.<base64url of {"u":address,"s":secret}>' made by the dashboard (Visits > Laptops), else None."""
    t = (text or "").strip()
    if not t.startswith("PPE1."):
        return None
    try:
        part = t[5:]
        d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        return (str(d["u"]), str(d["s"])) if isinstance(d, dict) and d.get("u") and str(d.get("s", "")).startswith("lk_") else None
    except (ValueError, KeyError, UnicodeDecodeError):
        return None


def normalise_url(address):
    """'https://host:8443' -> the base address without a trailing slash. Plain http is accepted only for this PC (tests); anything else must be https. Raises ValueError in words."""
    a = (address or "").strip().rstrip("/")
    if not a:
        raise ValueError("Type the drop box address first (https://host:port, given by the person who runs the dashboard).")
    if not re.match(r"^[a-z]+://", a, re.I):
        a = "https://" + a
    m = re.fullmatch(r"(https?)://([A-Za-z0-9.-]+)(:\d{1,5})?", a, re.I)
    if not m:
        raise ValueError("That does not look like an address (https://host or https://host:port, nothing after it).")
    scheme, host = m.group(1).lower(), m.group(2).lower()
    if scheme == "http" and host not in ("127.0.0.1", "localhost"):
        raise ValueError("The drop box address must start with https:// (plain http is only allowed for this PC).")
    return f"{scheme}://{host}{m.group(3) or ''}"


def decode_pass(token):
    """The claims of a pass WITHOUT checking the signature (the server does that): only to show the person when it ends. {} when it is not a pass."""
    try:
        part = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        return claims if isinstance(claims, dict) and claims.get("iss") == "drop" else {}
    except (IndexError, ValueError):
        return {}


def pass_text(token, now=None):
    c = decode_pass(token)
    if not c:
        return "not a visit pass"
    now = time.time() if now is None else now
    left = int(c.get("exp", 0)) - now
    if left <= 0:
        return f"{c.get('vis', '?')}: this pass has ended"
    days = left / 86400
    return f"{c.get('vis', '?')} ({c.get('dev', '?')}): ends in " + (f"{days:.1f} days" if days >= 1 else f"{max(1, int(left // 3600))} hours")


class PassStore:
    """drop-pass.json in the person's own profile: {url, token, enabled}. Never raises; a damaged file reads as 'no pass'."""
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def load(self):
        with self.lock:
            try:
                d = json.loads(locked.read_text(self.path))
                return {"url": str(d.get("url") or ""), "token": str(d.get("token") or ""), "enabled": bool(d.get("enabled")),
                        "phone_url": str(d.get("phone_url") or ""), "phone_dev": str(d.get("phone_dev") or ""),
                        "laptop_url": str(d.get("laptop_url") or ""), "laptop_secret": str(d.get("laptop_secret") or ""), "pass_root": str(d.get("pass_root") or "")}
            except (OSError, ValueError, AttributeError):
                return {"url": "", "token": "", "enabled": False, "phone_url": "", "phone_dev": "", "laptop_url": "", "laptop_secret": "", "pass_root": ""}

    def save(self, url=None, token=None, enabled=None, phone_url=None, phone_dev=None, laptop_url=None, laptop_secret=None, pass_root=None):
        cur = self.load()
        for k, v in (("url", url), ("token", token), ("enabled", enabled), ("phone_url", phone_url), ("phone_dev", phone_dev),
                     ("laptop_url", laptop_url), ("laptop_secret", laptop_secret), ("pass_root", pass_root)):
            if v is not None:
                cur[k] = v
        with self.lock:
            try:
                os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
                locked.write_text(self.path, json.dumps(cur))
                return True
            except OSError:
                return False

    def forget(self):
        with self.lock:
            try:
                os.remove(self.path)
            except OSError:
                pass


def phone_link(api, store, now=None):
    """(page_url, error). The link that opens the server's phone page with a phone token inside (the token is in the part after #, which a browser never sends). The one made
    before is reused while it has more than a day left; else a new token is asked for (the same phone number is kept), so scanning twice does not use up the three phones."""
    now = now if now is not None else time.time()
    cfg = store.load()
    old = cfg.get("phone_url") or ""
    m = re.search(r"#t=([A-Za-z0-9_.\-]+)", old)
    if m and decode_pass(m.group(1)).get("exp", 0) - now > 86400:
        return old, ""
    try:
        r = api.phones(dev=cfg.get("phone_dev") or None, label="ProtoProbe")
    except DropError as exc:
        return "", str(exc)
    url = str(r.get("page_url") or "")
    if not url.startswith("https://") or "#t=" not in url:
        return "", "The server did not give a phone link (its address for phones may not be set yet: ask the person who runs the dashboard)."
    store.save(phone_url=url, phone_dev=str(r.get("dev") or ""))
    return url, ""


def visit_review(api):
    """(review text lines, error). Only the questions and the list of what is missing come from the server; an empty answer means nobody has shared a review yet."""
    try:
        r = api.review()
    except DropError as exc:
        return None, str(exc)
    return visit_review_from(r)


REVIEW_STATES = {"none": "", "asked": "You asked for a review; nobody has answered yet.", "reviewed": "A review was made but not shared with this laptop yet.",
                 "shared": "A review was shared with this laptop."}


def visit_review_state(api):
    """(review, state, error): like visit_review, plus where a review the laptop asked for stands ('none', 'asked', 'reviewed', 'shared')."""
    try:
        r, req = api.review_answer()
    except DropError as exc:
        return None, "none", str(exc)
    state = req.get("state") if isinstance(req, dict) else "none"
    state = state if state in REVIEW_STATES else "none"
    review, _ = visit_review_from(r)
    return review, state, ""


def visit_review_from(r):
    if not r:
        return None, ""
    clean = lambda v: str(v or "")[:300]
    return {"id": r.get("id"), "generated_at": clean(r.get("generated_at")),
            "missing": [clean(m) for m in (r.get("missing") or [])[:20]],
            "questions": [{"text": clean(q.get("text")), "why": clean(q.get("why"))} for q in (r.get("questions") or [])[:12] if isinstance(q, dict)]}, ""


def ask_review(api, note=""):
    """(sentence, error). Leaves a request for the people who run the dashboard; nothing is read or sent to an AI by this call (a person there still looks first)."""
    try:
        r = api.request_review(str(note or "").strip()[:200])
    except DropError as exc:
        return "", ("Wait a minute and try again." if exc.status == 429 else str(exc))
    return ("A review was already asked for: it is waiting for the dashboard." if r.get("already") else
            "Review asked for. The person who runs the dashboard will see it; press What is still missing? later."), ""


# ------------------------------------------------------------------------------------------------------------------ the calls

class Api:
    """One method per call of the contract. `token_fn()` is asked each time (a renewed pass is picked up at once)."""
    def __init__(self, base, token_fn, timeout=30, opener=None):
        self.base, self.token_fn, self.timeout = base, token_fn, timeout
        self.open = opener or urllib.request.urlopen

    def _call(self, method, path, body=None, raw=None, auth=True, authorization=None):
        data, headers = None, {"User-Agent": "ProtoProbe-drop"}
        if raw is not None:
            data, headers["Content-Type"] = raw, "application/octet-stream"
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
        if authorization:
            headers["Authorization"] = authorization
        elif auth:
            headers["Authorization"] = "Bearer " + self.token_fn()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.open(req, timeout=self.timeout) as r:
                return r.status, self._json(r.read())
        except urllib.error.HTTPError as e:
            body = self._json(e.read())
            ra = e.headers.get("Retry-After") if e.headers else None
            raise DropError(e.code, str(body.get("error") or f"The server answered {e.code}."), body, int(ra) if ra and ra.isdigit() else None)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise DropError(0, "No answer from the drop box (" + str(getattr(e, "reason", e))[:80] + ").")

    @staticmethod
    def _json(raw):
        try:
            v = json.loads(raw.decode("utf-8")) if raw else {}
            return v if isinstance(v, dict) else {}
        except ValueError:
            return {}

    def laptop_visit(self, secret, label=""):
        """An enrolled laptop opens a new visit: {visit:{code, ends_at}, token}. The secret is sent only in this header."""
        return self._call("POST", "/drop/v1/laptop/visit", {"label": label} if label else {}, authorization="Laptop " + secret)[1]

    def send_tag_check(self, body):
        """The redacted tag table, held until a person on the dashboard approves it (404 on an older dashboard)."""
        return self._call("POST", "/drop/v1/review/tags", body)[1]

    def tag_check_notes(self, ref):
        return self._call("GET", "/drop/v1/review/tags?ref=" + urllib.parse.quote(str(ref)))[1]

    def ping(self):
        return self._call("GET", "/drop/v1/ping", auth=False)[1]

    def me(self):
        return self._call("GET", "/drop/v1/me")[1]

    def renew(self):
        return self._call("POST", "/drop/v1/renew", {})[1]

    def phones(self, dev=None, label=None):
        body = {k: v for k, v in (("dev", dev), ("label", label)) if v}
        return self._call("POST", "/drop/v1/phones", body)[1]

    def review(self):
        """The review an administrator shared with this laptop: None, or {id, generated_at, missing[], questions[{text, why}]} (a phone pass gets 403)."""
        return self.review_answer()[0]

    def review_answer(self):
        """(review or None, request) where request is {state, requested_at} of a review this laptop asked for (an older server sends none: state 'none')."""
        b = self._call("GET", "/drop/v1/review")[1]
        r, req = b.get("review"), b.get("request")
        return (r if isinstance(r, dict) else None), (req if isinstance(req, dict) else {"state": "none"})

    def request_review(self, note=""):
        """Ask the dashboard for a review of this visit (laptop pass only). Only leaves a request."""
        return self._call("POST", "/drop/v1/review/request", {"note": note} if note else {})[1]

    def inventory(self):
        return self._call("GET", "/drop/v1/inventory")[1].get("items", [])

    def create_item(self, meta):
        return self._call("POST", "/drop/v1/items", meta)

    def send_chunk(self, client_id, offset, data):
        return self._call("PUT", f"/drop/v1/items/{urllib.parse.quote(client_id)}/chunks?offset={int(offset)}", raw=data)[1]

    def complete(self, client_id, sha256):
        return self._call("POST", f"/drop/v1/items/{urllib.parse.quote(client_id)}/complete", {"sha256": sha256})[1]

    def note(self, meta):
        return self._call("POST", "/drop/v1/notes", meta)


# ------------------------------------------------------------------------------------------------------------------ the outbox

def make_gzip_copy(path):
    """A gzipped copy of a text file in `<visit>/outbox-cache/`, named `<name>.gz`; the same bytes every time (no time in the header), so a resumed send still matches. None if it could not be made or is not smaller."""
    cache = os.path.join(os.path.dirname(os.path.dirname(path)), CACHE_DIR)
    out = os.path.join(cache, os.path.basename(path) + ".gz")
    try:
        os.makedirs(cache, exist_ok=True)
        with open(path, "rb") as src, open(out + ".tmp", "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as z:
            for block in iter(lambda: src.read(1 << 20), b""):
                z.write(block)
        if os.path.getsize(out + ".tmp") >= os.path.getsize(path):
            os.remove(out + ".tmp")
            return None
        os.replace(out + ".tmp", out)
        return out
    except OSError:
        return None


def file_size(path):
    """Of what is sent: a locked file (locked.py) goes out readable, unlocked in memory only."""
    return len(locked.read_bytes(path, strict=False)) if locked.is_locked(path) else os.path.getsize(path)


def sha256_file(path):
    h = hashlib.sha256()
    if locked.is_locked(path):
        return hashlib.sha256(locked.read_bytes(path, strict=False)).hexdigest()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class Outbox:
    """What is waiting to go. One row per item; `client_id` is unique, so the same file or the same event is queued once."""
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.execute("""CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY, client_id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, label TEXT, name TEXT, path TEXT, text TEXT, size INTEGER, sha256 TEXT,
                captured_ms INTEGER, offset_ms INTEGER, state TEXT NOT NULL DEFAULT 'waiting', created INTEGER NOT NULL DEFAULT 0, sent INTEGER NOT NULL DEFAULT 0,
                tries INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0, error TEXT, mtime REAL, added REAL NOT NULL)""")
            if "orig_path" not in {c[1] for c in self.db.execute("PRAGMA table_info(items)")}:
                self.db.execute("ALTER TABLE items ADD COLUMN orig_path TEXT")      # the plain file, when a gzipped copy is what is sent
            self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    def add_file(self, path, client_id, label="", captured_ms=None, offset_ms=0, now=None):
        """Queue one file (hashes it once). False if it is already queued, gone or empty. A big text log is queued as a gzipped copy (the plain file stays untouched)."""
        try:
            st = os.stat(path)
            if st.st_size < 1:
                return False
            send_path, orig = path, None
            if st.st_size >= GZIP_MIN and path.lower().endswith(GZIP_EXT) and not locked.is_locked(path):
                zipped = make_gzip_copy(path)
                if zipped:
                    send_path, orig = zipped, path
            digest = sha256_file(send_path)
            size = file_size(send_path)
        except OSError:
            return False
        with self.lock:
            cur = self.db.execute("""INSERT OR IGNORE INTO items (client_id, kind, label, name, path, orig_path, size, sha256, captured_ms, offset_ms, mtime, added)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (client_id, "file", (label or "")[:40], os.path.basename(send_path)[:120], send_path, orig, size, digest,
                                                       captured_ms if captured_ms is not None else int(st.st_mtime * 1000), int(offset_ms or 0), st.st_mtime, time.time() if now is None else now))
            self.db.commit()
            return cur.rowcount > 0

    def use_plain_file(self, item):
        """The server does not take gzip (an older version) or the zipped copy is gone: send the plain file instead. False when there is no plain file to fall back to."""
        orig = item["orig_path"]
        if not orig:
            return False
        try:
            size, digest = file_size(orig), sha256_file(orig)
        except OSError:
            return False
        self.update(item["id"], path=orig, orig_path=None, name=os.path.basename(orig)[:120], size=size, sha256=digest, created=0, sent=0, tries=0, error=None)
        return True

    def add_note(self, client_id, kind, label, text, captured_ms=None, offset_ms=0, now=None):
        text = (text or "").strip()
        if not text:
            return False
        with self.lock:
            cur = self.db.execute("""INSERT OR IGNORE INTO items (client_id, kind, label, text, size, captured_ms, offset_ms, added) VALUES (?,?,?,?,?,?,?,?)""",
                                  (client_id, kind if kind in ("note", "event") else "note", (label or "")[:40], text[:20000], len(text.encode("utf-8")),
                                   captured_ms if captured_ms is not None else int((time.time() if now is None else now) * 1000), int(offset_ms or 0), time.time() if now is None else now))
            self.db.commit()
            return cur.rowcount > 0

    def known_paths(self):
        with self.lock:
            rows = self.db.execute("SELECT path, orig_path, mtime FROM items WHERE path IS NOT NULL").fetchall()
            return {(r["path"], r["mtime"]) for r in rows} | {(r["orig_path"], r["mtime"]) for r in rows if r["orig_path"]}

    def next_ready(self, now):
        with self.lock:
            return self.db.execute("SELECT * FROM items WHERE state = 'waiting' AND next_try <= ? ORDER BY id LIMIT 1", (now,)).fetchone()

    def update(self, item_id, **fields):
        if not fields:
            return
        with self.lock:
            self.db.execute("UPDATE items SET " + ", ".join(f"{k} = ?" for k in fields) + " WHERE id = ?", (*fields.values(), item_id))
            self.db.commit()

    def counts(self):
        with self.lock:
            out = {"waiting": 0, "done": 0, "failed": 0}
            for r in self.db.execute("SELECT state, COUNT(*) AS n FROM items GROUP BY state"):
                out[r["state"]] = r["n"]
            out["bytes_left"] = self.db.execute("SELECT COALESCE(SUM(size - sent),0) AS n FROM items WHERE state = 'waiting' AND kind = 'file'").fetchone()["n"]
            return out

    def failed(self):
        with self.lock:
            return [(r["name"] or r["label"], r["error"]) for r in self.db.execute("SELECT name, label, error FROM items WHERE state = 'failed' ORDER BY id")]

    def retry_failed(self):
        with self.lock:
            self.db.execute("UPDATE items SET state = 'waiting', tries = 0, next_try = 0, error = NULL, created = 0, sent = 0 WHERE state = 'failed'")
            self.db.commit()


# ------------------------------------------------------------------------------------------------------------------ what to queue

def _clock_rows(root):
    """saved name -> (client id, taken laptop time ms, offset ms) from the phone page's clock log, so a phone item keeps the id the phone gave it (the server then stores it once, however it arrived)."""
    out = {}
    try:
        with open(os.path.join(root, "logs", "phone-clock.csv"), "r", encoding="utf-8") as f:
            for line in f.read().splitlines()[1:]:
                p = line.split(",")
                if len(p) >= 7 and p[6]:
                    try:
                        taken = int(time.mktime(time.strptime(p[1], "%Y-%m-%d %H:%M:%S")) * 1000)
                    except ValueError:
                        taken = None
                    try:
                        off = int(p[3]) if p[3] else 0
                    except ValueError:
                        off = 0
                    out[p[0]] = (p[6], taken, off)
    except OSError:
        pass
    return out


def label_of(name):
    """The interview label in a phone file name (`<label>_<time>_<name>` or `note_<label>_<time>.txt`), else ''."""
    m = re.match(r"^(?:note_)?([a-z]+(?:_[a-z]+)*)_\d{6}", name)
    return m.group(1) if m else ""


def scan_visit(outbox, root, now=None):
    """Queue every settled file of the visit's photos / clips / audio / logs folders that is not queued yet. Returns how many were added."""
    now = time.time() if now is None else now
    known = outbox.known_paths()
    clock = _clock_rows(root)
    added = 0
    for sub in FOLDERS:
        folder = os.path.join(root, sub)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            low = name.lower()
            if low in SKIP_NAMES or low.endswith(SKIP_SUFFIX) or not os.path.isfile(path):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if now - st.st_mtime < SETTLE_SECONDS or (path, st.st_mtime) in known:
                continue
            cid, taken, off = clock.get(name, (None, None, 0))
            if not cid:
                if st.st_size < 1:
                    continue
                cid = "lt-" + sha256_file(path)[:40]
            if outbox.add_file(path, cid, label_of(name) or sub, taken, off, now=now):
                added += 1
    return added


def queue_event(outbox, what, note, at=None, now=None):
    """A machine event (Stop, Restart, Alarm ...) stamped with the laptop clock, sent as a small note. Same event at the same second = one."""
    at = time.time() if at is None else at
    cid = "ev-" + hashlib.sha256(f"{what}|{note}|{int(at)}".encode("utf-8")).hexdigest()[:40]
    return outbox.add_note(cid, "event", what, (what + (": " + note if note else "")), captured_ms=int(at * 1000), now=now)


# ------------------------------------------------------------------------------------------------------------------ the sender

class Sender:
    """Does ONE small piece of work per `step()`: a call to create an item, one chunk, the finish, or one note. Returns a short word for the caller:
    'idle' (nothing ready), 'sent' (progress), 'offline' (no answer, will retry), 'blocked' (the person must act: see `blocked`), 'failed' (one item gave up)."""
    def __init__(self, api, outbox, chunk=CHUNK, clock=time.time):
        self.api, self.outbox, self.chunk, self.clock = api, outbox, chunk, clock
        self.blocked = ""            # a sentence when sending cannot go on without the person (pass ended, visit closed, storage full)
        self.last_error = ""
        self.current = ""
        self.progress = 0.0

    def _backoff(self, item, err):
        tries = item["tries"] + 1
        wait = err.retry_after if err.retry_after else min(BACKOFF_MAX, 5 * 2 ** min(tries, 6))
        self.outbox.update(item["id"], tries=tries, next_try=self.clock() + wait, error=err.message[:200])
        self.last_error = err.message

    def _give_up(self, item, text):
        self.outbox.update(item["id"], state="failed", error=text[:200])
        self.last_error = text
        return "failed"

    def step(self):
        item = self.outbox.next_ready(self.clock())
        if item is None:
            self.current, self.progress = "", 0.0
            return "idle"
        self.current = item["name"] or item["label"] or item["kind"]
        try:
            if item["kind"] == "file":
                return self._file_step(item)
            status, _ = self.api.note({"client_id": item["client_id"], "kind": item["kind"], "label": item["label"], "text": item["text"],
                                       "captured_at_ms": item["captured_ms"], "clock_offset_ms": item["offset_ms"]})
            self.outbox.update(item["id"], state="done", error=None)
            return "sent"
        except DropError as e:
            return self._on_error(item, e)

    def _file_step(self, item):
        path = item["path"]
        try:
            size = file_size(path)
        except OSError:
            if self.outbox.use_plain_file(item):
                return "sent"
            return self._give_up(item, "The file is gone from the visit folder.")
        if size != item["size"]:
            return self._give_up(item, "The file changed after it was queued.")
        if not item["created"]:
            status, body = self.api.create_item({"client_id": item["client_id"], "kind": "file", "label": item["label"], "name": item["name"], "size": size, "sha256": item["sha256"],
                                                 "captured_at_ms": item["captured_ms"], "clock_offset_ms": item["offset_ms"]})
            if body.get("status") == "complete":
                self.outbox.update(item["id"], state="done", created=1, sent=size, error=None)
                return "sent"
            self.outbox.update(item["id"], created=1, sent=int(body.get("received") or 0), tries=0)
            return "sent"
        sent = item["sent"]
        if sent >= size:
            body = self.api.complete(item["client_id"], item["sha256"])
            self.outbox.update(item["id"], state="done", error=None)
            self.progress = 1.0
            return "sent"
        if locked.is_locked(path):
            block = locked.read_bytes(path, strict=False)[sent:sent + self.chunk]
        else:
            with open(path, "rb") as f:
                f.seek(sent)
                block = f.read(self.chunk)
        body = self.api.send_chunk(item["client_id"], sent, block)
        got = int(body.get("received") or sent + len(block))
        self.outbox.update(item["id"], sent=got, tries=0, error=None)
        self.progress = got / size
        return "sent"

    def _on_error(self, item, e):
        s = e.status
        if s == 507:
            self.blocked = e.message or "The drop box is full."
            return "blocked"
        if s == 0 or s >= 500 or s == 429:
            self._backoff(item, e)
            return "offline"
        if s == 401:
            self.blocked = "The visit pass has ended or is not valid. Ask for a new pass on the dashboard."
            return "blocked"
        if s == 403:
            self.blocked = e.message or "The dashboard switched this device off or closed the visit."
            return "blocked"
        if s == 409 and "received" in e.body:                           # the server holds a different amount than we thought: carry on from there
            self.outbox.update(item["id"], sent=int(e.body["received"]))
            return "sent"
        if s == 422:                                                    # the server discarded the file (hash mismatch): start it again from zero a few times
            if item["tries"] + 1 >= MAX_TRIES_FAILED:
                return self._give_up(item, e.message)
            self.outbox.update(item["id"], sent=0, created=1, tries=item["tries"] + 1)
            return "sent"
        if s == 415 and item["orig_path"] and self.outbox.use_plain_file(item):    # an older server does not take .gz: send the plain file
            return "sent"
        if s == 404 and item["created"]:                                # the server lost the item: create it again
            self.outbox.update(item["id"], created=0, sent=0)
            return "sent"
        return self._give_up(item, e.message)


class Worker:
    """The background thread: scans the visit folder, steps the sender, renews the pass when it is near its end. `status()` is safe to call from the screen."""
    visit_label = ""                     # added to the visit's name on the dashboard

    def __init__(self, store, root_fn, api_factory=None, interval=3.0, clock=time.time):
        self.store, self.root_fn, self.interval, self.clock = store, root_fn, interval, clock
        self.api_factory = api_factory or (lambda base, token_fn: Api(base, token_fn))
        self.outbox = None
        self.outbox_root = ""
        self.sender = None
        self._stop = threading.Event()
        self._thread = None
        self._last_renew = 0.0
        self._last_scan = 0.0
        self._last_open = -1e9
        self.note = ""
        self.lock = threading.Lock()

    # ---- control
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="drop-sender", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self.lock:
            if self.outbox:
                self.outbox.close()
                self.outbox = None
                self.sender = None

    def unblock(self):
        if self.sender:
            self.sender.blocked = ""

    def _ensure(self):
        """The outbox of the CURRENT visit folder (a new folder = a new outbox). None when there is no folder or no pass."""
        cfg = self.store.load()
        root = self.root_fn()
        if root and cfg["laptop_secret"] and cfg["laptop_url"] and self._needs_visit(cfg, root):
            self._open_visit(cfg, root)
            cfg = self.store.load()
        if not root or not cfg["url"] or not cfg["token"]:
            return None, cfg
        with self.lock:
            if self.outbox is None or self.outbox_root != root:
                if self.outbox:
                    self.outbox.close()
                self.outbox = Outbox(os.path.join(root, OUTBOX_FILE))
                self.outbox_root = root
                api = self.api_factory(cfg["url"], lambda: self.store.load()["token"])
                self.sender = Sender(api, self.outbox, clock=self.clock)
        return root, cfg

    def _needs_visit(self, cfg, root):
        """An enrolled laptop needs a new visit when it has no pass, the pass is for another visit folder, or the pass is about to end."""
        if not cfg["token"] or cfg["pass_root"] != root:
            return True
        exp = decode_pass(cfg["token"]).get("exp", 0)
        return bool(exp) and exp - self.clock() < 3600

    def _open_visit(self, cfg, root):
        """Asks the server for a visit of its own (the engineer pastes nothing). At most once a minute; offline just waits; a switched-off laptop says so."""
        if self.clock() - self._last_open < 60:
            return
        self._last_open = self.clock()
        try:
            api = self.api_factory(cfg["laptop_url"], lambda: "")
            r = api.laptop_visit(cfg["laptop_secret"], *([self.visit_label] if self.visit_label else []))
        except DropError as e:
            if e.status != 0:
                self.note = e.message
            return
        if r.get("token"):
            self.store.save(url=cfg["laptop_url"], token=r["token"], enabled=True, pass_root=root)
            self.unblock()
            self.note = ""

    def queue_event(self, what, note, at=None):
        """Called from the screen when an event is pressed or arrives from the phone (works even before sending is switched on: it just waits)."""
        root, cfg = self._ensure()
        if self.outbox is not None:
            queue_event(self.outbox, what, note, at)

    def work_once(self):
        """One loop turn (also used by tests). Returns the sender's word or 'off'."""
        root, cfg = self._ensure()
        if root is None:
            return "off"
        if self.clock() - self._last_scan >= 5:
            self._last_scan = self.clock()
            scan_visit(self.outbox, root, now=self.clock())
        if not cfg["enabled"]:
            return "paused"
        if self.sender.blocked:
            return "blocked"
        self._maybe_renew(cfg)
        return self.sender.step()

    def _maybe_renew(self, cfg):
        if self.clock() - self._last_renew < 600:
            return
        self._last_renew = self.clock()
        claims = decode_pass(cfg["token"])
        if not claims:
            return
        try:
            api = self.sender.api
            me = api.me()
            ends = _iso_to_epoch(me.get("visit_ends_at"))
            if int(claims.get("exp", 0)) - self.clock() < 86400 or (ends and ends > int(claims.get("exp", 0))):
                r = api.renew()
                if r.get("token"):
                    self.store.save(token=r["token"])
        except DropError as e:
            if e.status not in (0, 409):                            # offline or "not yet" are normal; the pass problems show when sending
                self.note = e.message

    def _loop(self):
        while not self._stop.is_set():
            try:
                word = self.work_once()
            except Exception as e:                                  # the thread must never die: show the reason instead
                word, self.note = "idle", f"Sending hit a problem: {e}"
            self._stop.wait(0.05 if word == "sent" else (self.interval if word != "offline" else 1.0))

    # ---- what the screen shows
    def status(self):
        cfg = self.store.load()
        counts = self.outbox.counts() if self.outbox else {"waiting": 0, "done": 0, "failed": 0, "bytes_left": 0}
        return {"have_pass": bool(cfg["token"] and cfg["url"]), "enrolled": bool(cfg["laptop_secret"]), "enabled": cfg["enabled"], "pass": pass_text(cfg["token"], self.clock()) if cfg["token"] else "",
                "url": cfg["url"], "counts": counts, "blocked": self.sender.blocked if self.sender else "", "current": self.sender.current if self.sender else "",
                "progress": self.sender.progress if self.sender else 0.0, "last_error": (self.sender.last_error if self.sender else "") or self.note}


def _iso_to_epoch(text):
    try:
        return int(time.mktime(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S"))) - time.timezone if text else 0
    except ValueError:
        return 0


def describe(status):
    """One or two plain lines for the Guided checklist."""
    if not status["have_pass"] and status.get("enrolled"):
        return "This laptop is enrolled: the visit opens by itself once a visit folder is chosen (step 4). Nothing to paste." + (" " + status["last_error"] if status["last_error"] else "")
    if not status["have_pass"]:
        return "No visit key yet. Everything you collect is saved on this PC and is sent by itself as soon as you add the key (later is fine, even after the visit)."
    c = status["counts"]
    parts = [status["pass"]]
    if status["blocked"]:
        parts.append("STOPPED: " + status["blocked"])
    elif not status["enabled"]:
        parts.append(f"paused; {c['waiting']} waiting (press Start sending)")
    elif c["waiting"]:
        mb = c["bytes_left"] / 1048576
        parts.append(f"sending: {c['waiting']} waiting ({mb:.1f} MB left)" + (f", now {status['current']} {int(status['progress'] * 100)}%" if status["current"] else ""))
    else:
        parts.append(f"everything sent ({c['done']} items)")
    if c["failed"]:
        parts.append(f"{c['failed']} could not be sent")
    if status["last_error"] and not status["blocked"]:
        parts.append("last problem: " + status["last_error"])
    return " | ".join(parts)
