"""console.py -- the commands of the Command line screen. Only ProtoProbe's own reading commands: there is no way to run a Windows command, and no write to a PLC.
Pure functions over a Host object (connections, read, check, log lines), so they are tested without a screen or a network."""
import concurrent.futures
import csv
import json
import os
import re
import shlex
import struct
import time

import ask
import find_plc
import glossary
import help_content
import log_data
import logbook
import logic_replay
import modbus_scan
import netcheck
import tag_import
import where

HELP = (
    ("(your own words)", "it runs, for example: scan my network, read all tags of press, why is press not connecting"),
    ("(a question)", "answered from ProtoProbe's help, for example: how do I connect an FX5U"),
    ("where is ...", "finds a button or a screen, for example: where is capture traffic"),
    ("open SCREEN", "go to a screen, or to the screen of a button: open live values. The name alone works too"),
    ("scan [RANGE]", "finds the devices and PLCs on this laptop's network, or in a range such as 192.168.1.1-100"),
    ("ip", "this laptop's own addresses"),
    ("wifi", "which Wi-Fi this laptop is on"),
    ("traffic", "how much each network adapter of this laptop sends and receives now"),
    ("serial [COMx]", "find the Modbus device on the USB-RS485 adapter: tries the usual settings, IDs 1 to 5"),
    ("regs [COM5 | IP] [id N] [holding|input] [0-79]", "read a Modbus device that has no connection yet: every register that is not 0"),
    ("internet", "does the internet work on this laptop"),
    ("com", "the COM ports: which one is the USB adapter"),
    ("who PORT", "which program of this PC uses a port: who 1883"),
    ("ports IP [PORT ...]", "which PLC ports are open"),
    ("doctor NAME or IP", "why it does not connect: network, ping, ports, link"),
    ("status", "version, connections and what is running"),
    ("list", "the saved connections and their addresses"),
    ("tags NAME", "the tags of a connection"),
    ("ping NAME or IP", "does the device answer a ping"),
    ("check NAME", "does the PLC accept the link"),
    ("read NAME [TAG or ADDRESS ...]", "read once: all tags, some tags, or an address such as D100, DB1.DBW4, 40001"),
    ("log NAME SECONDS EVERY [FILE.csv]", "read again and again into a CSV file, for example: log press 600 5"),
    ("probe IP", "which MC / SLMP port and transport answer"),
    ("raw --make modbus --ip IP --start 4X0 --count 10", "raw registers (same options as plcread)"),
    ("replay [FLOW.json LOG.csv ...]", "run the logic of a Node-RED flow over an old gateway log (asks for the files); replay again after a change"),
    ("logbook [BOOK.csv] [MACHINE]", "hold that result against the operator's logbook: found, missed, extra"),
    ("logic THE RULE IN YOUR WORDS", "make a request for an AI to change the replayed flow, then test its answer on the same log; logic back undoes it"),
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
        self.scan = self.tcp_open = self.laptop = self.port_users = self.wifi = self.traffic = self.serial = self.registers = self.node = None
        self.hidden = {}
        self.owner = lambda on=None: False                         # the owner's own commands (logic): owner() = shown here, owner(True/False) switches them
        self.replayed, self.replay_args, self.book_args, self.compared = None, [], [], ""
        self.log_columns, self.differences, self.earlier = [], "", []      # the last replay, what it was asked with, the logbook, and its result
        self.word_order = {}                                       # (COM port or IP, ID) -> "ABCD" or "CDAB", seen in its registers
        self.device = None                                         # (COM port or IP, ID, baud, parity) of the Modbus device that answered last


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


IP = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
NAMED = ("tags", "ping", "check", "read", "log", "doctor")                                # commands that start with a connection's name
_MODBUS = re.compile(r"^(holding|input|coil)\[(\d{1,5})\]$", re.I)


def address_tag(conn, text):
    """An address typed instead of a tag name -> a tag to read once, or None when it is not an address of this kind of PLC."""
    m = _MODBUS.match(text)
    if m and conn.protocol.startswith("modbus"):
        return {"name": text, "address": int(m[2]), "register_type": m[1].lower(), "data_type": "int16"}
    protocol, tag, why = tag_import.parse_address(text, text, hint=conn.protocol)
    if protocol is None or protocol.split("_")[0] != conn.protocol.split("_")[0]:
        return None
    if tag is None:
        raise ValueError(why)
    return tag


def _tags(conn, names):
    if names and any(address_tag(conn, n) for n in names if n.lower() not in {t["name"].lower() for t in conn.tags}):
        own = {t["name"].lower(): t for t in conn.tags}
        found = [(n, own.get(n.lower()) or address_tag(conn, n)) for n in names]
        unknown = [n for n, t in found if t is None]
        if unknown:
            raise ValueError("No tag or address called " + ", ".join(unknown) + ".")
        return [t for _n, t in found]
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
            due = max(due + every, clock())                              # a late reading is not made up for by a quick burst
            while clock() < min(due, end) and not stopped():
                sleep(min(0.2, max(0.0, due - clock())))
    return rows, failed


# ---- plain words -> a command ----------------------------------------------------------------------------------------------------
_HOW = re.compile(r"\b(how|where|which|should|explain|meaning|mean|formula|difference|can i|what is a|what if)\b")
_CHANGE = re.compile(r"\b(write|force|set|change|reset|delete|remove|add|rename|edit|import|start|stop)\b")
_TROUBLE = re.compile(r"\b(not|cant|cannot|wont|isnt|doesnt|no)\b.*\b(connect\w*|answer\w*|read\w*|respon\w*|work\w*|link|communicat\w*)\b|\b(offline|unreachable|problem|issue|fault|error|diagnose|doctor|troubleshoot|wrong|disconnect\w*)\b")
_FIND = re.compile(r"\b(scan|search|find|detect|discover|look for)\b.*\b(network|lan|plcs?|devices?|ips?|ip address(es)?)\b|\bscan$|\b(what|which|show|list)\b.*\b(devices?|plcs?)\b.*\bnetwork\b")
_MY_IP = re.compile(r"\b(my|this|laptop|laptops|pc|pcs|computer)\b.*\bip\b|\bip\b.*\b(my|this|laptop|pc|computer)\b")
_READ = re.compile(r"\b(read|show|get|give|display|what|whats|value|values|reading|readings|current|now|monitor|tell)\b")
_SERIAL = re.compile(r"\b(rs ?485|rs ?232|modbus rtu|rtu|serial)\b|\b(meter|mfm)\b")
_IP_WORDS = set("check show tell give get see find list what whats is me my the a all ip ips ipconfig addres adress address addresses wifi lan ethernet of for laptop this pc now please details number config".split())
_SPAN = re.compile(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b")
_FILLER = set("read show get give display what whats is are the value values reading readings current now monitor tell me all every tag tags of from in on for please plc my data to a an and once connection it its".split())


def _plain(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "")).split())


def _has(text, name):
    return bool(_plain(name)) and f" {_plain(name)} " in f" {text} "


def _quoted(name):
    return f'"{name}"' if re.search(r"\s", name) else name


def _span(number, unit):
    return float(number) * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)


def meant(line, host):
    """The command a sentence asks for ('read all tags of press' -> 'read press'), or None: then it is a question for the help. Only what the words
    say: a name or an address that is not there is never filled in, except when there is a single connection."""
    low, conns = re.sub(r"^((can|could|would|will) you|please|pls|kindly|i want to|i need to|lets|let us)( please)? ", "", _plain(line)), list(host.connections().values())
    if not low or glossary.find(line):                          # "what is ip": the meaning comes first, see reply()
        return None
    hit = max((c for c in conns if _has(low, c.name)), key=lambda c: len(c.name), default=None)
    ip = IP.search(line)
    target = _quoted(hit.name) if hit else ip[0] if ip else ""
    if hit and low == _plain(hit.name):
        return ("read " if hit.tags else "check ") + target
    if re.fullmatch(r"(show |give |get )?(me )?(the )?(status|list)( of)?( all)?( the)?( plcs?| connections?)?|(show |list )(me )?(all )?(the |my )?(plcs|connections)|plc list", low):
        return "list" if re.search(r"list|plc|connection", low) else "status"
    if re.fullmatch(r"(send|make|write|create) (a |the |me a )?(problem )?report|report (a |the )?(problem|issue|bug)", low):
        return "report"
    if ip and line.strip() == ip[0]:
        return "ping " + target
    if target and _TROUBLE.search(low) and not re.search(r"\b(how|where)\b", low):
        return "doctor " + target
    if re.search(r"\bcom ?ports?\b|\b(serial|usb) (ports?|adapters?|converters?)\b|\bch340\b|\bwhich com\b", low) and re.match(r"(which|what|whats|show|list|find|check|scan|see|my|com|serial|usb|is|detect)\b", low):
        return "com"
    number = re.search(r"\bport (?:no |number )?(\d{1,5})\b|\b(\d{2,5}) port\b", low)
    if number and not ip and not hit and re.search(r"\b(who|whos|using|uses|in use|used by|busy|blocked|blocking|free|occupied|occupying|holds?|holding|taken|engaged?|listening|active|program|application|app)\b", low):
        return "who " + (number[1] or number[2])
    if ip and re.search(r"\bports?\b", low):
        return " ".join(["ports", ip[0]] + re.findall(r"\b\d{2,5}\b", IP.sub(" ", line)))
    low = re.sub(r"\bwi fi\b|\bwireless\b|\bwlan\b", "wifi", low)
    if not ip and not hit and re.search(r"\bips?\b|\bipconfig\b", low) and not set(low.split()) - _IP_WORDS:           # "check ip", "tell me ip", "check wifi ips"
        return "wifi" if "wifi" in low.split() else "ip"
    if re.search(r"\btraffic\b|\b(network|internet|wifi|lan) (speed|usage)\b", low) and not re.search(r"\b(how|where|capture|record|save|plc|why)\b", low):
        return "traffic"
    if re.search(r"\b(what|who|which|show|list|devices?|everything)\b.*\b(connected|devices?)\b.*\b(over|on|to|in|via|by|through)\b( \w+)? (wifi|network|lan)\b", low) and not re.search(r"\bam i\b|\bwhich (wifi|network)\b|\blaptop\b", low):
        own = [find_plc.prefix_of(a["ip"]) for a in host.laptop() if a.get("kind") == "Wi-Fi"] if "wifi" in low.split() else []
        return "scan " + own[0] if own else "scan"
    reads = re.search(r"\b(read|values?|readings?)\b", low) and re.search(r"\b(meter|mfm|com ?\d+)\b", low)                       # "read meter": its values, not only the search
    if not hit and not ip and not reads and _SERIAL.search(low) and re.search(r"\b(test|check|run|scan|read|detect|find|connected)\b", low) and not _TROUBLE.search(low) and not _HOW.search(low) and not _CHANGE.search(low) and (
            not re.match(r"(what|is|why|can|does|when)\b", low)):
        port = re.search(r"\bcom ?(\d{1,3})\b", low)
        return "serial" + (f" COM{port[1]}" if port else "")
    if re.search(r"\bwifi\b", low.replace("wi fi", "wifi")) and re.search(r"\b(name|which|connected|signal|strength|my|current|status|ssid|password)\b", low) and "password" not in low and not _CHANGE.search(low) and "plc" not in low:
        return "wifi"
    if re.search(r"\binternet\b", low) and re.search(r"\b(working|work|connected|ok|available|check|test|is|have|down|slow)\b", low) and not re.search(r"\b(need|needs|without|plc|what|require|requires|send)\b", low):
        return "internet"
    if not _HOW.search(low) and not re.search(r"\b(type|typed|write|open|what|why|can)\b", re.sub(r"^write (the |a |my |new )*logic", "", low)):
        if re.search(r"\b(compare|check|test|match|verify)\b.*\b(log ?book|operators? (book|log))\b", low):
            return "logbook"
        if host.owner() and re.search(r"^(write|make|create|change|new|ai) (the |a |an |my |new )?logic\b", low):
            return "logic " + re.sub(r"^\s*\S+\s+(?:(?:the|a|an|my|new)\s+)?logic\b[\s:,-]*(?:that|so that|for)?\s*", "", line.strip(), flags=re.I)
        if re.search(r"^(replay|run|rerun|test|check|try)\b.*\bagain\b", low) and host.replay_args:
            return "replay again"
        if re.search(r"\b(replay|run|test|try|check)\b.*\b(logic|flow|calc|calculation|node ?red)\b.*\b(logs?|old data|csv)\b|\b(test|run|try) (it )?on (the |an |a )?(old |gateway )?logs?\b|^replay\b", low):
            return "replay"
    if _MY_IP.search(low) and re.match(r"(what|whats|show|tell|which|my|this|laptop|pc)\b", low) and not _CHANGE.search(low) and "plc" not in low:
        return "ip"
    if _CHANGE.search(low) or _HOW.search(low) and not (hit and re.match(r"which\b", low)):
        return None
    if _FIND.search(low) and not hit and not re.search(r"\b(tags?|serial|results?|address of|dont|unknown)\b", low):
        area = re.search(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){2}(?:\.\d{1,3}(?:\s*-\s*\d{1,3}(?:\.\d{1,3}){0,3})?)?(?![\d.])", line)
        return "scan" + (" " + re.sub(r"\s", "", area[0]) if area else "")
    rest = low
    if hit:
        rest = f" {low} ".replace(f" {_plain(hit.name)} ", " ").strip()
    if re.search(r"\b(log|record|save)\b", low) and hit:
        spans = [_span(*m) for m in _SPAN.findall(rest)]
        return f"log {target} {max(spans):g} {min(spans) if len(spans) > 1 else 5:g}" if spans else None
    if target and re.search(r"\b(ping|alive|online|reachable|up)\b", rest):
        return "ping " + target
    if hit and re.search(r"\b(check|test|connect|connected|connecting|link|answer|answering|working|communicating|status|state)\b", rest):
        return "check " + target
    if not hit and re.match(r"(check|test|is|are) ", low) and re.search(r"\b(plc|connection|link)s?\b.*\b(connected|answering|ok|online|working)\b|^(check|test) (the |my )?(plc |modbus )?(plc|connection|link)$", low):
        return "check " + _quoted(conns[0].name) if len(conns) == 1 else "check" if conns else None
    if hit and re.search(r"\b(which|list|names?)\b.*\btags\b|^tags( of| in)?$", rest):
        return "tags " + target
    if not hit and (_READ.search(low) or re.search(r"\bvalues?\b", low)) and not re.search(r"\b(change|changing|wrong|same|strange|formula)\b", low) and not _TROUBLE.search(low) and low != "read values" and (
            _DEVICE.search(low) and not (ip and len(conns) == 1 and conns[0].interface.get("ip") == ip[0]) or host.device and (_QUANTITY.search(low) or not set(rest.split()) - _FILLER)):
        if not any(_has(rest, t["name"]) for c in conns for t in c.tags):
            wish = regs_wish(low, line, host)
            if wish:
                return wish
    if not _READ.search(rest) and not any(_plain(t["name"]) == low for c in conns for t in c.tags):
        return None
    owners = [hit] if hit else conns
    tags = [(c, t["name"]) for c in owners for t in c.tags if _has(rest, t["name"])]
    tags = [(c, n) for c, n in tags if not any(n != m and _has(_plain(m), n) for _c, m in tags)]                       # "Speed" inside "Line speed"
    if tags and len({c.name for c, _n in tags}) == 1:
        return " ".join(["read", _quoted(tags[0][0].name)] + [_quoted(n) for _c, n in tags])
    owner = hit or (conns[0] if len(conns) == 1 else None)
    if owner is None:
        return "read" if conns and (re.search(r"\ball\b.*\b(tags?|values?|readings?)\b|^read all$", low) or low != "read values" and re.search(r"\b(values?|readings?)\b", low) and not set(rest.split()) - _FILLER) else None
    words = [w.strip(",;?!") for w in line.split()]
    found = [w for w in words if re.search(r"\d", w) and not _has(_plain(owner.name), w) and not IP.fullmatch(w) and address_tag(owner, w)]
    if found:
        return " ".join(["read", _quoted(owner.name)] + found)
    return "read " + _quoted(owner.name) if not set(rest.split()) - _FILLER else None


TOPIC_RUN = {"I don't know the PLC's IP": "scan", "Set the laptop's IP": "ip"}              # answers that a command can carry out


def reply(line, host, say):
    """Say the help's answer; 'next:...' when Enter can carry on from there."""
    word = glossary.find(line)
    if word:                                                     # "what is ip": the meaning, then this laptop's own
        say(f"{word[0]}: {word[1]}")
        if word[2]:
            say("\nOn this laptop:")
            run(word[2], host, say)
        return None
    text, key = host.answer(line, host.places)
    todo, conns = TOPIC_RUN.get(text.split("\n")[0]), list(host.connections().values())
    if text.startswith("No answer from a PLC") and len(conns) == 1:
        todo = "doctor " + _quoted(conns[0].name)
    if todo:
        say(f"{text}\nPress Enter to run:  {todo}")
        return "next:" + todo
    if key and key != "console":
        say(f"{text}\nPress Enter to open {ask.screen_name(key)}.")
        return "next:open:" + key
    say(text)
    return None


# ---- the network commands --------------------------------------------------------------------------------------------------------
def _own_networks(host):
    """The networks of this laptop worth searching: no VPN, no virtual adapter, no self-given address."""
    return list(dict.fromkeys(find_plc.prefix_of(a["ip"]) for a in host.laptop() if a.get("kind") not in ("VPN", "Virtual") and not a["ip"].startswith(("169.254.", "127."))))


def scan(host, text, say, stopped):
    area = text or ", ".join(_own_networks(host))
    if not area:
        raise ValueError("This laptop has no network address on a cable or Wi-Fi. Plug the cable in, or give a range: scan 192.168.1.1-254")
    addresses = find_plc.parse_ranges(area)
    say(f"Searching {area} ({len(addresses)} addresses). Stop ends it.")
    got = host.scan(addresses, lambda t: None, stopped)
    rows = [(d["ip"], d.get("name") or "", d.get("vendor") or "", ", ".join(map(str, d["open_ports"])), "; ".join(dict.fromkeys(s["title"] for s in d["suggestions"] if s.get("protocol")))) for d in got["devices"]]
    say(table(rows, ("IP", "Name", "Maker", "Open PLC ports", "Can be")) if rows else "No device answered. Is the laptop in the PLC's network? Type: ip")
    if got.get("skipped"):
        say(f"{got['skipped']} more were not looked at.")


def traffic(host, say, stopped, seconds=3):
    """What each adapter sends and receives, measured over a few seconds. Counts only: no packet is looked at."""
    before, t0 = host.traffic(), time.time()
    if not before:
        raise ValueError("Windows gives no counters for the network adapters.")
    say(f"Measuring for {seconds} seconds ...")
    while time.time() - t0 < seconds and not stopped():
        time.sleep(0.1)
    after, took = host.traffic(), max(time.time() - t0, 0.1)
    rate = lambda n: f"{n / took / 1e6:.1f} MB/s" if n / took >= 1e6 else f"{n / took / 1000:.1f} kB/s"
    say(table([(name, rate(max(0, got - before[name][0])), rate(max(0, sent - before[name][1])), f"{got / 1e6:,.0f} MB", f"{sent / 1e6:,.0f} MB") for name, (got, sent) in after.items() if name in before],
              ("Adapter", "Receives", "Sends", "Received so far", "Sent so far")))
    say("To see what is in it: Network tools > Capture traffic (Run as administrator).")


def replay(host, args, say, stopped):
    """Run a flow's logic over a log. 'again': the same files once more, then the same logbook."""
    again = [a.lower() for a in args] == ["again"]
    if again and not host.replay_args:
        raise ValueError("Nothing was replayed yet. Type: replay")
    args = host.replay_args if again else args
    same_log = bool(host.replay_args) and args[1:] == host.replay_args[1:]
    given = dict(a.replace('"', "").split("=", 1) for a in args if "=" in a and not os.path.exists(a))
    files = [a for a in args if "=" not in a or os.path.exists(a)]
    if len(files) < 2:
        raise ValueError('Use: replay "flow.json" "log.csv"   or only: replay')
    try:
        with open(files[0], encoding="utf-8-sig") as f:
            flow = json.load(f)
    except ValueError:
        raise ValueError(f"{os.path.basename(files[0])} is not a Node-RED flow export (JSON). The flow comes first, then the logs.") from None
    signals = {}
    for path in files[1:]:
        say(f"Reading {os.path.basename(path)} ...")
        log_data.load(path, signals, cancelled=stopped)
    say(f"Running the logic of {os.path.basename(files[0])} ...")
    got = logic_replay.run(flow, signals, host.node(), given, stopped, hidden=host.hidden)
    if host.replay_args and not again and same_log:
        host.earlier = host.replay_args
    host.replayed, host.replay_args = got, list(args)
    host.log_columns = [(s.name, log_data.show(min(s.v)), log_data.show(max(s.v)), s.step) for s in signals.values() if s.t]
    say(f"{log_data.clock(got.start)} to {log_data.clock(got.end)} replayed in {got.took:.0f} s. Nothing was sent and no PLC was read.")
    say(table(got.points.items(), ("The flow reads", "Taken from the log")))
    rows = []
    for s in got.signals.values():
        kind, events = logic_replay.events_of(s)
        rows.append((s.name, f"{len(events)} batches counted" if kind == "done" else f"on {len(events)} times" if kind == "run" else "", log_data.show(min(s.v)), log_data.show(max(s.v)), log_data.show(s.v[-1])))
    say(table(rows, ("It would send", "", "Lowest", "Highest", "Last")))
    for w in got.warnings[:5]:
        say("The flow says: " + w)
    if same_log and host.book_args:
        before = host.compared
        try:
            book(host, host.book_args, say, before.split(":")[0])
        except ValueError as exc:
            say(str(exc))
            host.compared, host.differences = str(exc), ""
        say("Before: " + before)
    return "replayed"


def book(host, args, say, same=""):
    """The last replay against the operator's logbook. same: the signal of the last comparison, so that before and after are of the same one."""
    if host.replayed is None:
        raise ValueError("First run the logic over a log. Type: replay")
    rows, got = logbook.rows_of(args[0]), host.replayed
    names = logbook.machines(rows)[1]
    machine = next((n for a in args[1:2] for n in names if n.lower() == a.lower()), "")
    if names and not machine:
        words = set().union(*(logic_replay.words_of(p) for p in got.points))
        mine = [n for n in names if logic_replay.words_of(n) <= words]
        if args[1:] or len(mine) != 1:
            raise ValueError("The logbook has more than one machine. Which one?  " + "   ".join(f'logbook "{args[0]}" {n}' for n in names))
        machine = mine[0]
    midnight = time.mktime(time.localtime(got.start)[:3] + (0, 0, 0, 0, 0, -1))
    entries, note = logbook.read(rows, midnight, machine)
    found = logic_replay.compare(got, entries)
    say(f"Logbook{' of ' + machine if machine else ''}: {note}")
    if not found:
        raise ValueError("Nothing to compare: fewer than two complete entries lie inside the log, or the flow sends no batch, run or count signal." if entries else note)
    best = next((c for c in found if c.signal == same), None if same else found[0])
    if best is None:
        raise ValueError(f"{same}: no batch of the logbook found any more.")
    odd = [r for r in logic_replay.table_rows(best) if r[-1] in ("MISSED", "EXTRA")][:12]
    host.differences = "\n".join(f"- {r[-1]}: " + (f"logbook {r[0]} to {r[1]}" if r[-1] == "MISSED" else "flow " + (" to ".join(x for x in r[2:4] if x))) for r in odd)
    say(table(logic_replay.table_rows(best), ("Logbook on", "Logbook off", "Flow start" if best.kind == "run" else "", "Flow end" if best.kind == "run" else "Flow counted", "Difference")))
    host.compared, host.book_args = logic_replay.summary(best), list(args)
    for c in [best] + [c for c in found if c is not best][:2]:
        say(logic_replay.summary(c))
    if best.outside:
        say(f"{best.outside} logbook entries are not compared: the log does not cover them.")
    say(f"Found means within {log_data.length(best.room)}. The book is written by hand: look at a missed or extra one before you change the logic.")


_DEVICE = re.compile(r"\bcom ?\d{1,3}\b|\b(energy |power |flow |selec )?(meter|mfm)\b|\bdevice\b|\breg(ister)?s?\b|\bmodbus\b|\b(holding|input) \d")
_QUANTITY = re.compile(r"\b(voltages?|volts?|currents?|amps?|power|kw|kwh|energy|frequency|hz|pf|power factor)\b")


def regs_wish(low, line, host):
    """'read meter', 'values from com5 id 1', 'read modbus 192.168.1.50 register 0 to 10' -> the regs command, or None."""
    ip, com = IP.search(line), re.search(r"\bcom ?(\d{1,3})\b", low)
    if not (com or ip or host.device or re.search(r"\b(meter|mfm|reg(ister)?s?)\b", low)):
        return None
    out = ["regs"] + ([f"COM{com[1]}"] if com else [ip[0]] if ip else [])
    unit = re.search(r"\b(?:id|unit|slave|station)(?: no| number| id)? ?(\d{1,3})\b", low)
    kind = re.search(r"\b(holding|input)\b", low)
    plain = IP.sub(" ", line.lower())
    span = re.search(r"\b(\d{1,5}) ?(?:to|-) ?(\d{1,5})\b", plain) or re.search(r"\b(?:holding|input|reg(?:ister)?s?|address)\D{0,3}(\d{1,5})\b()", plain)
    count = re.search(r"\b(?:1st|first|top) (\d{1,3})\b", plain) or re.search(r"\b(\d{1,3}) reg(?:ister)?s?\b", plain)
    if unit:
        out += ["id", unit[1]]
    if kind:
        out.append(kind[1])
    if span:
        out.append(f"{span[1]}-{span[2] or span[1]}")
    elif count and 0 < int(count[1]):
        out.append(f"0-{int(count[1]) - 1}")
    return " ".join(out)


def regs(host, args, say, stopped):
    """Read registers of a device without a connection. Shows what is there; it never says what a register means."""
    where_, unit, kinds, span, rest = "", None, ("holding", "input"), (0, 79), [a.lower() for a in args]
    while rest:
        a = rest.pop(0)
        if re.fullmatch(r"com\d{1,3}", a):
            where_ = a.upper()
        elif IP.fullmatch(a):
            where_ = a
        elif a == "id" and rest and rest[0].isdigit():
            unit = int(rest.pop(0))
        elif a in kinds:
            kinds = (a,)
        elif re.fullmatch(r"\d{1,5}(-\d{1,5})?", a):
            first, _, last = a.partition("-")
            span = (int(first), int(last or first))
        else:
            raise ValueError("Use: regs COM5 id 1 input 0-79")
    if not (0 <= span[0] <= span[1] <= 65535 and span[1] - span[0] < 1000):
        raise ValueError("Registers: from 0 to 65535, at most 1000 at once, for example 0-79.")
    if unit is not None and not 1 <= unit <= 247:
        raise ValueError("The device ID is 1 to 247.")
    known = host.device if host.device and where_ in ("", host.device[0]) else None
    if known is None and (not where_ or where_.startswith("COM")):
        known = serial(host, where_, say, stopped)                                         # settings not known yet: find them first
        if known is None:
            return
        say("")
    where_, known_unit, baud, parity = known or (where_, 1, None, None)
    unit = unit or known_unit
    shown = failed = 0
    for kind in kinds:
        words, error = {}, ""
        for first in range(span[0], span[1] + 1, 40):
            if stopped():
                return
            try:
                got = host.registers(where_, unit, baud, parity, 3 if kind == "holding" else 4, first, min(40, span[1] + 1 - first))
                words.update(enumerate(got, first))
            except modbus_scan.ModbusError as exc:
                error = str(exc)
                if "exception" not in error:
                    break                                                                  # silent: the other blocks would only wait as well
        if error and not words:
            failed += 1
            say(f"{kind} registers {span[0]}-{span[1]}: {error}")
            if "exception" not in error:
                break
            continue
        rows = []
        for n in sorted(words):
            if not words[n] and not (n + 1 in words and words[n + 1] and (n - span[0]) % 2 == 0):
                continue
            if not words[n] and not _real(words[n], words[n + 1]) and not _real(words[n + 1], words[n]):
                continue
            pair = (words[n], words[n + 1]) if n + 1 in words and (n - span[0]) % 2 == 0 else None
            rows.append((n, words[n], _real(*pair) if pair else "", _real(pair[1], pair[0]) if pair else ""))
        shown += len(words)
        say(f"{where_}, ID {unit}, {kind} registers {min(words)}-{max(words)}: {sum(1 for v in words.values() if v)} of {len(words)} are not 0." + (f" Some did not answer: {error}" if error else ""))
        if rows:
            say(table(rows, (kind, "Number", "32-bit ABCD", "32-bit CDAB")))
            order = order_of(rows)
            if order:
                host.word_order[where_.upper(), unit] = order
                say(f"Word order of decimal numbers (Float32) in this device: {order}{' (low word first)' if order == 'CDAB' else ''}. Seen here: the other order gives no sensible number.")
    if shown:
        host.device = (where_, unit, baud, parity)
        say("These are register numbers as the device sends them. Which one is voltage or kWh is in the maker's register list. To keep and name them: Modbus test > add as tags.")


def order_of(rows):
    """Which word order the decimal numbers have: at least 2 pairs that make sense in one order only, and hardly any in the other. '' when it does not show."""
    high, low = sum(bool(r[2]) and not r[3] for r in rows), sum(bool(r[3]) and not r[2] for r in rows)
    return "CDAB" if low >= 2 and low >= 4 * high else "ABCD" if high >= 2 and high >= 4 * low else ""


def _real(high, low):
    """Two registers as a decimal number, or '' when that gives nothing sensible."""
    v = struct.unpack(">f", struct.pack(">HH", high, low))[0]
    return f"{v:.6g}" if v == v and (v == 0 or 1e-4 < abs(v) < 1e9) and (high or low) else ""


SERIAL_TRIES = [(b, p) for b in (9600, 19200, 38400, 4800, 115200) for p in "NEO"]


def serial(host, port, say, stopped):
    """Find the Modbus RTU device behind a COM port. Reads one register per try; stops at the first settings that answer."""
    found = modbus_scan.list_ports()
    if not port:
        port = next((p for p, text in found if not modbus_scan.is_bluetooth(text)), "")
        if not port:
            raise ValueError("No USB-RS485 adapter found. Plug it in; nothing appears with com: its driver is missing.")
    port = port.upper()
    say(f"{port}: trying {len(SERIAL_TRIES)} usual settings, device IDs 1 to 5, about half a minute. Stop ends it.")
    for baud, parity in SERIAL_TRIES:
        if stopped():
            say("Stopped.")
            return
        got = host.serial(port, baud, parity, range(1, 6), stopped)
        if got:
            host.device = (port, got[0][0], baud, parity)
            got += host.serial(port, baud, parity, range(6, 21), stopped)
            say(f"Found at {baud} baud, parity {modbus_scan.PARITIES[parity]}, 8 data bits, 1 stop bit:")
            say(table([(unit, "answers" if note == "answers" else "answers (register 0 is not there, the link works)") for unit, note in got], ("Device ID", "Answer")))
            say("IDs 1 to 20 were tried. To read it, type: regs")
            return host.device
    say("No device answered. Check: power of the device, A and B (swap them once), its own menu for baud rate, parity and ID (only 1 to 5 were tried). Modbus test > Scan serial tries more.")


def ports(host, ip, wanted, say):
    if not IP.fullmatch(ip):
        conn = find(host, ip)
        ip = conn.interface.get("ip") or ""
        if not ip:
            raise ValueError(f"{conn.name} has no IP address.")
    asked = [int(p) for p in wanted if p.isdigit() and 0 < int(p) < 65536]
    known = {102: "Siemens S7", 502: "Modbus TCP", 4840: "OPC UA", 44818: "EtherNet/IP", **{p: "Mitsubishi MC / SLMP" for p in find_plc.MC_PORTS}, **find_plc.OTHER_PORTS}
    todo = asked or list(known)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        is_open = dict(zip(todo, pool.map(lambda p: host.tcp_open(ip, p), todo)))
    rows = [(p, "open" if is_open[p] else "closed or no answer", known.get(p, "")) for p in todo if asked or is_open[p]]
    say(table(rows, (f"Port of {ip}", "State", "Usual use")) if rows else f"{ip}: none of the {len(todo)} usual PLC ports is open (TCP). Mitsubishi may use UDP: probe {ip}")


def doctor(host, name, say):
    conn = None if IP.fullmatch(name) else find(host, name)
    ip = name if conn is None else conn.interface.get("ip") or conn.interface.get("device_ip") or ""
    if ip:
        hint = netcheck.network_hint(ip, [(a["ip"], a.get("mask", "")) for a in host.laptop()])
        say("Network: " + (hint or "this laptop's address could not be read"))
        say(f"Ping {ip}: " + ("answers" if host.ping(ip) else "no answer (some networks block ping)"))
    if conn is not None:
        say("Link: " + str(host.check(conn)))
    else:
        ports(host, ip, (), say)


def run(line, host, say, stopped=lambda: False):
    """Run one typed line; output goes to say(text). Returns 'clear' / 'report' / 'open:<screen>' / 'next:<what Enter does>' for the screen to act on, else None.
    Never raises for a typing mistake."""
    try:
        words = shlex.split(line, posix=False)
        words = [w.strip('"') for w in words]
        if not words:
            return None
        cmd, args = words[0].lower(), words[1:]
        if cmd == "owner" and [a.lower() for a in args] in (["on"], ["off"]):
            host.owner(args[0].lower() == "on")
            say("The owner's command logic is " + ("on" if host.owner() else "off") + " on this laptop.")
            return None
        known = {u.split()[0] for u, _ in HELP if not u.startswith(("(", "where")) and (host.owner() or not u.startswith("logic "))}
        names = {n.lower() for n in host.connections()}
        exact = cmd in known and line.strip()[-1] != "?" and (cmd != "who" or len(args) == 1 and args[0].isdigit()) and (cmd not in NAMED or bool(args) and (args[0].lower() in names or bool(IP.fullmatch(args[0])))) and (
            cmd != "log" or len(args) < 2 or args[1][0].isdigit()) and (
            cmd != "logic" or not args or len(args) >= 3 and args[0].lower() not in ("is", "test", "how", "what", "why", "analyzer") or args[0].lower() == "back") and (
            cmd not in ("replay", "logbook") or not args or args[0].lower() == "again" or "." in args[0]) and (
            cmd != "serial" or len(args) < 2 and (not args or args[0].lower().startswith("com"))) and (
            cmd not in ("scan", "ip", "com", "wifi", "traffic", "internet", "status", "list", "events", "report", "clear", "help") or not args or cmd == "events" or cmd == "scan" and args[0][0].isdigit())
        if not exact:
            screen = ask.find_screen(line, host.screens()) if len(words) <= 3 and not line.strip().endswith("?") and line.strip().lower() not in names else None
            wish = None if screen and cmd != "open" else meant(line, host)
            if wish and wish != line.strip():
                say("> " + wish)
                return run(wish, host, say, stopped)
            if cmd in ("who", "logic", "scan", "ip", "com", "wifi", "traffic", "serial", "regs", "internet", "status", "list", "report", "clear", "help") and args and not screen or line.strip().endswith("?") and len(words) > 1:
                return reply(line, host, say)
            if cmd == "check" and args and args[0].lower() not in names and not IP.fullmatch(args[0]):           # "check parity": not a connection, but the help may know it
                text, _key = host.answer(line, host.places)
                if "no written answer" not in text:
                    return reply(line, host, say)
            if cmd in ("scan", "ip") and screen:
                return "open:" + screen
            if cmd in NAMED and not args and host.connections():
                raise ValueError("Which one?  " + "   ".join(f"{cmd} {_quoted(n)}" for n in host.connections()))
            if cmd == "ports" and not args:
                raise ValueError("Which address?  For example: ports 192.168.1.50")
        need = {"tags": 1, "ping": 1, "check": 1, "read": 1, "doctor": 1, "ports": 1, "who": 1, "log": 3, "probe": 1, "raw": 1, "open": 1}.get(cmd, 0)
        if len(args) < need:
            raise ValueError("Use: " + next(u for u, _ in HELP if u.split()[0] == cmd))
        if cmd in ("help", "?"):
            say(table([h for h in HELP if host.owner() or not h[0].startswith("logic ")], ("Command", "What it does")))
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
        elif cmd == "scan":
            scan(host, " ".join(args), say, stopped)
        elif cmd == "ip":
            say(table([(a["name"], a.get("kind", ""), a["ip"], a.get("mask", "")) for a in host.laptop()], ("Adapter", "Kind", "IP", "Mask")) if host.laptop() else "No network address found.")
        elif cmd == "com":
            found = modbus_scan.list_ports()
            say(table(found, ("Port", "What it is")) if found else "No COM port. Plug in the USB adapter; nothing appears: its driver is missing.")
        elif cmd == "wifi":
            say(host.wifi())
            say(table([(a["name"], a["ip"], a.get("mask", "")) for a in host.laptop() if a.get("kind") == "Wi-Fi"], ("Adapter", "IP", "Mask")))
        elif cmd == "traffic":
            traffic(host, say, stopped)
        elif cmd == "serial":
            if args and not re.fullmatch(r"com\d{1,3}", args[0], re.I):
                raise ValueError("Use: serial COM5 (com shows the ports)")
            serial(host, args[0] if args else "", say, stopped)
        elif cmd == "replay":
            return replay(host, args, say, stopped) if args else "choose:replay"
        elif cmd == "logic" and host.owner():
            if [a.lower() for a in args] == ["back"]:
                if not host.earlier:
                    raise ValueError("There is no earlier flow to go back to.")
                back, host.earlier = host.earlier, []
                return replay(host, back, say, stopped)
            if host.replayed is None:
                raise ValueError("First choose the flow and a log, so that the answer can be tested. Type: replay")
            return "ai:" + line.strip()[len(words[0]):].strip().strip('"')
        elif cmd == "logbook":
            if not args and host.replayed is None:
                raise ValueError("First run the logic over a log. Type: replay")
            return book(host, args, say) if args else "choose:logbook"
        elif cmd == "regs":
            regs(host, args, say, stopped)
        elif cmd == "internet":
            say("Internet works on this laptop." if any(host.tcp_open(ip, 443) for ip in ("1.1.1.1", "8.8.8.8")) else "No internet on this laptop, or a firewall blocks it. Reading a PLC does not need it.")
        elif cmd == "who":
            if not args[0].isdigit() or not 0 < int(args[0]) < 65536:
                raise ValueError("Use: who PORT, for example: who 1883")
            say(host.port_users(int(args[0])))
        elif cmd == "ports":
            ports(host, args[0], args[1:], say)
        elif cmd == "doctor":
            doctor(host, args[0], say)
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
            if error and "connect" in error.lower() and modbus_scan.list_ports() and not modbus_scan.is_bluetooth(modbus_scan.list_ports()[0][1]):
                say(f"{conn.name} does not answer. For the device on the USB adapter type: read meter")
            say(table([(t["name"], "no value" if values.get(t["name"]) is None else values[t["name"]]) for t in tags], ("Tag", "Value")))
        elif cmd == "log":
            conn = find(host, args[0])
            _tags(conn, ())
            if len(args) < 4:
                args.append(re.sub(r"[^A-Za-z0-9_-]+", "_", conn.name) + time.strftime("-%Y%m%d-%H%M%S.csv"))
            try:
                seconds, every = float(args[1]), float(args[2])
            except ValueError:
                raise ValueError("SECONDS and EVERY are numbers, for example: log press 600 5") from None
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
                found = where.find(" ".join(args), host.places)                            # a button: its screen
                text, key = (where.place_text(found[:1]), found[0].key) if found else host.answer(" ".join(args), host.places)       # "open mqtt": no such screen, but an answer
                if "no written answer" not in text:
                    say(text)
                    return "open:" + key if key and not key.startswith("menu:") else None
                raise ValueError("No screen with that name. Screens: "
                                 + ", ".join(ask.screen_name(k) for k in host.screens() if k not in help_content.HIDDEN_TABS))
            return "open:" + key
        elif len(words) <= 3 and ask.find_screen(line, host.screens()) and not line.strip().endswith("?"):
            return "open:" + ask.find_screen(line, host.screens())
        else:
            return reply(line, host, say)
    except FileExistsError as exc:
        say(f"That file exists already: {exc.filename}. Choose another name.")
    except (ValueError, OSError, modbus_scan.ModbusError) as exc:
        say(str(exc))
    return None
