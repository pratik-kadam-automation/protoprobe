"""connector.py -- the AI connector inside ProtoProbe: answers the questions of the engineer's own AI (connector_tools.py) and writes down each one.

Off until the engineer switches it on; listens on 127.0.0.1 only and wants the key from connector.json (new at every switch-on, removed at switch-off). It only reads.
The PLC program, the Node-RED flow and the capture are read HERE; what goes out is a finding, never the rung, the code or a packet. Addresses, the names of the job and every
word the engineer adds are replaced (Mask) and put back in the next question. The steps the AI notes and what ProtoProbe saw itself are kept apart (steps_text): only the second is proof. What an AI can open on the laptop without this connector is not in our hands: the window says so."""
import contextlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import select
import socket
import threading
import time
import types

import capture
import comm_faults
from diagnostics import no_secrets
import connector_tools as ct
import device_registers
import sample_record
import console
import find_plc
import logic_replay
import modbus_scan
import plc_software
import log_check
import send_check
import problem_report
import project_files as pf
import protoprobe_connector
import software_steps

MAX_TEXT = 30000
SOFTWARE = {  # ending -> (software, what to know). Common knowledge about the endings, not from one document.
    "gx3": ("GX Works3 (MELSEC iQ-R, iQ-F / FX5)", ""), "gxw": ("GX Works2", ""), "gpj": ("GX Developer", "GX Works2 can open GX Developer projects too"),
    "s7p": ("SIMATIC Manager (STEP 7 V5.x)", "needs the whole project folder, not this file alone"), "mwp": ("STEP 7-Micro/WIN (S7-200)", ""), "smart": ("STEP 7-Micro/WIN SMART", ""),
    "acd": ("Studio 5000 Logix Designer / RSLogix 5000", "needs the version the project was made with, or a newer one that converts it"), "rss": ("RSLogix 500", ""), "ccwsln": ("Connected Components Workbench", ""),
    "cxp": ("CX-Programmer", ""), "smc2": ("Sysmac Studio", ""), "stu": ("EcoStruxure Control Expert / Unity Pro", ""), "sta": ("EcoStruxure Control Expert / Unity Pro (archive)", ""),
    "smbp": ("EcoStruxure Machine Expert - Basic", ""), "project": ("CODESYS or a maker's version of it", "needs the maker's device package"), "tsproj": ("TwinCAT 3", ""), "dvp": ("WPLSoft (Delta DVP)", ""),
    "xgwx": ("XG5000 (LS Electric)", "")}


def software_of(name):
    """(software, note) for a project file's name, or None."""
    ext = os.path.splitext(name.lower())[1].lstrip(".") or name.lower().lstrip(".")
    m = re.fullmatch(r"(ap|zap)(\d\d)(?:_(\d))?", ext)
    if m:
        v = f"V{m[2]}" + (f".{m[3]}" if m[3] else "")
        return f"TIA Portal {v}" + (" (archive: Project > Retrieve)" if m[1] == "zap" else ""), (
            "a TIA Portal older than this cannot open it; a newer one makes an upgraded copy that the older one cannot open any more, so work on a copy")
    return SOFTWARE.get(ext)


ASKS = (("password|know.?how|protect|kennwort|security key", "It is protected. Only the machine's owner or maker can give the password. ProtoProbe does not open or go around a protection. "
         "The tags can still come from: an exported tag or comment list, the drawings, or comparing values while the machine changes state."),
        ("version|newer|older|upgrade|convert", "It was made with another version of the software. Install the version it was made with, or a newer one, and work on a copy."),
        ("licen[cs]e|trial|automation license", "The software's licence is missing or ran out on this laptop. That is between the engineer and the maker of the software."),
        ("device|package|hsp|gsd|eds|support package|library|missing", "A device description, support package or library is missing. The software names it: install that package, then open again."),
        ("in use|locked|another user|read.?only|lock file", "The file is open somewhere else, or sits in a read-only place. Close the other program or copy the whole project folder to this laptop."),
        ("damaged|corrupt|cannot be read|invalid|not a valid", "The copy may be incomplete. Copy the whole project folder again, or ask for an archive made by the software itself."))


class Mask:
    """Addresses and names out, and back in."""

    def __init__(self, names=(), hide_ip=True):
        self.names, self.hide_ip, self.back = sorted({n.strip() for n in names if len(n.strip()) >= 2}, key=len, reverse=True), hide_ip, {}

    def _word(self, kind, original):
        for token, was in self.back.items():
            if was.lower() == original.lower() and token.startswith(kind):
                return token
        token = f"{kind}{sum(t.startswith(kind) for t in self.back) + 1}"
        self.back[token] = original
        return token

    def out(self, text):
        for name in self.names:
            text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", lambda _m, n=name: self._word("NAME", n), text, flags=re.I)
        text = re.sub(r"([A-Za-z]:\\Users\\)[^\\\s]+", r"\1user", text)
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "e-mail", text)
        if self.hide_ip:
            text = re.sub(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.]*\d)", lambda m: m[1] if m[1].startswith(("255.", "0.", "127.")) else self._word("IP", m[1]), text)
            text = re.sub(r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}(?![\d.]*\d)", lambda m: self._word("NET", m[0]), text)
            text = re.sub(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b", "(MAC hidden)", text)
        return text

    def into(self, value):
        """A question's argument with the real names back."""
        if isinstance(value, list):
            return [self.into(v) for v in value]
        if isinstance(value, dict):
            return {k: self.into(v) for k, v in value.items()}
        if isinstance(value, str):
            for token in sorted(self.back, key=len, reverse=True):
                value = re.sub(r"(?<![A-Za-z0-9])" + token + r"(?![A-Za-z0-9])", lambda _m, t=token: self.back[t], value)
        return value


READERS = {"check_sent_data", "read_registers", "read_values", "find_serial_device", "diagnose"}          # these ask a device themselves; a recording waits for them


class Work:
    """The tools. host: console.Host. app(): {"capture", "reader", "folder", "devices", "flow", "sent", "log"}: what the screens hold now."""

    def __init__(self, host, app):
        self.host, self.app = host, app
        self.save = None                                                 # save({"mode", "port"/"host", ...}, tags) -> (connection, how many were new); the app gives it
        self.on_screen = lambda run: run()                               # runs something in the app's own thread; the app gives it
        self.allow = lambda question, stopped, **_more: None                      # the window's own question to the engineer: True, False, or None when nobody could be asked
        self.links, self.start, self.slmp = plc_software.start_menu, plc_software.start, find_plc.check_mitsubishi
        self.samples, self.busy = {}, threading.Lock()                   # connection -> its last recording; busy: one reader of the devices at a time
        self.steps, self.seen = [], []                                   # noted by the AI; seen by ProtoProbe itself
        self.history = lambda _kind, _text: None                         # the usage history (usage_log.py)

    def saw(self, text):
        if text not in [t for _w, t in self.seen]:
            self.seen.append((time.strftime("%H:%M"), text))
            self.history("seen", text)

    def steps_text(self):
        """How the setup went, for the log and Report a problem; '' when nothing was noted or seen."""
        if not self.steps and not self.seen:
            return ""
        open_ = [s for i, s in enumerate(self.steps) if s[2] == "stuck" and not any(t[1].lower() == s[1].lower() and t[2] != "stuck" for t in self.steps[i + 1:])]
        out = ["SETUP STEPS", "Seen by ProtoProbe itself:"] + [f"  {w}  {t}" for w, t in self.seen or [("", "nothing yet: no PLC answered and no value was read")]]
        out += ["Noted by the AI (not checked by ProtoProbe):"] + [f"  {w}  {result.upper().replace('_', ' '):<6}  {step}" + (f" | screen: {screen}" if screen else "") + (f" | {'right' if result in ('corrected', 'not_answered') else 'solved by'}: {how}" if how else "") for w, step, result, screen, how in self.steps]
        return "\n".join(out + [f"Still stuck: {'; '.join(s[1] for s in open_)}" if open_ else "Nothing is noted as still stuck."])

    def run(self, tool, args, say, stopped):
        wanted = next(t for t in ct.TOOLS if t["name"] == tool)["inputSchema"]
        for name in args:
            if name not in wanted["properties"]:
                raise ValueError(f"{tool} has no '{name}'. It takes: {', '.join(wanted['properties']) or 'nothing'}")
        args = {k: v for k, v in args.items() if v not in (None, "", [])}
        for name in wanted.get("required", ()):
            if name not in args:
                raise ValueError(f"{tool} needs '{name}'.")
        for name, v in args.items():
            kind = wanted["properties"][name]["type"]
            if not isinstance(v, {"string": str, "integer": int, "array": list}[kind]) or isinstance(v, bool):
                raise ValueError(f"'{name}' must be a {'list' if kind == 'array' else 'whole number' if kind == 'integer' else 'text'}.")
        with self.busy if tool in READERS else contextlib.nullcontext():
            getattr(self, "do_" + tool)(say=say, stopped=stopped, **args)

    # ---- who may be asked ----
    def _near(self, ip):
        """Only plant addresses: private ones, or the laptop's own network."""
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            raise ValueError(f"'{ip}' is not an address.") from None
        own = {find_plc.prefix_of(x["ip"]) for x in self.host.laptop()}
        if a.is_loopback:
            raise ValueError(f"{ip} is this laptop itself (a simulator), not a machine. For a device on a USB-RS485 adapter use find_serial_device, then read_registers.")
        if a.is_multicast or a.is_unspecified or not (a.is_private or find_plc.prefix_of(ip) in own):
            raise ValueError(f"{ip} is not an address of a plant network. The connector does not ask it.")

    def _target(self, target):
        target = target.strip()
        if console.IP.fullmatch(target):
            self._near(target)
            return target
        conn = console.find(self.host, target)
        ip = conn.interface.get("ip") or conn.interface.get("device_ip")
        if ip and console.IP.fullmatch(str(ip)):
            self._near(ip)
        return conn.name

    # ---- the tools ----
    def do_overview(self, say, stopped):
        h, now = self.host, self.app()
        say(console.table([(a["name"], a.get("kind", ""), a["ip"], a.get("mask", "")) for a in h.laptop()], ("Adapter", "Kind", "IP", "Mask")) if h.laptop() else "This laptop has no network address.")
        found = modbus_scan.list_ports()
        say(console.table(found, ("COM port", "What it is")) if found else "No COM port: no USB-RS485 adapter is plugged in.")
        usb = [p for p, what in found if "usb" in what.lower()]
        conns = h.connections()
        say(console.table([(c.name, c.protocol, c.plc_type or "", len(c.tags), c.status) for c in conns.values()], ("Connection", "Protocol", "PLC", "Tags", "Status")) if conns else "No saved connection yet.")
        own = [c.name for c in conns.values() if str(c.interface.get("ip", "")).startswith("127.")]
        if own:
            say(f"Only a simulator on this laptop, not a machine: {', '.join(own)}.")
        r = now["reader"]
        say(f"Project files: {len(r.signals)} signals read" if r else "Project files: none read. The engineer loads them in ProtoProbe > Project files.")
        say(f"Last network scan: {len(now['devices'])} devices" if now["devices"] else "Last network scan: none")
        say("Capture: loaded" if now["capture"] else "Capture: none. The engineer makes one, or opens a Wireshark file, in ProtoProbe > Network tools > Capture traffic.")
        say("Gateway flow: chosen" if now["flow"] else "Gateway flow: none. The engineer chooses it in the AI connector window.")
        if usb:                                                          # last, because an AI that stops at this list tells the engineer that nothing was found
            say(f"NOT FINISHED if the question is what is connected, or for values: this list does not show devices. Call find_serial_device (com_port {usb[0]}) now, then read_registers, and answer after that.")

    def do_help(self, question, say, stopped):
        text, _key = self.host.answer(question, self.host.places)
        own = software_steps.own_connection(question)
        if own:
            say(own)
        say(text)

    def do_find_devices(self, say, stopped, range=""):
        area = range or ", ".join(console._own_networks(self.host))
        if area:
            addresses = find_plc.parse_ranges(area)
            if len(addresses) > 1024:
                raise ValueError("At most 1024 addresses at once.")
            for ip in (addresses[0], addresses[-1], *addresses[::64]):
                self._near(ip)
        console.scan(self.host, area, say, stopped)

    def do_last_scan(self, say, stopped):
        rows = [(d["ip"], d.get("name") or "", d.get("vendor") or "", ", ".join(map(str, d["open_ports"])), "; ".join(dict.fromkeys(s["title"] for s in d["suggestions"] if s.get("protocol")))) for d in self.app()["devices"]]
        say(console.table(rows, ("IP", "Name", "Maker", "Open PLC ports", "Can be")) if rows else "No scan was made yet on the screen Network tools > Devices. find_devices makes one.")

    def do_diagnose(self, target, say, stopped):
        name = self._target(target)

        def told(text):
            if text.startswith("Link: ") and self._worked(text):
                self.saw(f"{name}: the PLC accepted the link")
            say(text)
        console.doctor(self.host, name, told)

    @staticmethod
    def _worked(text):
        return bool(re.search(r"accept(?:ed|s) the link|answered as unit|answered over", text))

    def do_check_ports(self, target, say, stopped, ports=()):
        if len(ports) > 20 or not all(isinstance(p, int) for p in ports):
            raise ValueError("ports: at most 20 port numbers.")
        console.ports(self.host, self._target(target), [str(p) for p in ports], say)

    def do_find_serial_device(self, say, stopped, com_port=""):
        if com_port and not re.fullmatch(r"(?i)com\d{1,3}", com_port):
            raise ValueError("com_port is for example COM5.")
        def told(text):
            m = re.search(r"Found at (\d+) baud", text)
            if m:
                self.saw(f"{com_port or 'Serial adapter'}: a Modbus device answered at {m[1]} baud")
            say(text)
            m = re.search(r"(?m)^(\d+) +answers", text)
            if m:
                say(f"Next: read_registers (where {com_port or 'the COM port above'}, device_id {m[1]}).")
        console.serial(self.host, com_port, told, stopped)

    def do_read_registers(self, where, say, stopped, device_id=None, kind="", first=0, last=None):
        if console.IP.fullmatch(where):
            self._near(where)
        elif not re.fullmatch(r"(?i)com\d{1,3}", where):
            raise ValueError("where is a COM port or an address.")
        if kind and kind not in ("holding", "input"):
            raise ValueError("kind is holding or input.")
        def told(text):
            if re.search(r" of \d+ are not 0", text):
                self.saw(f"{where}: registers read")
            say(text)
        console.regs(self.host, [where, *(["id", str(device_id)] if device_id is not None else []), *([kind] if kind else []), f"{first}-{first + 79 if last is None else last}"], told, stopped)

    def do_list_tags(self, connection, say, stopped):
        conn = console.find(self.host, connection)
        say(console.table([(t["name"], t.get("data_type", ""), conn.latest_values.get(t["name"], "")) for t in console._tags(conn, ())], ("Tag", "Type", "Last value")))

    def do_read_values(self, connection, say, stopped, tags=()):
        conn = console.find(self.host, connection)
        self._target(conn.name)
        if len(tags) > 60:
            raise ValueError("At most 60 tags at once.")
        chosen = console._tags(conn, [str(t) for t in tags])
        values, error = self.host.read(conn, chosen)
        if error:
            say(error)
        good = sum(values.get(t["name"]) is not None for t in chosen)
        if good:
            self.saw(f"{conn.name}: {good} of {len(chosen)} values read")
        say(time.strftime("Read at %H:%M:%S"))
        say(console.table([(t["name"], "no value" if values.get(t["name"]) is None else values[t["name"]]) for t in chosen], ("Tag", "Value")))

    def _reader(self):
        r = self.app()["reader"]
        if r is None:
            raise ValueError("No project files are read. The engineer opens ProtoProbe > Project files, chooses the machine's folder and presses Read selected files.")
        return r

    @staticmethod
    def _why(s):
        """The reasons without the program's own section titles."""
        return "; ".join(dict.fromkeys("the part of the program it is in" if w.startswith("section ") else w for w in s["why"]))

    def do_find_signals(self, say, stopped, words="", purpose="", limit=30):
        roles = {"state": "state", "production": "production", "condition": "predictive"}
        if purpose and purpose not in roles:
            raise ValueError("purpose is state, production or condition.")
        asked, r = [w for w in re.findall(r"\w+", words.lower()) if len(w) > 1], self.app()["reader"]
        rows, limit = [], max(1, min(limit, 100))
        for s in r.sorted() if r else ():
            text = f"{s['address']} {s['name']} {s['comment']}".lower()
            hits = sum(w in text for w in asked)
            if (asked and not hits) or (purpose and s["role"] != roles[purpose]) or (not asked and not s["role"]):
                continue
            rows.append((-hits, -s["score"], (s["address"], s["name"], s["comment"][:80], s["type"], pf.ROLES.get(s["role"], ""), self._why(s))))
        rows.sort(key=lambda x: x[:2])
        saved = [(c.name, t["name"], t.get("data_type", "")) for c in self.host.connections().values() for t in c.tags if asked and any(w in t["name"].lower() for w in asked)]
        if r:
            self.saw(f"Project files read: {len(r.signals)} signals")
            say(f"{len(rows)} signals of the project files fit" + (f", the best {limit}:" if len(rows) > limit else ":"))
        else:
            say("No project files are read (the engineer does that in ProtoProbe > Project files).")
        if rows:
            say(console.table([row for _h, _s, row in rows[:limit]], ("Address", "Name", "Comment", "Type", "Could be", "Because of")))
        if saved:
            say(console.table(saved[:limit], ("Connection", "Saved tag", "Type")))
        say("These are suggestions. Confirm each one on the machine: read it, change the machine's state, read it again.")

    def do_signal_info(self, address, say, stopped):
        r = self._reader()
        key = address.strip().upper().lstrip("%").replace(" ", "")
        s = r.signals.get(key) or next((x for x in r.signals.values() if x["name"].lower() == address.strip().lower()), None)
        if s is None:
            raise ValueError(f"The project files do not name {address}.")
        named = lambda a: a + (f" ({r.signals[a]['name']})" if a in r.signals and r.signals[a]["name"] else "")
        say(f"{s['address']}  {s['name']}".strip() + (f"\nComment: {s['comment']}" if s["comment"] else "") + (f"\nType: {s['type']}" if s["type"] else ""))
        if s["role"]:
            say(f"Could be: {pf.ROLES[s['role']]}, because of {self._why(s)}")
        say(f"The program writes it in {len(s['writes'])} places and reads it in {s['reads']}." if s["writes"] or s["reads"] else "No program that was read uses it.")
        near = sorted({d for w in s["writes"] for d in re.findall(r"\b[A-Z]{1,2}\d{1,5}\b", w["when"].upper())} - {s["address"]})           # only which ones, never how they are joined
        if near:
            say("Signals that take part in switching it: " + ", ".join(named(d) for d in near[:30]) + (" and more" if len(near) > 30 else ""))
        if s["copies"]:
            say("Copied to: " + ", ".join(named(d) for d in s["copies"][:20]))
        if s["pages"]:
            say("In the drawings: " + "; ".join(f"{os.path.basename(rel)} page {page}" for rel, page, _t in s["pages"][:10]))

    def do_capture_findings(self, say, stopped):
        got = self.app()["capture"]
        if not got or not got[0]:
            raise ValueError("No capture is loaded. The engineer makes one or opens a Wireshark file: ProtoProbe > Network tools > Capture traffic.")
        packets, local, plc = got
        say(problem_report.network_text(list(packets), local, plc).split("\nLast messages:")[0])
        if plc:
            answers = {}
            for p in packets:
                if p["src"] == plc:
                    text = capture.annotate(p)[1]
                    if re.search(r"END CODE|ERROR|exception", text):
                        answers[text] = answers.get(text, 0) + 1
            for text, n in sorted(answers.items(), key=lambda kv: -kv[1])[:10]:
                say(f"Error answer of the PLC, {n} times: {text}")

    def do_gateway_check(self, say, stopped):
        path, h = self.app()["flow"], self.host
        if path:
            try:
                with open(path, encoding="utf-8-sig") as f:
                    flow = json.load(f)
            except ValueError:
                raise ValueError("The chosen file is not a Node-RED flow export.") from None
            points = logic_replay.points_of(flow, h.node(), stopped, h.hidden)
            say("The flow is complete: it has CONFIG and CALC, and the code runs.")
            tags = {t["name"]: c.name for c in h.connections().values() for t in c.tags}
            have, left = logic_replay.match_points(points, list(tags))
            say(console.table([(p, have.get(p, "no saved tag with this name"), tags.get(have.get(p), "")) for p in points], ("The logic waits for", "Saved tag", "Connection")) if points else "The logic asks for no point.")
            code = "\n".join(n.get("func", "") for n in flow if n.get("type") == "function")
            for what, rx in (("deployment ID", r"\bDP_\w+"), ("gateway ID", r"\bGW_\w+")):
                n = len(set(re.findall(rx, code)))
                say(f"{what}: " + ("not found" if not n else "one" if n == 1 else f"{n} different ones: check that this is wanted"))
            sw = re.search(r"\bmqtt_on\s*:\s*(true|false)", code)
            if sw:
                say("Sending after a restart: " + ("on" if sw[1] == "true" else "off (mqtt_on is false)"))
            outs = [n for n in flow if n.get("type") == "mqtt out"]
            elsewhere = not outs and any(n.get("type") == "link out" for n in flow)
            say("MQTT outputs: none in this file. Its messages go to another tab (link out) that was not exported with it." if elsewhere else f"MQTT outputs: {len(outs)}" + (f", {sum(bool(n.get('d')) for n in outs)} of them disabled" if any(n.get("d") for n in outs) else ""))
        else:
            say("No gateway flow is chosen. The engineer chooses the exported flow in the AI connector window.")
        if h.replayed is not None:
            say("Last test of the logic on an old log: " + (h.compared or "it ran, not yet compared with a logbook") + (("\n" + h.differences) if h.differences else ""))

    def do_plc_software(self, say, stopped, plc_model="", firmware=""):
        here = plc_software.installed()
        say(console.table([(n, v) for n, v in here.items()], ("PLC software on this laptop", "Version")) if here else "No PLC software of the list is installed on this laptop.")
        if not plc_model:
            return
        need = plc_software.for_plc(plc_model)
        if need is None:
            say(f"{plc_model} is not in ProtoProbe's list. Do not guess. The PLC maker says it on the model's own page or in its manual: look for '{plc_model} programming software version' there, and give the engineer the link. "
                "Is the maker's name missing in the model? Ask again with it.")
            return
        say(console.table([(s, plc_software.have(s, here)) for s in need[0]], (f"Opens {plc_model}", "Here")))
        say("Source: " + plc_software.source_text(need[2]))
        if need[1]:
            say(need[1])
        say("\n".join(plc_software.version_lines(plc_model, firmware, here)) or "The lowest version for this model is not in ProtoProbe's list. The PLC maker's page or manual says it.")
        say("ProtoProbe itself reads the PLC's values without this software. The software is needed for the program, its tag names and the PLC's communication setting.")

    def do_open_software(self, software, say, stopped):
        here = plc_software.installed()
        name = next((n for n in here if n.lower() == software.strip().lower()), None) or next((n for n in reversed(here) if n.lower().startswith(software.strip().lower()) and len(software.strip()) > 3), None)
        if name is None:
            raise ValueError(f"{software} is not PLC software that Windows lists on this laptop. Installed: {', '.join(here) or 'none of the list'}.")
        found = plc_software.shortcut(name, self.links())
        if found is None:
            raise ValueError(f"{name} is installed, but it has no entry in the Start menu. The engineer opens it by hand.")
        answer = self.allow(f"The AI asks to open {found[0]} on this laptop.", stopped)
        if answer is None:
            raise ValueError("The engineer did not answer. ProtoProbe's AI connector window must be open (the AI button at the top right): press Open there, or open the software by hand.")
        if not answer:
            raise ValueError("The engineer said no.")
        self.start(found[1])
        self.saw(f"{found[0]} opened")
        say(f"{found[0]} is starting; large programs take a minute. Then use software_steps.")

    def do_software_steps(self, software, task, say, stopped):
        if task not in software_steps.TASKS:
            raise ValueError("task is " + ", ".join(software_steps.TASKS) + ".")
        if software_steps.find(software, task) is None:
            raise ValueError(f"ProtoProbe has steps for GX Works3 and TIA Portal only, not for {software}. The software's own help or the maker's manual has them: do not make steps up.")
        say(software_steps.text(software, task))

    def do_try_connect(self, target, say, stopped, plc_model=""):
        name = self._target(target)
        ip = name if console.IP.fullmatch(name) else console.find(self.host, name).interface.get("ip")
        if not ip:
            raise ValueError("This connection has no IP address. For a serial device use find_serial_device.")
        which = (("s7", r"s7-? ?\d|siemens|logo"), ("mc", r"fx|\bq\d|\bq series|\bl\d\d|iq-?[rf]|melsec|mitsubishi|\br\d\d"))
        only = next((k for k, rx in which if re.search(rx, plc_model, re.I)), "")
        say(f"Ping {ip}: " + ("answers" if self.host.ping(ip) else "no answer (some networks block ping)"))
        rows, good = [], []

        def attempt(words, protocol, iface):
            if stopped():
                return
            text = str(self.host.check(types.SimpleNamespace(name=ip, protocol=protocol, interface=iface, tags=[], plc_type="")))
            if self._worked(text):
                good.append(words)
            rows.append((words, "YES" if self._worked(text) else "no", text))
        if only in ("", "s7"):
            if self.host.tcp_open(ip, 102):
                slots = (2,) if re.search(r"s7-? ?300", plc_model, re.I) else (1,) if re.search(r"s7-? ?1[25]00", plc_model, re.I) else (1, 2)
                for slot in slots:
                    attempt(f"Siemens S7, port 102, rack 0, slot {slot}", "s7comm", {"ip": ip, "rack": 0, "slot": slot})
            else:
                rows.append(("Siemens S7, port 102", "no", "The port is closed or does not answer"))
        if only in ("", "mc") and not stopped():
            hit = self.slmp(ip)
            words = f"Mitsubishi SLMP, {hit['transport'].upper()} port {hit['port']}" if hit else "Mitsubishi SLMP, the usual ports, TCP and UDP"
            good += [words] if hit else []
            rows.append((words, "YES" if hit else "no", "It answered" + (f", but {hit['text']}" if hit.get("text") else "") if hit else "No answer: wrong port, or the SLMP connection is not set in the PLC"))
        for port, words, protocol, iface in ((502, "Modbus TCP, port 502, unit 1", "modbus_tcp", {"ip": ip, "port": 502, "unit_id": 1}), (4840, "OPC UA, port 4840, no login", "opcua", {"endpoint": f"opc.tcp://{ip}:4840"})):
            if not stopped() and self.host.tcp_open(ip, port):
                attempt(words, protocol, iface)
            elif not only:
                rows.append((words, "no", "The port is closed or does not answer"))
        say(console.table(rows, ("Tried", "Accepted", "Answer")))
        for words in good:
            self.saw(f"{ip} accepted: {words}")
        say("The engineer adds it in ProtoProbe > Connections > Add with these settings: " + good[0] + ". Nothing was saved. Then read one value that can be compared with the HMI." if good else
            "Nothing was accepted. Check with diagnose: same network, cable, port. Then the setting in the PLC (software_steps, allow_reading).")

    def do_note_step(self, step, result, say, stopped, screen_said="", how_solved=""):
        if result not in ("worked", "stuck", "solved", "corrected", "not_answered"):
            raise ValueError("result is worked, stuck, solved, corrected or not_answered.")
        clean = lambda t: re.sub(r"(?i)\b(pass(?:word|wort|code)?|pwd|kennwort|pin|token|key)(\s*(?:is|=|:)\s*)\S+", r"\1\2***", " ".join(t.split()))[:400]
        self.steps.append((time.strftime("%H:%M"), clean(step), result, clean(screen_said), clean(how_solved)))
        del self.steps[:-200]
        self.history("step", " | ".join(t for t in (result, clean(step), clean(screen_said) and "screen: " + clean(screen_said), clean(how_solved) and "solved by: " + clean(how_solved)) if t))
        say("Noted.")
        if result in ("worked", "solved") and not any(re.search("accepted|values read|registers read|answered", t) for _w, t in self.seen):
            say("ProtoProbe itself has not yet seen a PLC answer. When the setup should work, prove it: try_connect or read_values.")
        if screen_said:
            hits = [text for rx, text in ASKS if re.search(rx, screen_said, re.I)]
            codes = comm_faults.find(screen_said)
            say("\n".join(([comm_faults.text_of(codes)] if codes else []) + hits))

    def do_gateway_format(self, say, stopped, connection="", deployment_id="", gateway_id="", machine_id=""):
        conn = console.find(self.host, connection) if connection else None
        tags = [t for t in conn.tags if t.get("register_type")] if conn else []
        if conn and not conn.tags:
            raise ValueError(f"{conn.name} has no tags yet.")
        names = [(t.get("output") or t["name"], t) for t in (conn.tags if conn else ())]
        data = {n: conn.latest_values[t["name"]] for n, t in names if conn.latest_values.get(t["name"]) is not None}
        body = {"deployment_id": deployment_id or "(ask the engineer)", "gateway_id": gateway_id or "(ask the engineer)"}
        if machine_id:
            body["machine_id"] = machine_id
        body["data"] = data if data else {n: "(value)" for n, _t in names} or {"Voltage_L1_N": "(value)", "Total_kWh": "(value)"}
        say("THE MESSAGE. Only these fields:\n" + json.dumps(body, indent=2, ensure_ascii=False))
        say("Rules: data has name and value only, no address, data type or unit. A value is a number, 0 or 1, or a short text. A tag that could not be read is left out: never null or 'error'. No timestamp and no machine_id, unless the engineer says the receiver wants them. "
            "The names must be letter for letter those of the receiver: ask for its list when it is not there." + ("" if data or not conn else " There are no values yet: call read_values first."))
        kind = lambda n, t: t.get("calc") or ("cumulative?" if send_check.TOTAL_NAME.search(n) and not send_check.DELTA_NAME.search(n) and "kw" != n.lower()[-2:] else "instantaneous?")
        if tags:
            say("M300 POINT TABLE (on the gateway, not in the message):\n" + console.table([(n, conn.interface.get("unit_id", 1), {"holding": "03", "input": "04", "coil": "01"}[t["register_type"]], t["address"], TYPES.get(t.get("data_type"), (t.get("data_type", ""), ""))[0],
                                TYPES.get(t.get("data_type"), ("", ""))[1], t.get("unit", ""), kind(n, t)) for n, t in names if t in tags], ("Name", "Slave", "Function", "Address", "Data type", "Word order", "Unit", "Kind")))
            say("Address counts from 0; some screens count from 1 or from 30001/40001. Kind (how the receiver counts it) with a ? is from the name only: the engineer confirms it.")
        elif not conn:
            say("M300 POINT TABLE, one line per tag, apart from the message: Name | Slave | Function (03 holding, 04 input, 01 coil) | Address from 0 | Data type | Word order | Unit | Kind (instantaneous, cumulative, boolean, delta).")

    # ---- what the gateway sent ----
    def do_check_log(self, say, stopped, only=""):
        log = self.app().get("log") or {}
        signals = {n: s for n, s in dict(log.get("signals") or {}).items() if s.t}
        if not signals:
            raise ValueError("No log is open. Ask the engineer to open it: ProtoProbe > Files and logs > Log lab > Open logs (several days at once is fine). Then call this again. Do not search for the file and do not control the window.")
        for line in log_check.lines(signals, log.get("empty") or (), only):
            say(line)
        say("WRONG needs a look at the machine, CHECK can also be right: ask the engineer whether it was switched off. This is the gateway's own log, not what the receiver stored.")
        self.saw("Log checked")

    def do_check_sent_data(self, say, stopped, message="", connection="", deployment_id="", gateway_id=""):
        screen = self.app().get("sent") or {}
        messages, conn = send_check.parse(message) if message else screen.get("messages"), console.find(self.host, connection) if connection else None
        if not messages:
            raise ValueError("No message yet. Ask the engineer to paste one that the gateway really sent, or to open ProtoProbe > Files and logs > Check sent data, press Listen to MQTT (or open a log) and Check. Then call this again.")
        say("Message: " + ("as given" if message else "the one last checked on ProtoProbe's screen") + f" ({len(messages)})")
        expected, against = screen.get("expected"), "the pack or tag list chosen on the screen Check sent data"
        if not expected and conn and conn.tags:
            expected = {"ids": {}, "tags": {(t.get("output") or t["name"]): {"type": send_check.TYPES.get(str(t.get("calc") or "").lower(), ""), "unit": t.get("unit") or "", "min": None, "max": None} for t in conn.tags}}
            against = f"the saved tags of {conn.name}"
        given = {k: v.strip() for k, v in (("deployment_id", deployment_id), ("gateway_id", gateway_id)) if v.strip()}
        ids = {**(expected["ids"] if expected else {}), **given}
        latest = {n: v for m in messages for n, (v, _t, _u) in send_check.values_of(m).items()}
        plc = {}
        if conn:
            self._target(conn.name)
            kinds = {n: w.get("type") for n, w in (expected or {"tags": {}})["tags"].items()}
            chosen = [t for t in conn.tags if (t.get("output") or t["name"]) in latest and kinds.get(t.get("output") or t["name"]) != "delta"][:60]
            values, error = self.host.read(conn, chosen) if chosen else ({}, "")
            plc = {(t.get("output") or t["name"]): values[t["name"]] for t in chosen if values.get(t["name"]) is not None}
            say(f"Device: {len(plc)} of {len(chosen)} tags of this message read now at {time.strftime('%H:%M:%S')}." + (f" {error}" if error else ""))
        found = send_check.check(messages, {"ids": ids, "tags": expected["tags"]} if expected else None, plc)
        if not expected and ids:
            found += list(send_check._check_ids(messages, {"ids": ids}))
        shape = [(k, sum(k in m.body for m in messages)) for k in dict.fromkeys(k for m in messages for k in m.body) if k not in send_check.IDS + ("data",)]
        if shape:
            found.append(send_check.Finding("check", "form", "Fields outside the standard form: " + ", ".join(k for k, _n in shape[:12]) + ".", "The standard has deployment_id, gateway_id and data {name: value} only. Right only when this receiver asks for them."))
        if any(not isinstance(m.body.get("data"), dict) for m in messages):
            found.append(send_check.Finding("check", "form", "There is no data {name: value} in it.", "Right only when this receiver asks for another form. gateway_format shows the standard."))
        elif any(isinstance(v, dict) for m in messages for v in m.body["data"].values()):
            found.append(send_check.Finding("check", "form", "data holds more than name and value (an object for each tag).", "In the standard the type, unit and address are not in the message."))
        found.sort(key=lambda f: ("wrong", "check", "ok").index(f.level))
        known = message + deployment_id + gateway_id                       # an ID the AI did not give itself stays here: it can hold the client's name
        hide = sorted({str(x) for k in send_check.IDS for x in [*(m.body.get(k) for m in messages), *([ids[k]] if isinstance(ids.get(k), str) else ids.get(k) or [])] if x and str(x) not in known}, key=len, reverse=True)

        def shown(text):
            for one in hide:
                text = text.replace(one, "(ID hidden)")
            return text
        say("Compared with: " + (against if expected else "the general rules only: give a connection, or the engineer chooses the pack or the receiver's tag list on that screen") + (", and the IDs given" if given else ""))
        lines = send_check.grouped(found)
        for label, some in lines[:80]:
            f = some[0]
            if len(some) > 1:
                say(f"{f.level.upper()}  {label}: " + ("nothing to do" if f.level == "ok" else shown(f.text) + (f" -> {shown(f.fix)}" if f.fix else "") + " Tags: " + ", ".join(x.tag for x in some[:60]) + (" ..." if len(some) > 60 else "")))
                continue
            say(f"{f.level.upper()}  {f.tag}: {shown(f.text) if f.tag in send_check.IDS else f.text}" + (f" -> {shown(f.fix) if f.tag in send_check.IDS else f.fix}" if f.fix else ""))
        if len(lines) > 80:
            say(f"... and {len(lines) - 80} more on the screen.")
        n = {level: len({f.tag for f in found if f.level == level}) for level in ("wrong", "check", "ok")}
        say(f"{n['wrong']} wrong, {n['check']} to check, {n['ok']} fine. CHECK can also be right: ask the engineer. This is what left the gateway, not what the receiver did with it.")
        self.saw(f"Sent data checked: {n['wrong']} wrong, {n['check']} to check, {n['ok']} fine")

    # ---- a sample of the values ----
    def record(self, conn, tags, minutes=sample_record.MINUTES):
        now = self.samples.get(conn.name)
        if now and now.running:
            raise ValueError(f"{conn.name} is being recorded already, {now.left()} seconds to go. Call sample_result then.")
        others = [s.name for s in self.samples.values() if s.running]
        if others:
            raise ValueError(f"{others[0]} is being recorded now. One at a time.")
        self.samples[conn.name] = s = sample_record.Sample(self.host, conn, tags, minutes, self.busy)
        return s

    def stop_samples(self):
        for s in self.samples.values():
            s.stop()

    def do_record_sample(self, connection, say, stopped, minutes=sample_record.MINUTES):
        conn = console.find(self.host, connection)
        self._target(conn.name)
        if not 1 <= minutes <= 60:
            raise ValueError("minutes is 1 to 60.")
        if not conn.tags or len(conn.tags) > 200:
            raise ValueError(f"{conn.name} has {len(conn.tags)} tags. A recording takes 1 to 200.")
        s = self.record(conn, conn.tags, minutes)
        say(f"Recording {len(s.tags)} tags of {conn.name} every {s.every} seconds for {minutes} minutes. ProtoProbe and the AI connector must stay on. Then call sample_result.")

    def do_sample_result(self, connection, say, stopped):
        conn = console.find(self.host, connection)
        s = self.samples.get(conn.name)
        if s is None:
            raise ValueError(f"Nothing was recorded for {conn.name} since ProtoProbe was started. record_sample does it.")
        rows, seconds, tags = sample_record.summary(s.path)
        if not rows:
            raise ValueError(f"No reading yet.{' ' + s.error if s.error else ''}")
        say(f"{rows} readings over {seconds // 60} min {seconds % 60} s." + (f" Still recording, {s.left()} seconds to go." if s.running else ""))
        say(console.table(tags, ("Tag", "Readings", "Missing", "Lowest", "Highest", "Last", "What it did")))
        if s.error:
            say(f"First problem: {s.error}")
        say("A short sample shows how a tag behaves, not that the register or the scaling is right: compare one value with the device's display.")
        if not s.running and any(t[1] for t in tags):
            self.saw(f"{conn.name}: sample of {rows} readings recorded")

    def do_known_registers(self, model, say, stopped):
        d = device_registers.find(model)
        if d is None:
            raise ValueError(f"ProtoProbe has no register list for {model}. It has: {', '.join(x.name for x in device_registers.DEVICES)}. Ask the engineer for the manual's page with the registers; say that it is not checked by ProtoProbe.")
        say(f"{d.name}: {d.register} registers, {d.data_type} ({2 if '32' in d.data_type else 1} register{'s' if '32' in d.data_type else ''} each), word order {d.word_order + ', ' if d.word_order else ''}{d.order_note}.\n" + console.table([(a, what, "as set in the device" if u is None else u, kind) for a, (what, u, kind) in d.rows.items()], ("Address", "What it is", "Unit", "Kind")))
        say(f"Address counts from 0. Source: {d.source}")
        say("When the engineer has named this model: after reading, call save_tags yourself with the values you show. Registers of this list need no question" + ("." if d.word_order or "32" not in d.data_type else ", once read_registers has shown the word order."))

    def do_save_tags(self, where, device_id, model, source, tags, say, stopped):
        if self.save is None:
            raise ValueError("Saving is not possible here.")
        where = where.strip().upper()
        if not 1 <= device_id <= 247:
            raise ValueError("The device ID is 1 to 247.")
        if console.IP.fullmatch(where):
            self._near(where)
            p = {"mode": 0, "host": where, "port": 502, "unit": device_id}
        elif re.fullmatch(r"COM\d{1,3}", where):
            known = self.host.device
            if not known or known[0] != where or known[1] != device_id:
                raise ValueError("ProtoProbe has not read this device yet, so it does not know the baud rate. Call find_serial_device, then save_tags again.")
            p = {"mode": 1, "port": where, "unit": device_id, "baud": known[2], "parity": known[3], "stopbits": 1, "bytesize": 8}
        else:
            raise ValueError("where is a COM port or an address.")
        if len(tags) > 60:
            raise ValueError("At most 60 tags at once.")
        made, seen, proven, known = [], set(), self.host.word_order.get((where, device_id), ""), device_registers.find(model) or device_registers.find(source)
        proven = proven or (known.word_order if known else "")
        for t in tags:
            if not isinstance(t, dict) or set(t) - set(ct.TAG["properties"]) or set(ct.TAG["required"]) - set(t):
                raise ValueError("Each tag has name, register, address, data_type, and if known word_order, unit, kind.")
            name, register, address, fmt, order, unit = t["name"], t["register"], t["address"], t["data_type"], t.get("word_order") or "ABCD", t.get("unit") or ""
            if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,59}", name) or name.lower() in seen:
                raise ValueError(f"The name {str(name)[:60]!r} must be new and have only letters, digits and _.")
            if register not in ("holding", "input", "coil") or isinstance(address, bool) or not isinstance(address, int) or not 0 <= address <= 65535:
                raise ValueError(f"{name}: register is holding, input or coil, and address 0 to 65535. An address such as 30001 or 40001 counts from 1: give 0.")
            if known and known.data_type == "int32" and fmt == "int32":
                raise ValueError(f"{name}: this device sends whole numbers of 32 bits with the low word first, and ProtoProbe cannot save that yet. Nothing was saved. Give the engineer the line for the gateway's table instead.")
            if fmt == "float32" and proven and order != proven or fmt == "float32" and not t.get("word_order"):
                raise ValueError(f"{name}: word_order must be {proven}: ProtoProbe knows it for this device. Nothing was saved." if proven else
                                 f"{name}: word_order is missing. read_registers shows it when the device has values; if not, take it from the manual or ask the engineer. Do not guess.")
            if (fmt, order) not in SAVED or not isinstance(unit, str) or len(unit) > 12 or t.get("kind") not in (None, "", *ct.TAG["properties"]["kind"]["enum"]):
                raise ValueError(f"{name}: data_type is float32 (ABCD or CDAB), int16, uint16, int32 or uint32 (ABCD); unit is short; kind is one of the list.")
            why = device_registers.wrong(known, register, address, fmt, unit) if known else ""
            if why:
                raise ValueError(f"{name}: {why}. Nothing was saved. The list is in known_registers.")
            if known:
                unit, t = unit if known.rows[address][1] is None else known.rows[address][1], {**t, "kind": known.rows[address][2]}
            seen.add(name.lower())
            made.append({"name": name, "register_type": register, "address": address, "data_type": "uint16" if register == "coil" else SAVED[fmt, order], "output": name, **({"unit": unit} if unit else {}), **({"calc": t["kind"]} if t.get("kind") else {})})
        if not made:
            raise ValueError("No tag was given.")
        checked = known and (proven or not any(t["data_type"].startswith("float") for t in made))
        there = {(t.get("register_type"), t.get("address")): (c.name, t["name"]) for c in self.host.connections().values() if str(c.interface.get("port") if p["mode"] else c.interface.get("ip")) == where
                 and str(c.interface.get("unit_id", 1)) == str(device_id) for t in c.tags} if checked else {}
        again = [(t["name"], *there[t["register_type"], t["address"]]) for t in made if (t["register_type"], t["address"]) in there]
        if again:
            say("Saved already, left as it is: " + "; ".join(f"address {t['address']} is {there[t['register_type'], t['address']][1]}" for t in made if (t["register_type"], t["address"]) in there) + ". For another name the engineer renames it in ProtoProbe > Connections.")
            made = [t for t in made if (t["register_type"], t["address"]) not in there]
            if not made:
                say(f"Nothing new to save. Connection: {again[0][1]}. Next: read_values, then gateway_format.")
                return
        box = []
        if checked:                                                      # every register is the maker's: nothing for the engineer to decide, and nothing changes in the device
            self.on_screen(lambda: box.append(self.save(p, made)))
            answer = True
        else:
            answer = self.allow(f"The AI asks to save {len(made)} tags of {where}, ID {device_id} ({'the word order is not proven yet' if known else 'registers from: ' + source.strip()[:80] + ', NOT checked by ProtoProbe'}): {', '.join(t['name'] for t in made[:8])}{' ...' if len(made) > 8 else ''}. Save also records their values for {sample_record.MINUTES} minutes into a file on this laptop.", stopped, yes="Save", run=lambda: box.append(self.save(p, made)))
        if answer is None:
            raise ValueError("The engineer did not answer. ProtoProbe's AI connector window must be open (the AI button at the top right): press Save there. Nothing was saved.")
        if not answer or not box:
            raise ValueError("The engineer said no. Nothing was saved." if not answer else "ProtoProbe could not save them.")
        name, new = box[0]
        self.saw(f"{name}: {new} tags saved (registers from: {source.strip()[:80]})")
        if known:
            say(console.table([(t["name"], t["address"], known.rows[t["address"]][0], t.get("unit", "")) for t in made], ("Tag", "Address", "In the maker's list", "Unit")))
        conn, names = self.host.connections().get(name), {t["name"] for t in made}
        if conn is not None:
            try:
                self.record(conn, [t for t in conn.tags if t["name"] in names])
                say(f"Their values are now recorded for {sample_record.MINUTES} minutes. Call sample_result after that.")
            except Exception as exc:                                     # the tags are saved all the same
                say(f"Their values are not recorded: {exc}")
        if checked:
            say(f"Saved without a question, because all registers are in the maker's list for {known.name}. If the label says another model, tell the engineer to delete this connection.")
        say(f"Saved: {new} new tags on the connection {name}." + (f" {len(made) - new} were there already under that name and were left as they are." if new < len(made) else "") + (" Word order: known for this device." if proven else " The word order is NOT proven: compare one value that is not 0 with the display." if any(t["data_type"].startswith("float") for t in made) else "") + f" Next: read_values (connection {name}), compare with the device's display, then gateway_format.")

    def do_program_file_help(self, say, stopped, file_name="", message=""):
        names = [file_name] if file_name else []
        if not names and self.app()["folder"]:
            for base, dirs, files in os.walk(self.app()["folder"]):
                dirs[:] = [d for d in dirs if d.lower() not in pf.SKIP_FOLDERS]
                names += [f for f in files if software_of(f) and "." in f]
                if len(names) > 30 or stopped():
                    break
        if not names and not message:
            raise ValueError("No project file found in the chosen folder. Give the file's name or the message on the screen.")
        here = plc_software.installed() if names else {}
        rows = [(n, known[0], plc_software.have_file(n, here) or "look in the start menu", known[1]) if known else (n, "not known here", "", "ask the machine's maker which software made it") for n in names[:30] for known in [software_of(n)]]
        if rows:
            say(console.table(rows, ("File", "Opens with", "On this laptop", "To know")))
        if message:
            hits = [text for rx, text in ASKS if re.search(rx, message, re.I)]
            codes = comm_faults.find(message)
            if codes:
                say(comm_faults.text_of(codes))
            say("\n".join(hits) if hits else "" if codes else "This message is not in ProtoProbe's list. The software's own help explains it.")
        say("ProtoProbe reads exports, not these files: GX Works program and comments as CSV, tag lists as CSV or Excel, the STEP 7 symbol table, PDF drawings. Load them in Project files.")


SAVED = {("float32", "ABCD"): "float32_be", ("float32", "CDAB"): "float32_le", ("int16", "ABCD"): "int16", ("uint16", "ABCD"): "uint16", ("int16", "CDAB"): "int16", ("uint16", "CDAB"): "uint16",
         ("int32", "ABCD"): "int32", ("uint32", "ABCD"): "uint32"}            # what a connection can read
TYPES = {"float32_be": ("Float32", "ABCD"), "float32_le": ("Float32", "CDAB"), "int32": ("Int32", "ABCD"), "uint32": ("UInt32", "ABCD"), "int16": ("Int16", ""), "uint16": ("UInt16", "")}
QUICK = {"help", "plc_software", "software_steps", "note_step", "gateway_format", "known_registers"}            # written answers of the laptop, no traffic: allowed while another question waits


FROM_PROGRAM = {"find_signals", "signal_info", "program_file_help"}          # their answers stay out of the usage history


class Connector:
    """The listener. on_event(kind, text) is called from its threads: 'ask', 'answer', 'failed'."""

    def __init__(self, work, key_path, log_folder, on_event=lambda *_a: None, clock=time.time):
        self.work, self.key_path, self.log_folder, self.on_event = work, key_path, log_folder, on_event
        self.sock, self.key, self.log_path, self.mask, self.count = None, "", "", Mask(), 0
        self.turn, self.cancel = threading.Lock(), threading.Event()

    @property
    def on(self):
        return self.sock is not None

    def start(self, mask):
        if self.on:
            return
        self.mask, self.count = mask, 0
        self.work.steps, self.work.seen = [], []
        os.makedirs(self.log_folder, exist_ok=True)
        self.log_path = os.path.join(self.log_folder, time.strftime("AI %Y-%m-%d %H%M%S.txt"))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(8)
        sock.settimeout(0.5)                                             # so that the listener sees a switch-off on every system
        self.key = secrets.token_hex(24)
        self._write(f"AI connector on, {time.strftime('%d %b %Y %H:%M:%S')}. Below is exactly what was asked and what went out.\n")
        os.makedirs(os.path.dirname(self.key_path), exist_ok=True)
        with open(os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({"port": sock.getsockname()[1], "key": self.key}, f)
        self.sock = sock
        threading.Thread(target=self._listen, args=(sock,), daemon=True).start()

    def stop(self):
        sock, self.sock = self.sock, None
        if sock is None:
            return
        self.cancel.set()
        self.work.stop_samples()
        sock.close()
        try:
            os.remove(self.key_path)
        except OSError:
            pass
        if self.work.steps_text():
            self._write("\n" + self.work.steps_text())
        self._write(f"\nAI connector off, {time.strftime('%H:%M:%S')}. {self.count} questions.\n")

    def stop_question(self):
        self.cancel.set()

    def _write(self, text):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(text + "\n")

    def _listen(self, sock):
        while self.sock is sock:
            try:
                c, _a = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c, sock), daemon=True).start()

    def _serve(self, c, sock):
        with c:
            try:
                c.settimeout(5)
                data = b""
                while not data.endswith(b"\n"):
                    part = c.recv(65536)
                    if not part or len(data) > 200000:
                        return
                    data += part
                q = json.loads(data)
                if not isinstance(q, dict) or not hmac.compare_digest(str(q.get("key", "")).encode(), self.key.encode()) or q.get("tool") not in ct.NAMES or not isinstance(q.get("args"), dict):
                    return
                text, failed = self.answer(q["tool"], q["args"], str(q.get("client", ""))[:60], lambda: self.sock is not sock or self._gone(c))
                if self.sock is sock:
                    c.sendall((json.dumps({"text": text, "failed": failed}) + "\n").encode())
            except (OSError, ValueError):
                return

    @staticmethod
    def _gone(c):
        """The AI application gave up: the socket is closed on its side."""
        try:
            return bool(select.select([c], [], [], 0)[0]) and not c.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def answer(self, tool, args, client="", gone=lambda: False):
        """(text that goes out, failed). One question at a time: two searches at once would disturb each other and the plant."""
        mine = self.turn.acquire(blocking=False)
        if not mine and tool not in QUICK:
            return "ProtoProbe is still busy with the question before. Wait for its answer.", True
        try:
            if mine:
                self.cancel.clear()
            self.count += 1
            shown = tool + (" " + json.dumps(no_secrets(args), ensure_ascii=False) if args else "")
            self.on_event("ask", shown)
            self.work.history("ask", shown)
            self._write(f"[{time.strftime('%H:%M:%S')}] {client or 'AI'} asks: {shown}")
            out, failed, t0 = [], False, time.time()
            stopped = lambda: (mine and self.cancel.is_set()) or gone()
            try:
                self.work.run(tool, {k: self.mask.into(v) for k, v in args.items()}, lambda t: out.append(str(t)), stopped)
            except (ValueError, OSError, modbus_scan.ModbusError) as exc:
                out.append(str(exc))
                failed = True
            except Exception as exc:                                     # a fault of ours: said, never a silent wait on the other side
                out.append(f"ProtoProbe had an error in {tool}: {type(exc).__name__}")
                failed = True
            if mine and self.cancel.is_set():
                out.append("The engineer stopped this question.")
                failed = True
            text = self.mask.out("\n\n".join(t for t in out if t)) or "Nothing to say."
            if len(text) > MAX_TEXT:
                text = text[:MAX_TEXT] + "\n(cut: ask for less at once)"
            self._write(text + f"\n({time.time() - t0:.1f} s{', failed' if failed else ''})\n")
            self.on_event("failed" if failed else "answer", text)
            self.work.history("failed" if failed else "answer", f"{tool}: " + ("(found in the PLC program: not kept here)" if tool in FROM_PROGRAM and not failed else text))
            return text, failed
        finally:
            if mine:
                self.turn.release()


def setup_text(frozen_exe="", python="", script="", kind="json"):
    """The lines for the AI application's settings. json: Claude Desktop and Gemini CLI. toml: ChatGPT desktop (its config.toml)."""
    entry = {"command": frozen_exe} if frozen_exe else {"command": python, "args": ["-B", script]}
    if kind == "toml":
        return "[mcp_servers.protoprobe]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in entry.items())      # a JSON text or list is valid TOML here
    return json.dumps({"mcpServers": {"protoprobe": entry}}, indent=2)


KEY_FILE = protoprobe_connector.key_file
