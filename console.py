"""console.py -- the commands of the Command line screen. Only ProtoProbe's own reading commands: there is no way to run a Windows command, and no write to a PLC.
Pure functions over a Host object (connections, read, check, log lines), so they are tested without a screen or a network."""
import csv
import os
import re
import shlex
import time

import ask
import help_content

HELP = (
    ("(a question)", "answered from ProtoProbe's help, for example: how do I connect an FX5U"),
    ("where is ...", "finds a button or a screen, for example: where is capture traffic"),
    ("open SCREEN", "go to a screen, for example: open live values. The name alone works too"),
    ("status", "version, connections and what is running"),
    ("list", "the saved connections and their addresses"),
    ("tags NAME", "the tags of a connection"),
    ("ping NAME or IP", "does the device answer a ping"),
    ("check NAME", "does the PLC accept the link"),
    ("read NAME [TAG ...]", "read the tags once"),
    ("log NAME SECONDS EVERY FILE.csv", "read again and again into a CSV file, for example: log press 600 5 press.csv"),
    ("probe IP", "which MC / SLMP port and transport answer"),
    ("raw --make modbus --ip IP --start 4X0 --count 10", "raw registers (same options as plcread)"),
    ("events [N]", "the last lines of ProtoProbe's own log"),
    ("report", "open Report a problem"),
    ("clear", "empty the screen"),
)
MIN_EVERY, MAX_SECONDS = 2, 12 * 3600


class Host:
    """What the commands may use. The app gives the real functions, a test gives fakes."""

    def __init__(self, version, connections, read, check, ping, plcread, events, address, folder, answer, screens):
        self.version, self.connections, self.read, self.check = version, connections, read, check      # connections() -> {name: Connection}; read(conn, tags) -> ({name: value}, error)
        self.ping, self.plcread, self.events, self.address, self.folder = ping, plcread, events, address, folder
        self.places = ()                                           # every button and menu entry, set by the screen
        self.answer, self.screens = answer, screens                # answer(question, places) -> (text, screen key); screens() -> the keys


def table(rows, heads):
    rows = [[str(c) for c in r] for r in rows]
    width = [max(len(r[i]) for r in [list(heads)] + rows) for i in range(len(heads))]
    return "\n".join("  ".join(c.ljust(width[i]) for i, c in enumerate(r)).rstrip() for r in [list(heads), ["-" * w for w in width]] + rows)


def find(host, name):
    conns = host.connections()
    hit = conns.get(name) or next((c for n, c in conns.items() if n.lower() == name.lower()), None)
    if hit is None:
        raise ValueError(f"No connection called '{name}'. Type list to see them.")
    return hit


def _tags(conn, names):
    if not conn.tags:
        raise ValueError(f"{conn.name} has no tags yet.")
    if not names:
        return list(conn.tags)
    chosen = [t for t in conn.tags if t["name"].lower() in {n.lower() for n in names}]
    missing = [n for n in names if n.lower() not in {t["name"].lower() for t in chosen}]
    if missing:
        raise ValueError("No tag called " + ", ".join(missing) + ". Type tags " + conn.name)
    return chosen


def log_to_file(host, conn, seconds, every, path, say, stopped, clock=time.time, sleep=time.sleep):
    """One CSV row per reading: time, then one column per tag. A failed reading leaves the cells empty, never a made-up value. Returns (rows, failed)."""
    names = [t["name"] for t in conn.tags]
    rows = failed = 0
    with open(path, "x", encoding="utf-8", newline="") as f:             # "x": an existing file is never overwritten
        w = csv.writer(f)
        w.writerow(["time"] + names)
        end, due = clock() + seconds, clock()
        while clock() < end and not stopped():
            values, error = host.read(conn, conn.tags)
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock()))] + ["" if values.get(n) is None else values[n] for n in names])
            f.flush()
            rows += 1
            if error or any(values.get(n) is None for n in names):
                failed += 1
                if failed == 1:
                    say(f"reading {rows}: {error or 'some tags gave no value'}")
            due += every
            while clock() < min(due, end) and not stopped():
                sleep(min(0.2, max(0.0, due - clock())))
    return rows, failed


def run(line, host, say, stopped=lambda: False):
    """Run one typed line; output goes to say(text). Returns 'clear' / 'report' / 'open:<screen>' for the screen to act on, else None. Never raises for a typing mistake."""
    try:
        words = shlex.split(line, posix=False)
        words = [w.strip('"') for w in words]
        if not words:
            return None
        cmd, args = words[0].lower(), words[1:]
        if line.strip().endswith("?") and len(words) > 1:
            say(host.answer(line, host.places)[0])
            return None
        need = {"tags": 1, "ping": 1, "check": 1, "read": 1, "log": 4, "probe": 1, "raw": 1, "open": 1}.get(cmd, 0)
        if len(args) < need:
            raise ValueError("Use: " + next(u for u, _ in HELP if u.split()[0] == cmd))
        if cmd in ("help", "?"):
            say(table(HELP, ("Command", "What it does")))
        elif cmd in ("clear", "report"):
            return cmd
        elif cmd == "status":
            conns = host.connections()
            running = sum(1 for c in conns.values() if c.thread is not None and c.thread.is_alive())
            say(f"ProtoProbe {host.version}   connections: {len(conns)}   reading now: {running}")
        elif cmd == "list":
            conns = host.connections()
            say(table([(c.name, host.address(c), len(c.tags), c.status) for c in conns.values()], ("Name", "Address", "Tags", "Status")) if conns else "No connections yet.")
        elif cmd == "tags":
            conn = find(host, args[0])
            say(table([(t["name"], t.get("data_type", ""), conn.latest_values.get(t["name"], "")) for t in _tags(conn, args[1:])], ("Tag", "Type", "Last value")))
        elif cmd == "ping":
            ip = args[0]
            if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
                conn = find(host, ip)
                ip = conn.interface.get("ip") or conn.interface.get("device_ip") or ""
                if not ip:
                    raise ValueError(f"{conn.name} has no IP address to ping.")
            say(f"{ip}: " + ("answers" if host.ping(ip) else "no answer (some networks block ping)"))
        elif cmd == "check":
            conn = find(host, args[0])
            say(host.check(conn))
        elif cmd == "read":
            conn = find(host, args[0])
            tags = _tags(conn, args[1:])
            values, error = host.read(conn, tags)
            if error:
                say(error)
            say(table([(t["name"], "no value" if values.get(t["name"]) is None else values[t["name"]]) for t in tags], ("Tag", "Value")))
        elif cmd == "log":
            conn = find(host, args[0])
            _tags(conn, ())
            try:
                seconds, every = float(args[1]), float(args[2])
            except ValueError:
                raise ValueError("SECONDS and EVERY are numbers, for example: log press 600 5 press.csv") from None
            if not (MIN_EVERY <= every <= seconds <= MAX_SECONDS):
                raise ValueError(f"EVERY is at least {MIN_EVERY} s, and SECONDS at most {MAX_SECONDS} (12 hours).")
            path = args[3] if os.path.isabs(args[3]) else os.path.join(host.folder(), args[3])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            say(f"Logging {len(conn.tags)} tag(s) every {every:g} s into {path}. Stop ends it.")
            rows, failed = log_to_file(host, conn, seconds, every, path, say, stopped)
            say(f"{rows} reading(s) saved" + (f", {failed} with missing values" if failed else "") + f": {path}")
        elif cmd in ("probe", "raw"):
            host.plcread([cmd] + args, say)
        elif cmd == "events":
            count = int(args[0]) if args and args[0].isdigit() else 20
            say("\n".join(list(host.events())[-count:]) or "Nothing logged yet.")
        elif cmd == "open":
            key = ask.find_screen(" ".join(args), host.screens())
            if key is None:
                text, _key = host.answer(" ".join(args), host.places)                     # "open mqtt": no such screen, but there is an answer
                raise ValueError(text if "no written answer" not in text else "No screen with that name. Screens: "
                                 + ", ".join(ask.screen_name(k) for k in host.screens() if k not in help_content.HIDDEN_TABS))
            return "open:" + key
        elif len(words) <= 3 and ask.find_screen(line, host.screens()) and not line.strip().endswith("?"):
            return "open:" + ask.find_screen(line, host.screens())
        else:
            say(host.answer(line, host.places)[0])
    except FileExistsError as exc:
        say(f"That file exists already: {exc.filename}. Choose another name.")
    except (ValueError, OSError) as exc:
        say(str(exc))
    return None
