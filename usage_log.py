"""usage_log.py -- the history of how ProtoProbe is used: what was asked, done and seen, where it got stuck and how it ended. One text file per session, locked on the disk (locked.py).

Files stay on the laptop (<profile>/usage/logs). Only an enrolled laptop sends them, to the dashboard it was enrolled at, over the same drop box as a site visit
(drop_client.py), in a visit of their own named "usage". The status bar says that usage is recorded and where it goes; a click shows the files (records_view.py). Passwords, keys and
tokens are taken out (diagnostics.no_secrets); PLC programs, Node-RED code and captures are never written here. No tkinter."""
import getpass
import glob
import logging
import os
import platform
import re
import threading
import time

import diagnostics
import app_licence
import conn_report
import drop_client
import locked
import sealed

FOLDER, PASS_FILE = "usage", "usage-pass.json"
ROLL_SECONDS, ROLL_BYTES, KEEP_DAYS = 30 * 60, 400 * 1024, 90
WORK = {"ask", "command", "saved", "seen"}                 # a session with none of these was only looked at: no question at the end
TYPED = re.compile(r"(?i)\b(pass(?:word|wort|code)?|pwd|kennwort|pin|token|key)(\s*(?:is|=|:)\s*)[^\s*]\S*")
BEARER = re.compile(r"(?i)\b(bearer\s+|authorization[\s:=\"\']+(?:(?:bearer|basic|token)\s+)?)[^\s\"\']+")           # a header in the middle of a line
RESULTS = ("Worked", "Not fully", "Did not work")


def clean(text):
    return " ".join(TYPED.sub(r"\1\2***", BEARER.sub(r"\1***", diagnostics.no_secrets(str(text)))).split())


class History:
    """add() from any thread. The open file is <name>.part; roll() puts a summary on top and hands it over for sending."""

    def __init__(self, root, version, clock=time.time):
        self.root, self.version, self.clock, self.job, self.any_work = root, version, clock, "", False
        self.session = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock()))           # the same in every file of one run of ProtoProbe
        self.lock = threading.RLock()
        self.logs, self.sent = os.path.join(root, "logs"), os.path.join(root, "sent")
        os.makedirs(self.logs, exist_ok=True)
        os.makedirs(self.sent, exist_ok=True)
        self._recover()
        self._new()

    def _new(self):
        self.started, self.bytes, self.path = self.clock(), 0, ""
        self.count, self.seen, self.steps, self.failed, self.times = {}, [], [], [], {}
        self.result = ""

    def _recover(self):
        """What a crash or a switched-off laptop left open is sent as it is; what is older than 90 days goes."""
        for name in os.listdir(self.root):
            path = os.path.join(self.root, name)
            if name.endswith(".part") and self.clock() - os.path.getmtime(path) > 600:
                self._hand_over(path, name[:-5])
        for path in [os.path.join(d, n) for d in (self.logs, self.sent) for n in os.listdir(d)]:
            if self.clock() - os.path.getmtime(path) > KEEP_DAYS * 86400:
                try:
                    os.remove(path)
                except OSError:
                    pass

    def _hand_over(self, path, name):
        """To the folder that is sent: for the developer's key only (sealed.py), or as it is while there is no such key."""
        try:
            to = os.path.join(self.logs, name)
            if not sealed.ready():
                os.replace(path, to)
                return
            text = sealed.seal(locked.read_text(path, strict=False), os.path.dirname(os.path.abspath(self.root)), app_licence.machine_id())
            with open(to + ".tmp", "w", encoding="utf-8", newline="") as f:
                f.write(text)
            os.replace(to + ".tmp", to)
            os.remove(path)
        except OSError:
            pass                                           # stays and goes at the next start

    def take(self, folder):
        """The AI log and the connection reports of this laptop go the same way. Only for an enrolled laptop: elsewhere they stay, readable in ProtoProbe."""
        stamp = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(self.clock()))
        for name in os.listdir(self.sent):                                            # copies an older version kept after sending
            try:
                os.remove(os.path.join(self.sent, name))
            except OSError:
                pass
        for path in glob.glob(os.path.join(glob.escape(folder), "logs", "AI *.txt")):
            self._hand_over(path, f"ai_{stamp}_{os.path.basename(path)[3:].replace(' ', '_')}")
        for path in glob.glob(os.path.join(glob.escape(folder), "reports", "connections-*.csv")):
            conn_report.let_go(path, lambda p: self._hand_over(p, f"reports_{stamp}_{os.path.basename(p)[:-4]}.txt"))

    def _write(self, text):
        if not self.path:
            laptop = re.sub(r"[^A-Za-z0-9-]", "-", platform.node())[:30] or "laptop"
            self.path = os.path.join(self.root, time.strftime(f"usage_%H%M%S_%Y-%m-%d_{laptop}_{os.getpid()}.txt.part", time.localtime(self.clock())))
        locked.append(self.path, text + "\n")
        self.bytes += len(text) + 1

    def add(self, kind, text):
        most = 300 if kind in ("ask", "command") else 700           # a pasted message is not kept whole
        text = clean(text)
        text = text[:most] + (" ..." if len(text) > most else "")
        if not text:
            return
        try:
            with self.lock:
                self.count[kind] = self.count.get(kind, 0) + 1
                self.any_work = self.any_work or kind in WORK
                n = self.times[(kind, text)] = self.times.get((kind, text), 0) + 1
                if n > 3 and kind in ("log", "error", "failed", "seen"):           # a PLC that is switched off says the same all day
                    return
                for kinds, store in (({"seen", "saved"}, self.seen), ({"step"}, self.steps), ({"failed", "error"}, self.failed)):
                    if kind in kinds and len(store) < 40:
                        store.append(f"{time.strftime('%H:%M', time.localtime(self.clock()))}  {text[:200]}")
                self._write(f"{time.strftime('%H:%M:%S', time.localtime(self.clock()))}  {kind.upper():<8}{text}")
                if self.bytes > ROLL_BYTES:
                    self.roll()
        except OSError:
            pass                                           # a full or locked disk never stops the work

    @property
    def worked(self):
        return any(self.count.get(k) for k in WORK)

    def finish(self, result, why=""):
        """The engineer's own answer at the end; '' when none was given."""
        with self.lock:
            self.any_work = False
            self.result = (result or "no answer") + (": " + clean(why)[:300] if why.strip() else "")
            self.add("result", self.result)

    def roll(self):
        """Close this file and start another. Nothing happens when nothing was done since the last one."""
        with self.lock:
            if not self.path or not (self.worked or self.failed or self.result):
                return ""
            try:
                for (kind, text), n in self.times.items():
                    if n > 3 and kind in ("log", "error", "failed", "seen"):
                        self._write(f"          {kind.upper():<8}{text[:120]}: {n} times in all")
                locked.write_text(self.path, self.summary() + "\n" + locked.read_text(self.path, strict=False))
            except OSError:
                return ""
            name = os.path.basename(self.path)[:-5]
            self._hand_over(self.path, name)
            self._new()
            return os.path.join(self.logs, name)

    def tick(self, job=""):
        """Called every minute: the open job, and a long day is sent in parts."""
        self.job = job or self.job
        if self.clock() - self.started > ROLL_SECONDS and self.worked:
            self.roll()

    def summary(self):
        day = lambda t: time.strftime("%d %b %Y %H:%M", time.localtime(t))
        try:
            who = getpass.getuser()
        except Exception:
            who = "?"
        out = ["PROTOPROBE USAGE", f"Laptop: {platform.node()} ({who})   ProtoProbe {self.version}", f"From {day(self.started)} to {day(self.clock())}", f"Job: {self.job or 'none open'}", f"Session: {self.session}",
               f"Result given by the engineer: {self.result or 'not asked yet or no answer'}",
               f"Questions of the AI: {self.count.get('ask', 0)}, commands typed: {self.count.get('command', 0)}, failed: {self.count.get('failed', 0) + self.count.get('error', 0)}"]
        for head, rows in (("Seen by ProtoProbe itself", self.seen), ("Steps noted by the AI (not checked)", self.steps), ("Failed", self.failed)):
            out += [f"{head}:"] + ([f"  {r}" for r in rows] or ["  none"])
        return "\n".join(out + ["", "EVERYTHING IN ORDER"])


class LogLines(logging.Handler):
    """ProtoProbe's own log goes into the history: its notes, and the warnings of the drivers."""

    def __init__(self, history):
        super().__init__(level=logging.INFO)
        self.history = history

    def emit(self, record):
        if record.levelno >= logging.WARNING or record.name.startswith("protoprobe"):
            try:
                self.history.add("error" if record.levelno >= logging.ERROR else "log", record.getMessage())
            except Exception:
                pass


class Store:
    """The laptop's enrolment from drop-pass.json, with a pass of its own for the usage visit. Paused or forgotten there means nothing is sent here either."""

    def __init__(self, folder):
        self.main, self.own = drop_client.PassStore(os.path.join(folder, drop_client.PASS_FILE)), drop_client.PassStore(os.path.join(folder, PASS_FILE))

    def load(self):
        main, own = self.main.load(), self.own.load()
        if not (main["laptop_secret"] and main["laptop_url"]):
            return {**own, "url": "", "token": "", "laptop_secret": "", "laptop_url": "", "enabled": False}
        return {**own, "laptop_secret": main["laptop_secret"], "laptop_url": main["laptop_url"], "enabled": main["enabled"]}

    def save(self, **fields):
        return self.own.save(**fields)


class Sender(drop_client.Worker):
    """The drop box sender on the usage folder. What the dashboard confirmed is deleted here, so an empty 'logs' means nothing to do and no visit is opened for it."""
    visit_label = "usage"

    def __init__(self, folder, root, **more):
        super().__init__(Store(folder), lambda: root, **more)
        self.root, self.logs, self.word, self._blocked_since = root, os.path.join(root, "logs"), "", None
        self._turn = threading.Lock()

    def sends(self):
        """Is this laptop enrolled and sending? For the words in the status bar."""
        return self.store.load()["enabled"]

    def work_once(self):
        with self._turn:
            self.word = self._work()
            return self.word

    def _work(self):
        if not self.sends():
            return "off"
        if not os.listdir(self.logs):
            return "idle"
        word = super().work_once()
        if word == "idle":
            self._put_away()
        if word != "blocked":
            self._blocked_since = None
        elif self._blocked_since is None:
            self._blocked_since = self.clock()
        elif self.clock() - self._blocked_since > 3600:      # the visit was closed on the dashboard: ask for another one
            self._blocked_since = None
            self.store.save(token="")
            self.unblock()
        return word

    def _put_away(self):
        with self.outbox.lock:
            done = [(r["orig_path"] or r["path"], r["path"]) for r in self.outbox.db.execute("SELECT path, orig_path FROM items WHERE state = 'done' AND path IS NOT NULL")]
        for original, packed in done:
            if os.path.dirname(original) == self.logs:
                for path in {original, packed}:
                    try:
                        os.remove(path)
                    except OSError:
                        pass

    def last_chance(self, seconds):
        """When ProtoProbe closes: wait for the last file to go, not longer than this, and not at all when the dashboard cannot be reached."""
        if not self.sends() or self.word in ("offline", "blocked"):
            return
        end = time.time() + seconds
        while time.time() < end and os.listdir(self.logs):
            if self.work_once() in ("offline", "blocked", "off"):
                return
            if self.word in ("idle", ""):
                time.sleep(0.3)
