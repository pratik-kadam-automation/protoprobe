"""Ask / commands, Report a problem and the PLC guide. Fakes and made-up data only: no network, no real machine."""
import csv
import gc
import os
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import ask  # noqa: E402
import capture  # noqa: E402
import console  # noqa: E402
import help_content  # noqa: E402
import comm_faults  # noqa: E402
import plc_guide  # noqa: E402
import problem_report  # noqa: E402
import where  # noqa: E402


def conn(name="Press line", tags=("Count", "Run")):
    return types.SimpleNamespace(name=name, protocol="modbus_tcp", interface={"ip": "192.168.1.50", "port": 502}, plc_type=None, enabled=True, thread=None, status="idle",
                                 latest_values={}, tags=[{"name": t, "data_type": "int16"} for t in tags])


def host(folder="", **over):
    c = conn()
    base = dict(version="1.0", connections=lambda: {c.name: c}, read=lambda c, tags: ({t["name"]: 5 for t in tags}, None), check=lambda c: "answered", ping=lambda ip: ip == "192.168.1.50",
                plcread=lambda args, say: say("plcread " + " ".join(args)), events=lambda: ["a", "b", "c"], address=lambda c: "192.168.1.50:502", folder=lambda: folder, answer=ask.answer,
                screens=lambda: list(help_content.SCREENS))
    base.update(over)
    return console.Host(**base)


def run(line, h=None, **kw):
    out = []
    act = console.run(line, h or host(), out.append, **kw)
    return act, "\n".join(out)


class Commands(unittest.TestCase):
    def test_every_command_in_help_is_known(self):
        text = run("help")[1]
        for use, _what in console.HELP:
            (self.assertNotIn if use.startswith("logic ") else self.assertIn)(use, text)          # logic is the owner's: hidden here

    def test_status_list_tags_ping_check_events(self):
        self.assertIn("connections: 1", run("status")[1])
        self.assertIn("Press line", run("list")[1])
        self.assertIn("Count", run('tags "press line"')[1])
        self.assertIn("answers", run("ping 192.168.1.50")[1])
        self.assertIn("no answer", run("ping 192.168.1.70")[1])
        self.assertIn("answered", run('check "Press line"')[1])
        self.assertEqual(run("events 2")[1], "b\nc")

    def test_read_shows_values_and_a_missing_one_as_no_value(self):
        h = host(read=lambda c, tags: ({"Count": 7, "Run": None}, "Run: refused"))
        text = run('read "Press line"', h)[1]
        self.assertIn("7", text)
        self.assertIn("no value", text)
        self.assertIn("refused", text)
        self.assertNotIn("Run", run('read "Press line" count')[1])

    def test_mistakes_are_words_not_errors(self):
        self.assertIn("No connection called", run("read nothing")[1])
        self.assertIn("Use: log NAME", run("log x")[1])
        self.assertIn("No tag called", run('read "Press line" zzz')[1])
        self.assertEqual(run("   "), (None, ""))
        self.assertIn("quotation", run('read "Press')[1].lower())

    def test_actions_for_the_screen(self):
        self.assertEqual(run("clear")[0], "clear")
        self.assertEqual(run("report")[0], "report")
        self.assertEqual(run("open live values")[0], "open:live_values")
        self.assertIn("Screens:", run("open nowhere")[1])
        for typed, key in (("open Test lab", "lab"), ("open publish", "output"), ("open modbus", "modbus_test"), ("open conections", "connections"), ("connections", "connections"), ("live values", "live_values")):
            self.assertEqual(run(typed)[0], "open:" + key, typed)
        for typed in ("open mqtt", "open mqtt connections", "pratic mqtt", "mqtt"):           # from a real report: was a list of internal names, or Node-RED
            act, said = run(typed)
            self.assertEqual(act, ("open:" if typed.startswith("open") else "next:open:") + "lab", typed)
            self.assertTrue(said.startswith("MQTT"), (typed, said[:50]))

    def two(self, **over):
        over.setdefault("folder", tempfile.mkdtemp())
        press, oven = conn("Press line", ("Count", "Line speed", "Speed")), conn("oven2", ("Temp",))
        oven.protocol, oven.interface = "s7comm", {"ip": "192.168.1.70"}
        h = host(connections=lambda: {c.name: c for c in (press, oven)}, **over)
        h.scan = lambda addresses, say, stopped: {"skipped": 0, "devices": [{"ip": addresses[0], "name": "", "vendor": "Acme", "open_ports": [502], "suggestions": [{"title": "Modbus TCP (port 502 is open)", "protocol": "modbus_tcp"}]}]}
        h.tcp_open = lambda ip, port: port == 502
        h.laptop = lambda: [{"name": "Ethernet", "kind": "Ethernet", "ip": "192.168.1.70", "mask": "255.255.255.0"}, {"name": "TAP", "kind": "VPN", "ip": "10.0.0.1", "mask": "255.255.255.0"}]
        return h

    def test_plain_words_become_the_command(self):
        h = self.two()
        for said, want in (
                ("read all tags of press line", 'read "Press line"'), ("show me oven2 values", "read oven2"), ("press line", 'read "Press line"'), ("read press line count", 'read "Press line" Count'),
                ("what is the temp now?", "read oven2 Temp"), ("show line speed", 'read "Press line" "Line speed"'), ("read DB1.DBW4 from oven2", "read oven2 DB1.DBW4"), ("read 40003 of press line", 'read "Press line" 40003'),
                ("is press line connected?", 'check "Press line"'), ("test oven2", "check oven2"), ("is oven2 online", "ping oven2"), ("why is press line not connecting?", 'doctor "Press line"'),
                ("oven2 is not answering", "doctor oven2"), ("192.168.1.50 problem", "doctor 192.168.1.50"), ("192.168.1.50", "ping 192.168.1.50"), ("is 192.168.1.50 alive", "ping 192.168.1.50"),
                ("is port 502 open on 192.168.1.50", "ports 192.168.1.50 502"), ("scan ports of 192.168.1.50", "ports 192.168.1.50"), ("scan my network", "scan"), ("find plc", "scan"), ("search devices on network", "scan"),
                ("find plc in 192.168.1.1-100", "scan 192.168.1.1-100"), ("scan network 192.168.1", "scan 192.168.1"), ("what is my ip?", "ip"), ("show laptop ip address", "ip"),
                ("log press line for 10 minutes every 5 sec", 'log "Press line" 600 5'), ("record oven2 for 1 hour", "log oven2 3600 5"), ("list tags of oven2", "tags oven2"),
                ("log oven2 for 5 min", "log oven2 300 5"), ("status of oven2", "check oven2"), ("show status", "status"), ("plc list", "list"), ("show my connections", "list"), ("send report", "report"), ("which com port is my usb converter", "com"), ("show com ports", "com"), ("com port", "com"), ("who is using port 1883", "who 1883"), ("which wifi am i connected", "wifi"), ("wifi name", "wifi"), ("am i connected to internet", "internet"), ("is internet working", "internet"), ("is port 502 free?", "who 502"), ("which application is blocking port 1880", "who 1880"), ("1883 port busy", "who 1883"), ("temp", "read oven2 Temp"),
                ("can you read press line", 'read "Press line"'), ("show all values", "read"), ("is the plc connected", "check")):
            self.assertEqual(console.meant(said, h), want, said)

    def test_a_question_or_a_change_is_never_turned_into_a_command(self):
        h = self.two()
        for said in ("how do I read press line", "write count 5", "set count to 5 on press line", "stop press line", "where is capture traffic", "how to scan network", "how to find plc ip", "delete oven2", "log press line", "read values", "restart plc", "start oven2",
                     "find tags", "how do I change my ip", "what is modbus", "i dont know the plc ip", "read fast machine", "oee formula", "connect fx5u", "scan results", "find by value", "which port does s7 use", "who won the match", "what is port 502 used for"):
            self.assertIsNone(console.meant(said, h), said)

    def test_it_runs_instead_of_pointing(self):
        h = self.two()
        act, said = run("why is press line not connecting", h)
        self.assertIsNone(act)
        for part in ('> doctor "Press line"', "Network: This PC (192.168.1.70", "Ping 192.168.1.50: answers", "Link: answered"):
            self.assertIn(part, said)
        act, said = run("scan my network", h)
        self.assertIn("192.168.1.1-254" if "192.168.1.1-254" in said else "Searching 192.168.1 (254 addresses)", said)          # the VPN's network is left alone
        self.assertIn("Modbus TCP", said)
        self.assertIn("open", run("ports 192.168.1.50", h)[1])
        self.assertIn("closed", run("ports oven2 102", h)[1])
        self.assertIn("Ethernet", run("ip", h)[1])
        self.assertIn("Which one?", run("read", h)[1])
        self.assertIn("Which one?", run("read all", h)[1])
        self.assertIn("Which one?", run("is the plc connected", h)[1])
        self.assertIn("> log oven2 300 5", run("log oven2 for 5 min", h, stopped=lambda: True)[1])
        self.assertNotIn("open ", " ".join(ask.answer("how do I connect an FX5U")[0].lower().splitlines()[-1:]))

    def test_an_answer_carries_on_with_enter(self):
        act, said = run("i dont know ip of plc")
        self.assertEqual((act, said.splitlines()[-1]), ("next:scan", "Press Enter to run:  scan"))
        self.assertEqual(run("how do I log to csv")[0], "next:open:log_lab")
        self.assertEqual(run("plc not answering")[0], 'next:doctor "Press line"')
        self.assertEqual(run("who won the cricket match")[0], None)
        h = host()
        h.places = [where.Place("Capture traffic", "network"), where.Place("About ProtoProbe", "menu:Help")]
        self.assertEqual(run("open capture traffic", h)[0], "open:network")
        self.assertIsNone(run("open about", h)[0])

    def test_read_an_address_without_a_tag(self):
        asked = []
        c = conn("fx", ())
        c.protocol = "mc_protocol_3e"
        h = host(connections=lambda: {"fx": c}, read=lambda c, tags: asked.extend(tags) or ({t["name"]: 1 for t in tags}, None))
        run("read fx D100 X20", h)
        self.assertEqual([(t["device_code"], t["device_number"], t["data_type"]) for t in asked], [("D", 100, "int16"), ("X", "20", "bit")])
        self.assertIn("No tag or address called DB1.DBW4", run("read fx D100 DB1.DBW4", h)[1])
        self.assertIn("timer", run("read fx T5", h)[1])

    def test_what_is_a_word(self):
        """Typed by an engineer: 'what is wifi' had no answer and 'what is ip' gave the steps to scan a network."""
        import glossary
        h = self.two()
        h.wifi = lambda: "This laptop is on Wi-Fi \"Demo\", signal 90%."
        for said, title, more in (("what is ip", "IP address", "192.168.1.70"), ("what is wifi", "Wi-Fi", "Demo"), ("What is an IP address?", "IP address", "Adapter"), ("whats dhcp", "DHCP", ""), ("plc full form", "PLC", ""),
                                  ("what does HMI mean", "HMI", ""), ("meaning of cumulative", "Cumulative value", "averaged"), ("what is mac id", "MAC address", ""), ("ip kya hai", "IP address", ""), ("what is webhook?", "Webhook", "")):
            act, text = run(said, h)
            self.assertIsNone(act, said)
            self.assertTrue(text.startswith(title + ": ") and more in text, (said, text[:120]))
        for said in ("what is the ip of the plc", "what is wrong with my plc", "what is s7-1200 port", "how do i set ip"):
            self.assertIsNone(glossary.find(said), said)
        for title, text, command in glossary.TABLE.values():
            self.assertTrue(text.endswith((".", "1883", "IP", "data")) and (not command or command in {u.split()[0] for u, _w in console.HELP}), title)
        self.assertTrue(run("who are you", h)[1].startswith("What ProtoProbe"))

    def test_the_sentences_of_the_problem_reports(self):
        """Typed on site 2027-01-01 (support reports 4 and 5): each must run, not point to a screen."""
        h = self.two()
        h.wifi = lambda: "This laptop is on Wi-Fi."
        h.laptop = lambda: [{"name": "Wi-Fi", "kind": "Wi-Fi", "ip": "192.168.1.70", "mask": "255.255.255.0"}]
        for said, command in (("check usb port", "com"), ("check wifi ips", "wifi"), ("check ip", "ip"), ("check ipconfig", "ip"), ("tell me ip", "ip"), ("what is ip of laptop", "ip"), ("ipconfig", "ip"),
                              ("what is connected over wifi", "scan 192.168.1"), ("devices connected to my network", "scan"), ("tell me wifi traffic", "traffic"), ("network speed", "traffic"),
                              ("now selec energy meter connected with laptop using rs485 to usb", "serial"), ("test this selec meter modbus over rs485 run it", "serial"), ("test this selec meter", "serial"), ("check energy meter", "serial"), ("scan rs485 on com5", "serial COM5")):
            got = console.meant(said, h) or ""
            self.assertEqual(got.split(".1-")[0] if command.startswith("scan 1") else got, command, said)
        for said in ("rs485 not reading", "how to connect rs485 meter", "what is rs485", "what is ip of plc", "modbus over rs485 wiring", "plc ip change", "why is traffic blocked"):
            self.assertNotIn((console.meant(said, h) or "").split(" ")[0], ("serial", "traffic", "ip", "scan"), said)
        self.assertNotIn("No connection called", run("check parity", h)[1])
        self.assertIn("No connection called", run("check nosuchplc", h)[1])

    def test_serial_finds_the_device_and_stops_there(self):
        import modbus_scan
        h, asked = self.two(), []
        h.serial = lambda port, baud, parity, ids, stopped: asked.append((port, baud, parity, max(ids))) or ([(1, "answers")] if (baud, parity) == (9600, "E") and 1 in ids else [])
        with mock.patch.object(modbus_scan, "list_ports", lambda: [("COM5", "USB-SERIAL CH340"), ("COM7", "Bluetooth")]):
            text = run("serial", h)[1]
            self.assertEqual(asked, [("COM5", 9600, "N", 5), ("COM5", 9600, "E", 5), ("COM5", 9600, "E", 20)])
            self.assertIn("9600 baud, parity Even", text)
            h.serial = lambda *a: []
            self.assertIn("No device answered", run("serial com7", h)[1])
            self.assertIn("Use: serial", run("serial com", h)[1])
            h.serial = mock.Mock(side_effect=modbus_scan.ModbusError("cannot open COM5: in use"))
            self.assertIn("cannot open COM5", run("serial", h)[1])
        with mock.patch.object(modbus_scan, "list_ports", lambda: [("COM7", "Bluetooth")]):
            self.assertIn("No USB-RS485 adapter", run("serial", h)[1])

    def test_read_a_device_without_a_connection(self):
        """'tell me values' with the meter found but no connection made for it."""
        import modbus_scan
        h, asked = self.two(), []
        h.serial = lambda port, baud, parity, ids, stopped: [(1, "answers")] if 1 in ids else []

        def registers(where, unit, baud, parity, fn, start, count):
            asked.append((where, unit, baud, parity, fn, start, count))
            if fn == 3:
                raise modbus_scan.ModbusError("exception 2: illegal data address")
            return [{48: 0, 49: 16256, 51: 17000}.get(n, 0) for n in range(start, start + count)]
        h.registers = registers
        self.assertIn("Which one?", run("tell me values", h)[1])                     # nothing found yet: two connections, so it asks
        with mock.patch.object(modbus_scan, "list_ports", lambda: [("COM5", "USB-SERIAL CH340")]):
            text = run("read meter", h)[1]
        self.assertIn("Found at 9600", text)
        self.assertIn("exception 2", text)
        row = next(line for line in text.splitlines() if line.startswith("48"))
        self.assertEqual(row.split(), ["48", "0", "1"])                                # 0x0000 0x3F80, low word first = 1.0
        self.assertEqual(h.device, ("COM5", 1, 9600, "N"))
        del asked[:]
        for said, want in (("tell me values", "regs"), ("tell me voltage", "regs"), ("read com5 id 2 input 0 to 10", "regs COM5 id 2 input 0-10"), ("read 10 registers from com5", "regs COM5 0-9"),
                           ("read modbus 192.168.1.99 register 0 to 10", "regs 192.168.1.99 0-10"), ("read holding[5] from com5", "regs COM5 holding 5-5"), ("values from com5 id 1", "regs COM5 id 1")):
            self.assertEqual(console.meant(said, h), want, said)
        h.device = None                                                                 # the sentences of support report 6
        for said, want in (("values from this meter", "regs"), ("tell me modbus values of 1st 100 of this meter", "regs 0-99"), ("tell me data reg from 1 to 100", "regs 1-100"), ("read reg 1 to 100", "regs 1-100"),
                           ("show register values 1-100", "regs 1-100"), ("read meter", "regs")):
            self.assertEqual(console.meant(said, h), want, said)
        self.assertEqual(console.meant("read press line count", h), 'read "Press line" Count')
        self.assertEqual(console.meant("read oven2", h), "read oven2")
        run("regs 192.168.1.99 holding 0-50", h)
        self.assertEqual([a[0] for a in asked], ["192.168.1.99"] * 2)
        for bad in ("regs com5 id 300", "regs 70000", "regs banana"):
            self.assertRegex(run(bad, h)[1], "Use: regs|ID is|Registers:", bad)
        for said in ("meter value is wrong", "voltage not reading", "how to read meter", "what is energy meter"):
            self.assertFalse((console.meant(said, h) or "").startswith("regs"), said)

    def test_a_dead_connection_points_to_the_usb_device(self):
        import modbus_scan
        h = host(read=lambda c, tags: ({}, "[conn] Modbus connect failed"))
        with mock.patch.object(modbus_scan, "list_ports", lambda: [("COM5", "USB-SERIAL CH340")]):
            self.assertIn("type: read meter", run("tell me values?", h)[1])
        with mock.patch.object(modbus_scan, "list_ports", lambda: [("COM7", "Bluetooth")]):
            self.assertNotIn("read meter", run("tell me values?", h)[1])

    def test_every_button_opens_a_screen_that_exists(self):
        """Home > Modbus test raised KeyError: 'modbus' (crash file of 2027-01-01)."""
        import glob
        import re
        root = os.path.join(os.path.dirname(__file__), "..")
        for path in glob.glob(os.path.join(root, "*.py")):
            with open(path, encoding="utf-8") as f:
                for key in re.findall(r"show_screen\(\"(\w+)\"\)", f.read()):
                    self.assertIn(key, help_content.SCREENS, path)

    def test_traffic(self):
        import netcheck
        out = "   MTU  MediaSenseState   Bytes In  Bytes Out  Interface\n------  ---------------  ---------  ---------  -------------\n4294967295 1 0 49 Loopback Pseudo-Interface 1\n  1500                1  100  200  Wi-Fi\n  1500                5  0  0  Local Area Connection* 1\n"
        self.assertEqual(netcheck.traffic(runner=lambda *a, **k: types.SimpleNamespace(stdout=out)), {"Wi-Fi": (100, 200)})
        h, n = self.two(), iter(((0, 0), (6000, 30)))
        h.traffic = lambda: {"Wi-Fi": next(n)}
        said = []
        console.traffic(h, said.append, lambda: False, seconds=0.2)
        self.assertIn("kB/s", said[1])

    def test_wifi_in_words(self):
        import netcheck
        out = "    Name                   : Wi-Fi\n    State                  : connected\n    SSID                   : Demo net\n    BSSID                  : aa:bb:cc:dd:ee:ff\n    Radio type             : 802.11ac\n    Signal                 : 94% \n"
        look = lambda text: netcheck.wifi(runner=lambda *a, **k: types.SimpleNamespace(stdout=text))
        self.assertEqual(look(out), 'This laptop is on Wi-Fi "Demo net", signal 94%, 802.11ac.')
        self.assertIn("not on any Wi-Fi", look("    State                  : disconnected\n"))
        self.assertIn("does not show", look(""))

    def test_who_uses_a_port(self):
        import netstat_tools as n
        lines = ["  TCP    0.0.0.0:1883     0.0.0.0:0          LISTENING    62", "  TCP    [::]:1883        [::]:0             ABHOEREN     62", "  TCP    127.0.0.1:61364  127.0.0.1:1883     TIME_WAIT    0",
                 "  TCP    127.0.0.1:61365  127.0.0.1:1883     ESTABLISHED  70", "  TCP    127.0.0.1:1880   0.0.0.0:0          LISTENING    70", "  UDP    0.0.0.0:161      *:*                             80"]
        tasks = '"mosquitto.exe","62","mosquitto"\n"node.exe","70","N/A"\n"snmp.exe","80","SNMP"\n'
        look = lambda port: n.port_users(port, runner=lambda cmd, **kw: types.SimpleNamespace(stdout=tasks if cmd[0] == "tasklist" else "\n".join(lines)))
        said = look(1883)
        for part in ("Port 1883 is in use: mosquitto.exe (process 62, Windows service mosquitto)", "open to the network", "node.exe (process 70): 1 connection(s)"):
            self.assertIn(part, said)
        self.assertEqual(said.count("in use"), 1)
        self.assertIn("for this PC only", look(1880))
        self.assertIn("UDP", look(161))
        self.assertIn("is free", look(188))
        h = host()
        h.port_users = look
        self.assertIn("mosquitto", run("who is using port 1883?", h)[1])
        self.assertIn("Use: who PORT", run("who 99999", h)[1])

    def test_log_names_its_own_file(self):
        folder = tempfile.mkdtemp()
        seen = []
        with_stop = lambda: bool(seen) or seen.append(1)
        run('log "Press line" 10 2', host(folder), stopped=with_stop)
        self.assertTrue(os.listdir(folder)[0].startswith("Press_line-"))

    def test_nothing_reaches_windows(self):
        for line in ("dir", "cmd /c dir", "powershell Get-Date", "write Count 5"):
            self.assertNotIn((run(line)[0] or "").split(":")[0], ("open", "report", "clear"), line)          # at most help, and Enter to a screen
        with open(os.path.join(HERE, "..", "console.py"), encoding="utf-8") as f:
            src = f.read()
        for word in ("subprocess", "os.system", "eval(", "exec("):
            self.assertNotIn(word, src)

    def test_log_writes_empty_cells_and_never_overwrites(self):
        folder, now = tempfile.mkdtemp(), [1000.0]
        reads = iter([({"Count": 1, "Run": 1}, None), ({}, "timeout"), ({"Count": 3, "Run": 0}, None)])
        path = os.path.join(folder, "x.csv")
        rows, failed = console.log_to_file(host(read=lambda c, t: next(reads)), conn(), 6, 2, path, lambda t: None, lambda: False, clock=lambda: now[0],
                                           sleep=lambda s: now.__setitem__(0, now[0] + max(s, 0.01)))
        self.assertEqual((rows, failed), (3, 1))
        with open(path, encoding="utf-8", newline="") as f:
            got = list(csv.reader(f))
        self.assertEqual(got[0], ["time", "Count", "Run"])
        self.assertEqual([r[1:] for r in got[1:]], [["1", "1"], ["", ""], ["3", "0"]])
        self.assertIn("exists already", run('log "Press line" 10 2 x.csv', host(folder))[1])
        self.assertIn("at least 2", run('log "Press line" 10 0.1 y.csv', host(folder))[1])


class Ask(unittest.TestCase):
    def test_questions_find_the_right_answer(self):
        """The first five were typed by an engineer and answered wrongly by the first version."""
        for question, title in (("hot to connect plc", "Connect a PLC"), ("i never worked on siemens tell me why its not getting connected where is put and get?", "PUT/GET"),
                                ("help me for siemens how i can do it?", "Siemens does not connect"), ("where i will find that optimized block?", "Optimized block"),
                                ("where are the drawings read", "Read drawings"), ("how do I connect an FX5U", "Mitsubishi FX5U"), ("s7-1200 port?", "Siemens S7-1200"),
                                ("plc not answering", "No answer"), ("connection refused", "No answer"), ("number is too big", "Wrong or strange"), ("i dont know ip of plc", "I don't know the PLC's IP"),
                                ("mitsubish q series not connected", "Mitsubishi does not connect"), ("how do I log to csv", "Look at old logs"), ("can i write value to plc", "Write a value"),
                                ("how to use node red", "Send to the gateway"), ("vpn not working", "Dashboard or VPN")):
            self.assertTrue(ask.answer(question)[0].startswith(title), (question, ask.answer(question)[0][:60]))

    def test_any_maker_charts_and_formulas(self):
        for question, title in (("how to connect schneider plc", "Schneider"), ("keyence plc", "Keyence"), ("beckhoff connection", "Beckhoff"), ("omron nx connect", "Omron NX"), ("which chart for temperature", "Which chart"),
                                ("suggest a chart for furnace power", "Which chart"), ("scaling formula", "Scaling formula"), ("how to scale 4-20ma", "Scaling formula"), ("oee formula", "OEE"), ("kwh formula", "Power and energy"),
                                ("3 sigma formula", "Limits"), ("compare machine with logbook", "Compare with the logbook"), ("check operator logbook against live", "Compare with the logbook"), ("counter reset formula", "Counter formula"), ("combine two words", "32-bit")):
            self.assertTrue(ask.answer(question)[0].startswith(title), (question, ask.answer(question)[0][:60]))

    def test_faults_of_every_kind_of_machine(self):
        for question, title in (("fanuc cnc not connecting", "FANUC CNC"), ("how to read haas machine", "Haas"), ("sinumerik 840d opc ua", "Siemens SINUMERIK"), ("cnc data", "Data from a CNC"),
                                ("bacnet ms/tp device missing", "BACnet MS/TP"), ("bacnet not finding device", "BACnet/IP"), ("servo not communicating", "Servo or drive"), ("delta asda servo modbus", "Delta ASDA"),
                                ("ethercat drive not running", "EtherCAT"), ("high speed counter missing pulses", "Fast signals"), ("intouch opc ua", "InTouch"), ("connect ignition", "Ignition"), ("wincc opc ua not connecting", "WinCC"),
                                ("kepware connection", "Kepware"), ("opc da dcom problem", "OPC DA"), ("ipc connect", "Industrial PC"), ("opc ua certificate", "OPC UA"), ("opc ua", "OPC UA"), ("omron fins not connecting", "Omron"),
                                ("schneider m221 not connecting", "Schneider M221"), ("rs485 termination", "RS485 line"), ("plc connection drops sometimes", "Connected, then it drops"), ("panasonic plc", "Panasonic"),
                                ("allen bradley not connecting", "Allen-Bradley"), ("mitsubishi cnc m80", "Mitsubishi CNC"), ("beckhoff plc", "Beckhoff"), ("opc ua not connecting", "OPC UA"),
                                ("mitsubishi cnc", "Data from a CNC"), ("s7 1500 connection drops", "Connected, then"), ("plc communication problem", "No answer"), ("yaskawa mp", "Yaskawa"), ("fatek plc", "Fatek"), ("danfoss vfd modbus", "Danfoss"), ("acs580 drive", "ABB ACS580"),
                                ("wago connect", "WAGO"), ("ge plc not connecting", "GE / Emerson"), ("toshiba plc", "Toshiba"), ("fuji plc", "Fuji")):
            self.assertTrue(ask.answer(question)[0].startswith(title), (question, ask.answer(question)[0][:60]))

    def test_error_codes(self):
        for question, family, code in (("modbus exception 2", "modbus", "2"), ("exception code 0x0B", "modbus", "0B"), ("0xC059", "mc", "C059"), ("mitsubishi error C05Bh", "mc", "C05B"), ("fins error 1101", "fins", "1101"),
                                       ("fanuc error -16", "focas", "-16"), ("ethercat 001B", "ethercat", "001B"), ("allen bradley error 0x0204", "cip", "01/0204"), ("BadCertificateUntrusted", "ua", "BadCertificateUntrusted"),
                                       ("Bad_Timeout opc ua", "ua", "BadTimeout"), ("CPU : Item not available", "s7", "Item not available"), ("F08501", "drive", "F08501"), ("servo AL.8E", "drive", "AL.8E"),
                                       ("twincat error 1861", "ads", "1861"), ("0x80070005", "dcom", "80070005")):
            self.assertIn((family, code), [(c.family, c.code) for c in comm_faults.find(question)], question)
        for question in ("s7-1200 port?", "ping 192.168.1.50", "rack 0 slot 1", "connect 2 plc", "port 502 open", "log Count 600 5 a.csv", "4-20 ma scaling", "read 4 values", "fx5u 5007", "opc.tcp://192.168.1.50:4840"):
            self.assertEqual(comm_faults.find(question), [], question)
        self.assertLessEqual(len(comm_faults.find("modbus exception 2")), 1)

    def test_every_fault_has_a_source(self):
        for c in comm_faults.CODES:
            self.assertTrue(c.family in comm_faults.FAMILIES and c.source in comm_faults.SOURCES and c.meaning and c.check, c)
        self.assertEqual(len({(c.family, c.code) for c in comm_faults.CODES}), len(comm_faults.CODES))
        for topic in comm_faults.TOPICS:
            self.assertEqual(len(topic), 6)
            self.assertTrue(set(topic[5].split()) <= set(comm_faults.SOURCES), topic[0])
        for name, link in comm_faults.SOURCES.values():
            self.assertTrue(name and link.startswith("https://"))

    def test_an_error_met_while_reading_is_explained(self):
        import protoprobe
        text = protoprobe.explain_exception(RuntimeError("MC protocol end code error: 0xC056"), "mc_protocol_3e")
        self.assertIn("past the last address", text)
        self.assertIn("PUT/GET", protoprobe.explain_exception(RuntimeError("b'CLI : function refused by CPU (Unknown error)'"), "s7comm"))
        self.assertEqual(protoprobe.explain_exception(ValueError("bad address"), "s7comm"), "bad address")

    def test_every_maker_in_the_guide_gets_its_own_answer(self):
        for p in plc_guide.PLCS:
            for question in (f"how to connect {p.name}", f"{p.name} not connecting", f"{p.name} port"):
                first = ask.answer(question)[0].splitlines()[0]
                self.assertTrue(first == p.name or p.name.startswith("Energy meter") and first.startswith("Energy meter"), (question, first))

    def test_a_maker_that_is_not_listed_is_never_given_another_makers_settings(self):
        for question, title in (("how to connect acme plc", "Acme"), ("hollysys plc", "Hollysys"), ("connect to foobar cnc", "Foobar"), ("how to read from zentrix controller", "Zentrix")):
            text = ask.answer(question)[0]
            self.assertTrue(text.startswith(title) and "not in my list" in text, (question, text[:80]))
        for question in ("how to connect plc", "connect my plc", "how to connect the plc"):
            self.assertTrue(ask.answer(question)[0].startswith("Connect a PLC"), question)

    def test_other_types_of_the_maker_are_named(self):
        self.assertIn("Delta MS300 drive", ask.answer("delta plc connect")[0])
        self.assertNotIn("Other types", ask.answer("delta ms300")[0])

    def test_how_to_use_a_screen_and_the_commands(self):
        for key, s in help_content.SCREENS.items():
            for question in (f"how to use {s['title']}", f"where is {s['title']}", f"what is {s['title']}"):
                text, to = ask.answer(question)
                self.assertEqual((to, s["summary"] in text), (key, True), question)
        for question in ("how to use cli", "which commands can I type", "command line help"):
            text = ask.answer(question)[0]
            self.assertTrue(text.startswith("Use the commands"), question)
        known = {use.split()[0] for use, _what in console.HELP}
        for command in ("status", "list", "read", "ping", "check", "log", "open"):
            self.assertTrue(command in known and command in text)

    def test_sums(self):
        text = ask.answer("scale 0-27648 to 0-10 bar value 13824")[0]
        self.assertIn("Result: raw 13824 = 5 bar", text)
        text = ask.answer("4-20 mA to 0-100 C, value 12")[0]
        self.assertIn("Multiplier: 6.25", text)
        self.assertIn("Offset: -25", text)
        self.assertIn("raw 12 = 50 C", text)
        self.assertIn("= 50 ", ask.answer("4 to 20 mA to 0 to 100 %")[0] + " ")
        self.assertEqual(ask.answer("1.732*415*20*0.8/1000")[0], "= 11.50048")
        self.assertEqual(ask.answer("calc 5/0")[0], "Division by zero.")
        for text in ("192.168.1.50", "2026-12-21", "9**9**9", "__import__('os')", "s7-1200"):
            self.assertFalse(ask.answer(text)[0].startswith("= "), text)

    def test_makers_and_words_that_are_easily_mixed_up(self):
        for question, start in (
                ("ge fanuc srtp port", "GE / Emerson"), ("fanuc cnc focas port", "FANUC CNC"), ("emerson deltav", "Deltav"), ("emerson rx3i port", "GE / Emerson"),
                ("yaskawa servo", "Servo or drive"), ("yaskawa mp2300 port", "Yaskawa MP"), ("delta as series", "Delta AS"), ("delta dvp plc modbus address", "Delta DVP"),
                ("ethernet/ip port", "EtherNet/IP"), ("allen bradley compactlogix how to connect", "Allen-Bradley CompactLogix"), ("omron nx how to connect", "Omron NX"),
                ("profinet can protoprobe read", "PROFINET"), ("sinamics drive fault F30001", "I do not have the code F30001"), ("sinamics fault F08501", "Drive: F08501"), ("siemens v20 modbus", "Siemens SINAMICS V20"),
                ("which settings for an unknown plc brand", "This brand"), ("kepware opc", "Kepware"), ("aveva historian", "Historian"), ("schneider m340 registers off by one", "Modbus address is off"),
                ("schneider m340 registers", "Schneider Modicon M340"), ("what port is 44818", "Port 44818"), ("can i read X and Y inputs from fx5u", "Mitsubishi inputs"),
                ("how to read timer T5 from mitsubishi", "Mitsubishi inputs"), ("mitsubishi fx5u port", "Mitsubishi FX5U"), ("read inputs from s7-1200", "Siemens S7-1200"),
                ("node-red values on chart", "PLC and Node-RED"), ("send to node-red gateway", "Send to the gateway"), ("which chart should i use", "Which chart"), ("how to save chart picture", "Save the chart"),
                ("who won the cricket match", "I have no written answer")):
            with self.subTest(question):
                self.assertTrue(ask.answer(question)[0].startswith(start), ask.answer(question)[0][:90])

    def test_unknown_lists_what_it_knows_and_never_guesses(self):
        for question in ("zebra football", "what is today's weather", "price of steel"):
            self.assertIn("no written answer", ask.answer(question)[0], question)
        self.assertIn("Type a question", ask.answer("how do I")[0])
        for title, main, _more, lines, key in ask.TOPICS:
            self.assertTrue(main and lines and (not key or key in help_content.SCREENS), title)

    def test_a_question_typed_on_the_screen_is_answered(self):
        self.assertIn("SLMP", run("how do I connect an FX5U")[1])
        self.assertIn("read", run("read values how do I?")[1].lower())


class Guide(unittest.TestCase):
    def test_every_row_is_complete_and_search_works(self):
        for p in plc_guide.PLCS:
            self.assertTrue(all(p), p.name)
            self.assertTrue(set(p.source.split()) <= set("WMTPO"), p.name)
        self.assertEqual([p.name for p in plc_guide.search("fx5u")], ["Mitsubishi FX5U"])
        self.assertEqual(len(plc_guide.search("")), len(plc_guide.PLCS))
        self.assertEqual(plc_guide.search("nosuch"), [])


def tcp(src, dst, sport, dport, flags, payload=b"", ts=0.0, seq=1):
    body = struct.pack("!HHIIBBHHH", sport, dport, seq, 0, 0x50, flags, 100, 0, 0) + payload
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0, 64, 6, 0, bytes(map(int, src.split("."))), bytes(map(int, dst.split("."))))
    return capture.parse_ipv4(head + body, ts)


class Report(unittest.TestCase):
    def test_names_and_addresses_are_hidden_everywhere(self):
        c = conn("Acme press", ("Acme press speed", "Count"))
        names = problem_report.names_of([c], {"client_name": "Acme Works", "shifts": "3"})
        text = problem_report.build("acme press fails at Acme Works, mail me a.b@acme.com", "Live values",
                                    "Acme press: 192.168.1.50 opc.tcp://acmepc:4840 C:\\Users\\somebody\\x tag Acme press speed", names=names)
        for secret in ("acme", "192.168.1.50", "somebody"):
            self.assertNotIn(secret, text.lower())
        self.assertIn("connection1", text)
        self.assertIn("tag1.1", text)
        self.assertIn("Acme press", problem_report.build("Acme press", "x", "y", names=names, hide=False))

    def test_the_capture_is_words_without_addresses_or_bytes(self):
        me, plc = "192.168.1.70", "192.168.1.50"
        packets = [tcp(me, plc, 50000, 502, 0x02, ts=1.0), tcp(plc, me, 502, 50000, 0x14, ts=1.1)]
        text = problem_report.network_text(packets, me, plc)
        self.assertIn("this PC -> the PLC", text)
        self.assertIn("reset", text)
        self.assertNotIn("192.168", text)
        self.assertEqual(problem_report.network_text([], me, plc), "")
        self.assertNotIn("192.168", problem_report.network_text(packets, me, None))


class Screens(unittest.TestCase):
    def test_where_is_finds_every_button_and_answers_name_only_real_places(self):
        import re
        places = where.collect(self.app)
        self.assertGreater(len(places), 200)
        seen = {}
        for p in places:
            seen.setdefault(p.text, set()).add(p.key)
        missed = []
        for text, keys in seen.items():
            if text in {where.title(k) for k in help_content.SCREENS} or not [w for w in where._words(text) if w not in where.ASKING]:
                continue                                                       # "Open", "How?": no telling word
            got, _key = ask.answer("where is " + text, places)
            if not any(where.route(k) in got for k in keys) and not any(where.title(k) in got for k in keys if not k.startswith("menu:")):
                missed.append((text, sorted(keys), got.splitlines()[0]))
        self.assertEqual(missed, [])
        for item in ("Use Node-RED values", "Picture of the chart"):              # inside a button's menu
            self.assertIn("Log lab", ask.answer("where is " + item, places)[0])
        # "Screen > Button" in any answer or help text: the button must be there
        names = {where.title(k): k for k in help_content.SCREENS}
        names["Tools"] = names["Commission machine"] = names["Files and logs"] = None
        buttons = {k: [where._words(p.text) for p in places if p.key == k] for k in self.app.screens}
        texts = [" ".join(t[3]) for t in ask.TOPICS] + [str(v) for v in help_content.SCREENS.values()] + [str(help_content.TROUBLESHOOTING), str(help_content.FIELD_HELP), str(help_content.tour_cards())]
        wrong = []
        for text in texts:
            for name, rest in re.findall(r"(" + "|".join(re.escape(n) for n in names) + r") > ([A-Z][\w' -]+)", text):
                key, words = names[name], where._words(rest)
                if key and not any(b and words[:len(b)] == b or len(words) and b[:len(words)] == words for b in buttons[key]):
                    wrong.append(f"{name} > {rest}")
        self.assertEqual(wrong, [])

    def test_enter_goes_where_the_answer_pointed(self):
        c = self.app.screens["console"]
        self.app.show_screen("console")
        c.run("how do I log to csv")
        self.pump(lambda: not c.busy)
        self.assertEqual(c.next, "open:log_lab")
        c.run("")
        self.assertEqual(self.app.current_screen if hasattr(self.app, "current_screen") else "log_lab", "log_lab")
        self.assertIsNone(c.next)
        c.run("ip")
        self.pump(lambda: not c.busy)
        self.assertIn("Adapter", c.text())
        c.run("scan 127.0.0.1")                                        # the real scanner, this laptop only
        self.pump(lambda: not c.busy)
        self.assertIn("Searching 127.0.0.1 (1 addresses)", c.text())
        self.assertNotIn("Error", c.text())

    def test_where_is_on_the_ask_screen(self):
        c = self.app.screens["console"]
        c.run("where is capture traffic")
        self.pump(lambda: not c.busy)
        self.assertIn("Capture traffic:  Network tools", c.text())
        c.run("which menu has gateway setup guide")
        self.pump(lambda: not c.busy)
        self.assertIn("Help menu", c.text())

    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        self.pp = pp

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        import tkinter
        tkinter._default_root = self._saved_root

    def pump(self, until, seconds=8):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until())

    def test_typed_commands_and_going_to_a_screen(self):
        s = self.app.screens["console"]
        self.app.show_screen("console")
        s.run("status")
        self.pump(lambda: not s.busy)
        self.assertIn("connections: 0", s.text())
        s.run("raw --make modbus")                      # a missing option: argparse's words, the app stays open
        self.pump(lambda: not s.busy)
        self.assertIn("required", s.text())
        s.run("open live_values")
        self.pump(lambda: self.app.current_screen == "live_values")
        s._recall(-1)
        self.assertEqual(s.entry.get(), "open live_values")

    def test_report_window_shows_words_screen_and_capture(self):
        self.app.connections["Acme press"] = self.pp.Connection("Acme press", "modbus_tcp", {"ip": "192.168.1.50", "port": 502})
        me, plc = "192.168.1.70", "192.168.1.50"
        self.app.last_capture = ([tcp(me, plc, 50000, 502, 0x02)], me, plc)
        self.app.show_screen("live_values")
        w = self.app.send_diagnostics()
        self.assertIs(self.app.send_diagnostics(), w)
        w.what.insert("1.0", "Acme press shows nothing")
        w.refresh()
        text = w.report()
        for word in ("connection1 shows nothing", "Screen: Live values", "NETWORK", "DIAGNOSTICS"):
            self.assertIn(word, text)
        self.assertNotIn("Acme", text)
        self.assertNotIn("192.168.1.50", text)
        path = os.path.join(tempfile.mkdtemp(), "p.txt")
        w.save(path)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), text)
        w.with_capture.set(False)
        w.refresh()
        self.assertNotIn("NETWORK", w.report())

    def test_plc_guide_and_project_files_open(self):
        win = self.app.show_plc_guide("fx5u")
        self.app.update()
        self.assertEqual(len(win.tree.get_children()), 1)
        self.assertIn("SLMP", win.detail.cget("text"))
        win.book.select(1)
        win.query.set("C059")
        self.app.update()
        self.assertEqual(len(win.code_tree.get_children()), 1)
        self.app.show_screen("project_files")
        self.assertEqual(self.app.current_screen, "project_files")


if __name__ == "__main__":
    unittest.main()
