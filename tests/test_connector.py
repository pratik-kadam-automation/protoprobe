"""The AI connector: what goes out, what never does, and the small program in between. Made-up devices, project and capture; nothing leaves this PC."""
import gc
import json
import os
import socket
import subprocess
import sys
import tempfile
import tomllib
import types
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import ask  # noqa: E402
import capture  # noqa: E402
import codex_setup  # noqa: E402
import connector as cn  # noqa: E402
import connector_tools as ct  # noqa: E402
import console  # noqa: E402
import help_content  # noqa: E402
import project_files as pf  # noqa: E402
import protoprobe_connector as pc  # noqa: E402
import sample_record as sr  # noqa: E402
import log_data
import send_check as sc  # noqa: E402
import test_logic_replay as made  # noqa: E402

PLC, PC = "192.168.1.50", "192.168.1.70"
SECRET = "TOP_SECRET_RUNG"


class Conn:
    def __init__(self, name="Press Acme", ip=PLC):
        self.name, self.protocol, self.plc_type, self.interface, self.status = name, "mc_protocol_3e", "FX5U", {"ip": ip, "password": "hunter2"}, "idle"
        self.tags, self.latest_values, self.thread = [{"name": "Speed_Act", "data_type": "uint16"}, {"name": "Run", "data_type": "bit"}], {"Run": 1}, None


def host():
    h = console.Host("1", lambda: {"Press Acme": Conn()}, lambda c, tags: ({t["name"]: 7 for t in tags}, None), lambda c: "the PLC accepts the link", lambda ip: True, None, lambda: [], None, None, ask.answer,
                     lambda: list(help_content.SCREENS))
    h.laptop = lambda: [{"name": "Ethernet", "kind": "Ethernet", "ip": PC, "mask": "255.255.255.0"}]
    h.tcp_open = lambda ip, port: port == 5007
    h.scan = lambda addresses, say, stopped: {"devices": [device()]}
    h.node = lambda: made.NODE
    return h


def device():
    return {"ip": PLC, "name": "", "vendor": "Mitsubishi", "open_ports": [5007], "suggestions": [{"title": "Mitsubishi MC", "protocol": "mc"}]}


def reader():
    r = pf.Reader()
    r._name("M100", "Machine_Run", "BOOL", "stenter running", "Acme/names.csv")
    r._name("X20", "StartPB", "", "", "Acme/names.csv")
    r._name("D200", "FabricSpeed", "INT", "fabric speed actual m/min", "Acme/names.csv")
    r.signals["M100"]["writes"] = [{"op": "OUT", "with": "", "when": "X20 AND NOT M5", "section": SECRET, "step": "12", "source": "Acme/main.csv"}]
    r.finish()
    return r


class Case(unittest.TestCase):
    def setUp(self):
        self.now = {"capture": None, "reader": reader(), "folder": "", "devices": [], "flow": ""}
        self.folder = tempfile.mkdtemp()
        self.host = host()
        self.link = cn.Connector(cn.Work(self.host, lambda: self.now), os.path.join(self.folder, "connector.json"), self.folder)
        self.addCleanup(self.link.stop)

    def ask(self, tool, **args):
        if not self.link.log_path:
            self.link.start(cn.Mask(["Acme"]))
        return self.link.answer(tool, args)


class Samples(Case):
    """A recording after Save, on a fake device and a fast clock."""

    def record(self, readings, tags):
        now, feed, folder = [1000000.0], iter(readings), self.folder
        h = types.SimpleNamespace(folder=lambda: folder, read=lambda _c, _t: next(feed))
        s = sr.Sample(h, types.SimpleNamespace(name="modbus COM5"), [{"name": n} for n in tags], 1, threading.Lock(), clock=lambda: now[0], sleep=lambda sec: now.__setitem__(0, now[0] + max(sec, 0.01)))
        s.thread.join(20)
        return s

    def test_the_file_and_what_each_tag_did(self):
        s = self.record([({"kWh": 100.5 + i, "V": 230 + i % 3, "Run": i % 2, "Gone": None, "Zero": 0.0}, None) for i in range(40)], ["kWh", "V", "Run", "Gone", "Zero"])
        rows, seconds, tags = sr.summary(s.path)
        self.assertEqual((rows, s.rows, s.failed, s.running), (12, 12, 12, False))
        self.assertEqual(seconds, 55)
        did = {t[0]: t for t in tags}
        self.assertIn("only went up", did["kWh"][6])
        self.assertEqual((did["kWh"][3], did["kWh"][4], did["V"][6], did["Zero"][6]), ("100.5", "111.5", "went up and down", "did not change"))
        self.assertIn("on / off, changed 11", did["Run"][6])
        self.assertEqual(did["Gone"][1:3] + did["Gone"][6:], (0, 12, "no value"))

    def test_a_driver_that_breaks_is_told(self):
        s = self.record([({"V": 1}, None)], ["V"])                     # the second reading raises
        self.assertIn("StopIteration", s.error)
        self.assertFalse(s.running)

    def test_the_tools(self):
        self.host.folder = lambda: self.folder
        self.assertIn("Nothing was recorded", self.ask("sample_result", connection="Press Acme")[0])
        text, failed = self.ask("record_sample", connection="Press Acme", minutes=5)
        self.assertFalse(failed, text)
        self.assertIn("recorded already", self.ask("record_sample", connection="Press Acme")[0])
        self.assertTrue(self.ask("record_sample", connection="Press Acme", minutes=61)[1])
        s = self.link.work.samples["Press Acme"]
        end = time.time() + 5
        while os.path.getsize(s.path) < 40 and time.time() < end:
            time.sleep(0.05)
        text, failed = self.ask("sample_result", connection="Press Acme")
        self.assertFalse(failed, text)
        self.assertIn("Still recording", text)
        self.assertNotIn("Acme", text)
        self.assertNotIn(self.folder, text)
        self.link.stop()                                                 # switching off ends it
        s.thread.join(5)
        self.assertFalse(s.running)


class SetUpChatGPT(unittest.TestCase):
    ENTRY = cn.setup_text("C:\\Program Files\\ProtoProbe\\protoprobe-connector.exe", kind="toml")

    def put(self, text):
        path = os.path.join(tempfile.mkdtemp(), "config.toml")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path, codex_setup.set_up(self.ENTRY, path)

    def test_everything_else_stays(self):
        old = 'model = "x"\r\n# a note\r\n[mcp_servers.protoprobe]\r\ncommand = "old"\r\n\r\n[mcp_servers.protoprobe.env]\r\nA = "1"\r\n\r\n[mcp_servers.other]\r\ncommand = "o"\r\n'
        path, (done, text) = self.put(old)
        self.assertTrue(done, text)
        with open(path, encoding="utf-8", newline="") as f:
            new = f.read()
        self.assertEqual(new.replace("\r\n", "").count("\n"), 0)
        self.assertIn("# a note", new)
        data = tomllib.loads(new)
        self.assertEqual(data["mcp_servers"]["other"], {"command": "o"})
        self.assertEqual(data["mcp_servers"]["protoprobe"], tomllib.loads(self.ENTRY)["mcp_servers"]["protoprobe"])
        kept = [n for n in os.listdir(os.path.dirname(path)) if "before-protoprobe" in n]
        with open(os.path.join(os.path.dirname(path), kept[0]), encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), old)
        self.assertIn("already", codex_setup.set_up(self.ENTRY, path)[1])
        self.assertIn("in Work or Codex", text)                                  # its plain Chat does not start a program on this laptop

    def test_nothing_is_changed_when_it_is_not_sure(self):
        for old in ('mcp_servers = {protoprobe = {command = "k"}}\n', "a = \n"):
            path, (done, _text) = self.put(old)
            self.assertFalse(done)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), old)
            self.assertEqual(os.listdir(os.path.dirname(path)), ["config.toml"])
        self.assertIn("not on this laptop", codex_setup.set_up(self.ENTRY, os.path.join(tempfile.mkdtemp(), "no", "config.toml"))[1])


class Tools(Case):
    def test_every_tool_is_there_and_only_reads(self):
        self.assertEqual({n[3:] for n in dir(cn.Work) if n.startswith("do_")}, ct.NAMES)
        self.assertEqual({t["name"] for t in ct.TOOLS if not t["annotations"]["readOnlyHint"]}, {"open_software", "note_step", "save_tags", "record_sample"})      # both stay on the laptop
        for t in ct.TOOLS:
            self.assertFalse(t["annotations"]["destructiveHint"], t["name"])
            self.assertFalse(t["inputSchema"]["additionalProperties"])
            self.assertFalse({"path", "file", "folder", "command", "value"} & set(t["inputSchema"]["properties"]), t["name"])

    def test_addresses_and_names_are_hidden_and_come_back(self):
        text, failed = self.ask("find_devices")
        self.assertFalse(failed, text)
        self.assertNotIn("192.168", text)
        token = next(w for w in text.split() if w.startswith("IP") and w[2:].isdigit())
        self.assertIn("5007", self.ask("check_ports", target=token)[0])
        text = self.ask("overview")[0]
        self.assertNotIn("Acme", text)
        self.assertNotIn("hunter2", text)
        self.assertIn("Press NAME1", text)
        text, failed = self.ask("read_values", connection="Press NAME1", tags=["Speed_Act"])
        self.assertFalse(failed, text)
        self.assertIn("7", text)
        self.assertNotIn("Acme", self.ask("diagnose", target="Press NAME1")[0])
        mask = cn.Mask()
        for i in range(12):
            mask.out(f"10.0.0.{i + 1}")
        self.assertEqual(mask.into("IP12 and IP1-20"), "10.0.0.12 and 10.0.0.1-20")

    def test_only_plant_addresses_are_asked(self):
        asked = []
        self.host.tcp_open = lambda ip, port: asked.append(ip)
        for target in ("8.8.8.8", "127.0.0.1", "0.0.0.0", "999.1.1.1", "nobody"):
            self.assertTrue(self.ask("check_ports", target=target)[1], target)
        self.assertTrue(self.ask("find_devices", range="8.8.8.1-20")[1])
        self.assertTrue(self.ask("read_registers", where="8.8.8.8")[1])
        self.assertTrue(self.ask("read_registers", where="C:/x")[1])
        self.assertEqual(asked, [])

    def test_wrong_questions_get_an_answer_in_words(self):
        for tool, args, words in (("help", {}, "needs 'question'"), ("help", {"question": 5}, "must be a text"), ("overview", {"path": "C:/"}, "has no 'path'"), ("read_registers", {"where": "COM5", "first": True}, "whole number"),
                                  ("find_signals", {"purpose": "x"}, "state, production or condition"), ("check_ports", {"target": PLC, "ports": ["a"]}, "port numbers")):
            text, failed = self.ask(tool, **args)
            self.assertTrue(failed)
            self.assertIn(words, text)

    def test_likely_tags_without_the_program(self):
        text = self.ask("find_signals", words="speed actual", purpose="")[0]
        self.assertIn("D200", text)
        self.assertIn("Confirm each one", text)
        self.assertIn("M100", self.ask("find_signals", purpose="state")[0])
        text += self.ask("find_signals")[0]
        info = self.ask("signal_info", address="m100")[0]
        self.assertIn("X20 (StartPB)", info)
        self.assertIn("M5", info)
        for never in (SECRET, "AND", "NOT", "OUT", "step", "main.csv"):
            self.assertNotIn(never, text + info)
        self.now["reader"] = None
        self.assertTrue(self.ask("signal_info", address="M100")[1])

    def test_the_capture_in_words(self):
        self.assertTrue(self.ask("capture_findings")[1])
        pkt = lambda src, dst, sp, dp, flags: {"ts": 1.0, "src": src, "dst": dst, "sport": sp, "dport": dp, "proto": capture.PROTO_TCP, "flags": flags, "payload": b"", "icmp": None, "seq": 1, "ack": 1, "len": 40, "raw": b"", "win": 1, "ttl": 64}
        self.now["capture"] = ([pkt(PC, PLC, 50000, 5007, "SYN"), pkt(PLC, PC, 5007, 50000, "RST,ACK")], PC, PLC)
        text, failed = self.ask("capture_findings")
        self.assertFalse(failed, text)
        self.assertIn("nothing listens on that port", text)
        self.assertNotIn("192.168", text)

    def test_a_project_that_does_not_open(self):
        text = self.ask("program_file_help", file_name="line.ap15_1", message="The project is know-how protected, enter the password")[0]
        self.assertIn("TIA Portal V15.1", text)
        self.assertIn("Only the machine's owner", text)
        self.assertIn("GX Works3", self.ask("program_file_help", file_name=".gx3")[0])
        self.assertIn("not known here", self.ask("program_file_help", file_name="a.xyz")[0])
        open(os.path.join(self.folder, "Acme line.gxw"), "w").close()
        self.now["folder"] = self.folder
        text = self.ask("program_file_help")[0]
        self.assertIn("GX Works2", text)
        self.assertNotIn("Acme", text)

    def test_the_software_a_plc_needs(self):
        import plc_software as ps
        listed = [("GX Works3", "1.07.00919"), ("GX Works3", "1.123D"), ("Siemens Totally Integrated Automation Portal V16", "V16"), ("Totally Integrated Automation Portal V13 -  TIA Portal Single SetupPackage  V13.0 + SP2", "13"),
                  ("Siemens Totally Integrated Automation Portal V19 - SINAMICS Startdrive FW44  V19.0", "19"), ("SIMATIC  STEP 7", "05.07.0000"), ("SIMATIC S7-PLCSIM", "5"), ("Notepad", "1")]
        here = ps.installed(listed)
        self.assertEqual(here, {"GX Works3": "1.123D", "STEP 7 V5.x": "05.07.0000", "TIA Portal V13": "", "TIA Portal V16": ""})
        for model, need in (("FX5U-32MT/ES", "GX Works3"), ("R04ENCPU", "GX Works3"), ("FX3U-48M", "GX Works2"), ("Q03UDECPU", "GX Works2"), ("S7-1200 CPU 1214C", ps.TIA), ("S7-315 S7-300", "STEP 7 V5.x"), ("S7-200 SMART", "STEP 7-Micro/WIN SMART"),
                            ("S7-200", "STEP 7-Micro/WIN"), ("CP1L-EM", "CX-Programmer")):
            self.assertEqual(ps.for_plc(model)[0][0], need, model)
        self.assertIsNone(ps.for_plc("Brand X 77"))
        for name, words in (("a.ap16", "that version is installed"), ("a.zap15_1", "V16 is, and would upgrade"), ("a.ap19", "V16 is older"), ("a.gx3", "installed: GX Works3 (1.123D)"), ("a.gxw", "NOT installed"), ("a.xyz", "")):
            self.assertIn(words, ps.have_file(name, here), name)
            self.assertTrue(words or not ps.have_file(name, here))
        text, failed = self.ask("plc_software", plc_model="Brand X 77")
        self.assertFalse(failed)
        self.assertIn("Do not guess", text)

    def test_every_software_row_has_a_source_or_says_so(self):
        import plc_software as ps
        for *_x, key in ps.NEEDS + ps.FIRMWARE + ps.LOWEST:
            self.assertTrue(ps.source_text(key))
        for *_x, key in ps.FIRMWARE + ps.LOWEST:
            self.assertIn("http", ps.source_text(key))
        known = {n for n, _rx in ps.FOUND} | {ps.TIA}
        self.assertEqual([s for _rx, need, *_x in ps.NEEDS for s in need if s not in known], [])
        for model, need in (("Messung NX-ERA", "CODESYS"), ("Omron NX", "Sysmac Studio"), ("NJ501-1300", "Sysmac Studio"), ("Omron CP / CJ / CS", "CX-Programmer"), ("TM221CE16R", "EcoStruxure Machine Expert - Basic"), ("Delta AS228T", "ISPSoft"),
                            ("DVP-14SS2", "ISPSoft"), ("KV-8000", "KV STUDIO"), ("AC500 PM573", "Automation Builder"), ("XGB XBC-DR32H", "XG5000"), ("LX5V-3624", "Wecon PLC Editor2"), ("1756-L81E", ps.STUDIO)):
            self.assertEqual(ps.for_plc(model)[0][0], need, model)

    def test_which_version_from_the_list_only(self):
        import plc_software as ps
        here = {"GX Works3": "1.050", "TIA Portal V16": "", "TIA Portal V19": ""}
        said = lambda m, f="": " ".join(ps.version_lines(m, f, here))
        self.assertIn("TIA Portal V18 or newer. On this laptop: V19 is installed", said("S7-1200 CPU 1214C", "V4.6"))
        self.assertIn("not in ProtoProbe's list", said("S7-1500", "4.0"))
        self.assertIn("depends on the CPU's firmware", said("S7-1200"))
        self.assertIn("V19 is older and not enough", said("S7-1200 CPU G2"))
        self.assertIn("1.050 here is enough", said("FX5U-32MT"))
        self.assertIn("1.050 here is TOO OLD", said("FX5UJ-24MT"))
        self.assertIn("needs Logix Designer version 32", said("1756-L81E", "32.011"))
        self.assertEqual(said("KV-8000"), "")
        self.assertIn("maker's page", self.ask("plc_software", plc_model="KV-8000")[0])

    def test_software_opens_only_after_the_engineer_said_yes(self):
        import plc_software as ps
        here, asked, started, work = {"GX Works3": "1.1", "TIA Portal V16": "", "TIA Portal V19": "", "WinProladder": ""}, [], [], self.link.work
        self.addCleanup(setattr, ps, "installed", ps.installed)
        ps.installed = lambda listed=None: here
        work.links = lambda: {"GX Works3": "C:/a/GX Works3.lnk", "GX Works3 Help": "h", "TIA Portal V19": "C:/a/TIA Portal V19.lnk", "Online Help for TIA Portal V19": "h"}
        work.start = started.append
        self.assertIn("did not answer", self.ask("open_software", software="GX Works3")[0])                    # no window: nobody to ask
        work.allow = lambda q, stopped: asked.append(q) or False
        self.assertIn("said no", self.ask("open_software", software="GX Works3")[0])
        for other in ("cmd.exe", "C:/Windows/System32/cmd.exe", "powershell", "GX", "Notepad", "WinProladder"):
            self.assertTrue(self.ask("open_software", software=other)[1], other)
        self.assertEqual((len(asked), started), (1, []))
        work.allow = lambda q, stopped: True
        self.assertFalse(self.ask("open_software", software="gx works3")[1])
        self.assertFalse(self.ask("open_software", software="TIA Portal")[1])
        self.assertEqual(started, ["C:/a/GX Works3.lnk", "C:/a/TIA Portal V19.lnk"])

    def test_steps_for_gx_works3_and_tia_only(self):
        import software_steps as ss
        for software in ("GX Works3", "TIA Portal V16"):
            for task in ss.TASKS:
                text, failed = self.ask("software_steps", software=software, task=task)
                self.assertFalse(failed, text)
                self.assertIn("Sources:", text)
        self.assertIn("would replace the program", self.ask("software_steps", software="GX Works3", task="read_program")[0])
        self.assertIn("do not make steps up", self.ask("software_steps", software="XG5000", task="connect")[0])
        self.assertTrue(self.ask("software_steps", software="GX Works3", task="download")[1])

    def test_a_few_trials_and_which_one_was_accepted(self):
        tried, work = [], self.link.work
        self.host.tcp_open = lambda ip, port: port in (102, 502)
        self.host.check = lambda c: tried.append((c.protocol, dict(c.interface))) or ("The PLC accepted the link with this rack and slot." if c.interface.get("slot") == 2 else "Not connected: refused.")
        work.slmp = lambda ip: None
        text, failed = self.ask("try_connect", target=PLC)
        self.assertFalse(failed, text)
        self.assertIn("with these settings: Siemens S7, port 102, rack 0, slot 2", text)
        self.assertEqual([p for p, _i in tried], ["s7comm", "s7comm", "modbus_tcp"])
        tried.clear()
        self.assertIn("Nothing was accepted", self.ask("try_connect", target=PLC, plc_model="S7-1200 CPU 1214C")[0])
        self.assertEqual([i["slot"] for p, i in tried if p == "s7comm"], [1])
        work.slmp = lambda ip: {"transport": "udp", "port": 5007, "text": ""}
        self.assertIn("UDP port 5007", self.ask("try_connect", target=PLC, plc_model="FX5U")[0])
        self.assertTrue(self.ask("try_connect", target="8.8.8.8")[1])
        self.assertIn("IP1 accepted", self.link.mask.out(work.steps_text()))

    def test_a_fault_of_the_software_connection_gets_its_own_steps_first(self):
        import software_steps as st
        text = st.own_connection("GX Works3 connection test says: Cannot communicate with the PLC")
        self.assertIn("Connection via HUB", text)
        self.assertIn("does not make this test pass or fail", text)
        self.assertIn("PUT/GET", st.own_connection("TIA does not find the PLC, accessible devices is empty"))
        self.assertEqual(st.own_connection("the PLC does not connect"), "")

    def test_the_first_240_characters_say_what_it_can_do(self):
        first = ct.INSTRUCTIONS[:240]
        for word in ("RS485", "live values", "opens PLC software", "does not connect", "register lists", "JSON format", "Use it first"):
            self.assertIn(word, first)
        self.assertNotIn("only read", ct.INSTRUCTIONS)

    def test_the_overview_leads_to_the_serial_adapter(self):
        self.addCleanup(setattr, cn.modbus_scan, "list_ports", cn.modbus_scan.list_ports)
        cn.modbus_scan.list_ports = lambda: [("COM5", "USB-SERIAL CH340"), ("COM11", "Bluetooth")]
        self.assertIn("find_serial_device (com_port COM5)", self.ask("overview")[0])
        self.assertIn("find_serial_device", self.ask("check_ports", target="127.0.0.1")[0])

    def test_save_tags_only_after_the_button_and_only_what_can_be_read(self):
        work, kept, asked = self.link.work, [], []
        self.host.folder = lambda: self.folder
        conns = self.host.connections()
        self.host.connections = lambda: conns

        def save(p, tags):
            kept.append((p, tags))
            c = Conn("modbus_COM5")
            c.interface, c.tags, c.latest_values = {"port": "COM5", "unit_id": 1}, tags, {"Voltage_L1_N": 230.5, "Total_kWh": 12.0}
            conns["modbus_COM5"] = c
            return "modbus_COM5", len(tags)
        work.save = save
        good = [{"name": "Voltage_L1_N", "register": "input", "address": 0, "data_type": "float32", "word_order": "CDAB", "unit": "V", "kind": "instantaneous"},
                {"name": "Total_kWh", "register": "input", "address": 58, "data_type": "float32", "word_order": "CDAB", "unit": "kWh", "kind": "cumulative"}]
        model = ["not known"]
        call = lambda tags: self.ask("save_tags", where="COM5", device_id=1, model=model[0], source="maker's manual", tags=tags)
        self.assertIn("find_serial_device", call(good)[0])
        self.host.device = ("COM5", 1, 9600, "N")
        self.assertIn("did not answer", call(good)[0])
        work.allow = lambda q, stopped, yes="", run=None: asked.append((q, yes)) or False
        self.assertIn("said no", call(good)[0])
        self.assertEqual(asked[0][1], "Save")
        self.assertIn("Voltage_L1_N", asked[0][0])
        work.allow = lambda q, stopped, yes="", run=None: run() or True
        for bad in ({**good[0], "name": "a b"}, {**good[0], "address": 70000}, {**good[0], "data_type": "int32"}, {**good[0], "value": 1}, {"name": "x"}, "x"):
            self.assertTrue(call([bad])[1], bad)
        self.assertFalse(kept)
        self.assertIn("missing", call([{k: v for k, v in good[0].items() if k != "word_order"}])[0])
        rows = [(48, 0, "", "1"), (49, 16256, "", ""), (50, 0, "", "1")]
        self.assertEqual([console.order_of(rows), console.order_of(rows[:1]), console.order_of([(0, 17254, "230.5", "")] * 2)], ["CDAB", "", "ABCD"])
        self.host.word_order["COM5", 1] = "CDAB"
        self.assertIn("must be CDAB", call([{**good[0], "word_order": "ABCD"}])[0])                 # an AI guessed it with a real meter
        model[0] = "Selec MFM384"
        text, failed = call([{"name": "Total_kW", "register": "input", "address": 48, "data_type": "float32", "word_order": "CDAB", "unit": "kW"}])         # an AI took the power factor for kW
        self.assertTrue(failed)
        self.assertIn("48 is PF1", text)
        self.assertIn("42 = Total kW", text)
        self.assertFalse(kept)
        work.allow = lambda *_a, **_k: self.fail("a checked list needs no question")
        text, failed = call(good)
        self.assertFalse(failed, text)
        self.assertIn("Saved without a question", text)
        self.assertRegex(text, r"Total_kWh +58 +kWh")
        self.assertIn("now recorded for 10 minutes", text)
        self.assertEqual([t["name"] for t in work.samples["modbus_COM5"].tags], ["Voltage_L1_N", "Total_kWh"])
        self.assertEqual(kept[0][0]["baud"], 9600)
        self.assertEqual([t["data_type"] for t in kept[0][1]], ["float32_le", "float32_le"])
        text = call([{**good[0], "name": "V_phase_1"}])[0]                        # the same register under another name
        self.assertIn("address 0 is Voltage_L1_N", text)
        self.assertIn("Nothing new to save", text)
        self.assertEqual(len(kept), 1)
        text, failed = self.ask("gateway_format", connection="modbus_COM5", deployment_id="D1", gateway_id="G1")
        self.assertFalse(failed, text)
        body = json.loads(text[text.index("{"):text.index("}\n}") + 3])
        self.assertEqual(body, {"deployment_id": "D1", "gateway_id": "G1", "data": {"Voltage_L1_N": 230.5, "Total_kWh": 12.0}})
        self.assertRegex(text, r"Total_kWh +1 +04 +58 +Float32 +CDAB +kWh +cumulative")
        self.assertIn('"machine_id": "M1"', self.ask("gateway_format", machine_id="M1")[0])

    def test_a_known_model_without_a_proven_word_order_still_asks(self):
        work, asked = self.link.work, []
        work.save, work.allow = lambda p, tags: self.fail("saved"), lambda q, stopped, yes="", run=None: asked.append(q) or False
        self.host.device = ("COM5", 1, 9600, "N")
        text, failed = self.ask("save_tags", where="COM5", device_id=1, model="PM2230", source="list", tags=[{"name": "Frequency", "register": "holding", "address": 3109, "data_type": "float32", "word_order": "ABCD", "unit": "Hz"}])
        self.assertTrue(failed)
        self.assertIn("word order is not proven", asked[0])

    def test_register_lists_come_from_the_manual(self):
        text, failed = self.ask("known_registers", model="selec mfm384-c")
        self.assertFalse(failed, text)
        self.assertRegex(text, r"(?m)^42 +Total kW +kW +instantaneous$")
        self.assertIn("no register list", self.ask("known_registers", model="Other 99")[0])
        reg = cn.device_registers
        for label, address, what, unit in (("Schneider EM6400NG", 3059, "Active Power Total", "kW"), ("PM2230", 3109, "Frequency", "Hz"), ("PM2120", 3075, "Apparent Power Total", "kVA"), ("PM2120", 3025, "Voltage L-L Avg", "V"),
                                           ("Delta DPM-C520", 0x10E, "Voltage L-L Avg", "V"), ("DPM-C520", 0x126, "Current Avg", "A"), ("DPM-C520", 0x154, "Apparent power total", "kVA"), ("DPM-C520", 0x15A, "Apparent power C", "kVA"),
                                           ("Delta DTB4848", 4096, "Process value (PV)", None), ("Omron E5CC", 8192, "PV", None), ("Fuji PXR4", 1000, "Process value (PV)", None),
                                           ("Rish Master 3440", 0x1A, "VAR2", "VAr"), ("RM3440", 0x22, "PF3", ""), ("Siemens PAC3200", 29, "Active Power c", "W"), ("PAC3200", 41, "Power Factor c", ""), ("PAC3200", 11, "Voltage Vc-a", "V"),
                                           ("Autonics TK4S", 1003, "Set value (SV)", None), ("Autonics TM4", 1018, "CH4 Present value (PV)", None), ("TM2", 1006, "CH2 Present value (PV)", None),
                                           ("Autonics CT6M", 1003, "Present value of counter / timer", ""), ("Yokogawa UT35A", 2002, "PV_L1, process value", None)):
            self.assertEqual(reg.find(label).rows[address][:2], (what, unit), label)
        self.assertEqual(reg.wrong(reg.find("E5CC"), "holding", 8192, "int16", "C"), "")
        self.assertIsNone(reg.find("EM6400"))                                       # the old EM6400 has another list
        self.assertIn("45 to 65 Hz", self.ask("known_registers", model="EM6400NG")[0])
        for d in reg.DEVICES:
            self.assertIn("https://", d.source)

    def test_a_correction_by_the_engineer_is_kept(self):
        self.ask("note_step", step="JSON for the gateway", result="corrected", how_solved="data instead of parameters")
        self.assertIn("CORRECTED  JSON for the gateway | right: data instead of parameters", self.link.work.steps_text())

    def test_a_serial_device_counts_as_seen(self):
        self.addCleanup(setattr, console, "serial", console.serial)
        self.addCleanup(setattr, console, "regs", console.regs)
        console.serial = lambda host, port, say, stopped: say("Found at 9600 baud, parity None, 8 data bits, 1 stop bit:")
        console.regs = lambda host, args, say, stopped: say("COM5, ID 1, input registers 40-90: 5 of 51 are not 0.")
        self.ask("find_serial_device", com_port="COM5")
        self.assertIn("answered at 9600 baud", self.link.work.steps_text())
        self.ask("read_registers", where="COM5", device_id=1)
        self.assertIn("COM5: registers read", self.link.work.steps_text())
        self.assertNotIn("has not yet seen", self.ask("note_step", step="Meter", result="worked")[0])

    def test_the_steps_noted_and_what_protoprobe_saw(self):
        text = self.ask("note_step", step="Connection test in GX Works3", result="stuck", screen_said="Enter the security key. Password: hunter2")[0]
        self.assertIn("Only the machine's owner", text)
        self.assertIn("has not yet seen a PLC answer", self.ask("note_step", step="Project read", result="worked")[0])
        said = self.link.work.steps_text()
        self.assertIn("nothing yet: no PLC answered", said)
        self.assertIn("Still stuck: Connection test in GX Works3", said)
        self.assertNotIn("hunter2", said)
        self.assertTrue(self.ask("note_step", step="x", result="fine")[1])
        self.ask("read_values", connection="Press Acme")
        self.assertNotIn("has not yet seen", self.ask("note_step", step="connection test in GX Works3", result="solved", how_solved="Connection via HUB")[0])
        said = self.link.work.steps_text()
        self.assertIn("2 of 2 values read", said)
        self.assertIn("Nothing is noted as still stuck", said)
        self.link.stop()
        with open(self.link.log_path, encoding="utf-8") as f:
            self.assertIn("solved by: Connection via HUB", f.read())

    @unittest.skipUnless(made.NODE, "Node.js is not installed")
    def sent(self, data, **more):
        return json.dumps({"deployment_id": "DP_1", "gateway_id": "GW_1", "data": data, **more})

    def test_sent_data_against_the_saved_tags_and_the_device(self):
        conns = {"Meter": Conn("Meter")}
        conns["Meter"].tags = [{"name": "V1", "output": "Voltage", "unit": "V", "calc": "instantaneous"}, {"name": "Total_kWh", "calc": "cumulative", "unit": "kWh"}, {"name": "Current", "unit": "A"}]
        self.host.connections, self.host.read = lambda: conns, lambda c, tags: ({"V1": 230.0, "Total_kWh": 1250.0}, None)
        text, failed = self.ask("check_sent_data", message=self.sent({"voltage": 23.0, "Total_kWh": 12.5, "Current": None}, timestamp=1), connection="Meter", deployment_id="DP_1", gateway_id="GW_2")
        self.assertFalse(failed, text)
        for part in ('Sent as "voltage", expected "Voltage"', 'WRONG  gateway_id: Sent "GW_1", expected "GW_2"', "100 times different", "Empty in 1 of 1", "outside the standard form: timestamp".replace("outside", "Fields outside"), "OK  deployment_id", "the saved tags of Meter"):
            self.assertIn(part, text)
        text, failed = self.ask("check_sent_data", message=self.sent({"Voltage": 230.2, "Total_kWh": 1250.0, "Current": 4.1}), connection="Meter")
        self.assertFalse(failed, text)
        self.assertIn("0 wrong, 0 to check", text)
        self.assertIn("Sent data checked", self.link.work.steps_text())

    def test_sent_data_of_the_screen_hides_its_ids(self):
        self.assertIn("No message yet", self.ask("check_sent_data")[0])
        self.now["sent"] = {"messages": sc.parse(self.sent({"Speed": "error"})), "expected": {"ids": {"deployment_id": "DP_1", "gateway_id": "GW_SECRET", "machine_id": ["M_SECRET"]}, "tags": {"Speed": {"type": "", "unit": "", "min": None, "max": None}}}}
        text, failed = self.ask("check_sent_data")
        self.assertFalse(failed, text)
        self.assertIn("WRONG  gateway_id", text)
        self.assertIn("Text instead of a number", text)
        for never in ("GW_1", "DP_1", "SECRET"):
            self.assertNotIn(never, text)

    def test_the_log_of_the_log_lab(self):
        text, failed = self.ask("check_log")
        self.assertTrue(failed)
        self.assertIn("Open logs", text)
        path, signals, empty = os.path.join(self.folder, "raw.csv"), {}, set()
        with open(path, "w", encoding="utf-8") as f:
            f.write("gateway_id,time,kwh_m1,kw_m1,kwh_m2,spare\n")
            for i in range(400):
                bad = i in (50, 90, 91)
                f.write(f"GW_SECRET_1,2026-01-05 {8 + i // 360:02d}:{i // 6 % 60:02d}:{i % 6 * 10:02d},{0 if i == 200 else 5000 + i},{'' if bad else 20 + i % 7},{'error' if 250 <= i < 340 else 900 + i},\n")
        log_data.load(path, signals, empty=empty)
        self.now["log"] = {"signals": signals, "empty": empty}
        text, failed = self.ask("check_log")
        self.assertFalse(failed, text)
        for part in ("kw_m1: Single readings failed: 3 of 400", "kwh_m1: A running total that falls to 0", "kwh_m2: No reading at all from", "spare: Never had a reading"):
            self.assertIn(part, text)
        self.assertNotIn("SECRET", text)
        self.assertEqual(text.count("WRONG  "), 2)
        text, _failed = self.ask("check_log", only="kwh_m2")
        self.assertNotIn("Single readings", text)
        self.assertTrue(self.ask("check_log", only="nothing")[1])

    def test_a_token_of_a_pasted_request_is_not_in_the_log(self):
        seen = []
        self.link.on_event = lambda kind, text: seen.append(text)
        body = "POST /in?token=LEAK1 HTTP/1.1\nAuthorization: Bearer LEAK2\nX-Api-Key: LEAK3\nContent-Type: application/json\n\n" + self.sent({"V": 1}, password="LEAK4 x", api_key=555123)
        text, failed = self.ask("check_sent_data", message=body)
        self.assertFalse(failed, text)
        with open(self.link.log_path, encoding="utf-8") as f:
            log = f.read()
        for never in ("LEAK", "555123"):
            self.assertNotIn(never, log + text + "".join(seen))
        self.assertIn("application/json", log)
        self.assertTrue(self.ask("check_sent_data", message="{ not json")[1])

    def test_the_gateway_flow_without_its_code(self):
        self.now["flow"] = os.path.join(self.folder, "flow.json")
        with open(self.now["flow"], "w") as f:
            json.dump(made.flow(config="// " + SECRET + "\nvar d = 'DP_ACME_001'; flow.set('cfg', {start_kw: 500, mqtt_on: false}); return null;"), f)
        text, failed = self.ask("gateway_check")
        self.assertFalse(failed, text)
        for part in ("L1_M1_kW", "no saved tag", "deployment ID: one", "MQTT outputs: 1", "mqtt_on is false"):
            self.assertIn(part, text)
        for never in (SECRET, "DP_ACME", "start_kw", "flow.get", "500"):
            self.assertNotIn(never, text)

    def test_the_log_has_what_went_out(self):
        text = self.ask("overview")[0]
        self.link.stop()
        with open(self.link.log_path, encoding="utf-8") as f:
            log = f.read()
        self.assertIn("asks: overview", log)
        self.assertIn(text, log)
        self.assertIn("off", log.splitlines()[-2])


class Link(Case):
    def test_off_wrong_key_and_stop(self):
        path = self.link.key_path
        self.assertEqual(pc.ask("overview", {}, path=path), (pc.OFF, True))
        self.link.start(cn.Mask())
        self.assertFalse(pc.ask("overview", {}, path=path)[1])
        with open(path) as f:
            k = json.load(f)
        bad = os.path.join(self.folder, "bad.json")
        with open(bad, "w") as f:
            json.dump({**k, "key": "x"}, f)
        before = self.link.count
        self.assertTrue(pc.ask("overview", {}, path=bad)[1])
        self.assertEqual(self.link.count, before)
        self.host.scan = lambda addresses, say, stopped: [time.sleep(0.02) for _ in iter(stopped, True)] and {"devices": []}
        got = []
        t = threading.Thread(target=lambda: got.append(pc.ask("find_devices", {}, path=path)))
        t.start()
        time.sleep(0.4)
        self.assertIn("still busy", pc.ask("overview", {}, path=path)[0])
        self.assertIn("1.065T", pc.ask("plc_software", {"plc_model": "FX5UJ-24MT"}, path=path)[0])           # written answers do not wait
        self.assertFalse(got)
        self.link.stop_question()
        t.join(5)
        self.assertIn("The engineer stopped", got[0][0])
        held = []                                                                                   # the AI gives up: the search ends too
        t = threading.Thread(target=lambda: pc.ask("find_devices", {}, path=path, hold=held.append))
        t.start()
        time.sleep(0.4)
        held[0].shutdown(socket.SHUT_RDWR)
        t.join(5)
        end = time.time() + 5
        while time.time() < end and self.link.turn.locked():
            time.sleep(0.02)
        self.assertFalse(pc.ask("overview", {}, path=path)[1])
        self.link.stop()
        self.assertFalse(os.path.exists(path))
        self.assertEqual(pc.ask("overview", {}, path=path), (pc.OFF, True))

    def test_the_program_an_ai_application_starts(self):
        self.link.key_path = os.path.join(self.folder, "connector.json")
        self.link.start(cn.Mask(["Acme"]))
        meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": pc.MODERN, "io.modelcontextprotocol/clientCapabilities": {}}}
        asks = [{"id": 0, "method": "server/discover", "params": meta}, {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "Made-up AI", "version": "1"}}},
                {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"}, {"id": "a", "method": "tools/call", "params": {"name": "overview", "arguments": {}}}]
        p = subprocess.Popen([sys.executable, "-B", pc.__file__], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "PROTOPROBE_HOME": self.folder})
        self.addCleanup(p.stdout.close)

        def talk(*messages, answers):
            for m in messages:
                p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
            p.stdin.flush()
            got = [json.loads(p.stdout.readline()) for _ in range(answers)]
            return {g["id"]: g.get("result", g.get("error")) for g in got}
        got = talk(*asks, answers=4)
        self.assertEqual(got[0]["supportedVersions"], [pc.MODERN])
        self.assertEqual(got[1]["protocolVersion"], "2025-06-18")
        self.assertEqual({t["name"] for t in got[2]["tools"]}, ct.NAMES)
        self.assertFalse(got["a"]["isError"])
        self.assertIn("Press NAME1", got["a"]["content"][0]["text"])
        got = talk({"id": 5, "method": "tools/call", "params": {"name": "write_plc", "arguments": {}}}, {"id": 6, "method": "resources/list"}, {"id": 7, "method": "tools/list", "params": meta},
                   {"id": 8, "method": "ping"}, {"id": 9, "method": "tools/list", "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01"}}}, answers=5)
        self.assertEqual((got[5]["code"], got[6]["code"], got[7]["resultType"], got[8], got[9]["code"]), (-32602, -32601, "complete", {}, -32022))
        with open(self.link.log_path, encoding="utf-8") as f:
            self.assertIn("Made-up AI asks: overview", f.read())
        p.stdin.close()
        self.assertEqual(p.wait(10), 0)


class Window(unittest.TestCase):
    def test_switch_on_ask_and_off(self):
        import tkinter as tk
        import protoprobe as pp
        saved, home = tk._default_root, os.environ.get("PROTOPROBE_HOME")
        tk._default_root = None
        self.addCleanup(setattr, tk, "_default_root", saved)                # other tests in the same process still use theirs
        os.environ["PROTOPROBE_HOME"] = tempfile.mkdtemp()
        self.addCleanup(lambda: os.environ.pop("PROTOPROBE_HOME") if home is None else os.environ.update(PROTOPROBE_HOME=home))
        try:
            app = pp.App()
        except tk.TclError as exc:
            tk._default_root = saved
            self.skipTest(f"no display: {exc}")
        try:
            w = app.show_connector()
            self.assertIs(app.show_connector(), w)
            self.assertEqual(w.state_label.cget("text"), "Off")
            w.toggle()
            self.assertEqual(app.status_labels["connector"].cget("text"), "AI connector ON")
            self.assertFalse(pc.ask("help", {"question": "how do I connect an FX5U"})[1])
            text, failed = pc.ask("overview", {})                                    # the app's own host answers
            self.assertFalse(failed, text)
            end = time.time() + 3
            while time.time() < end and "overview" not in w.out.get("1.0", "end"):
                app.update()
                time.sleep(0.02)
            self.assertIn("No saved connection yet", w.out.get("1.0", "end"))
            self.assertIn("asks: overview", app.problem_text())
            entry = json.loads(w.setup())["mcpServers"]["protoprobe"]
            self.assertTrue(os.path.isfile(entry["args"][-1]))
            self.assertTrue(os.path.isfile(entry["command"]))
            import tomllib
            self.assertEqual(tomllib.loads(w.setup("toml"))["mcp_servers"]["protoprobe"], entry)
            for press, want in (("Open", True), ("No", False)):                     # the question waits for the button
                got = []
                t = threading.Thread(target=lambda: got.append(w.allow("The AI asks to open X.", lambda: False, 5)))
                t.start()
                end = time.time() + 4
                while time.time() < end and w.ask_row is None:
                    app.update()
                    time.sleep(0.02)
                next(b for b in w.ask_row.winfo_children() if b.cget("text") == press).invoke()
                t.join(3)
                self.assertEqual(got, [want])
                self.assertIsNone(w.ask_row)
            self.assertIsNone(w.allow("nobody answers", lambda: False, 0.2))
            pc.ask("note_step", {"step": "A step", "result": "worked"})
            self.assertIn("SETUP STEPS", app.problem_text())
            w.destroy()
            self.assertTrue(app.connector.on)
            app._on_close()
            self.assertEqual(pc.ask("overview", {}), (pc.OFF, True))
        finally:
            try:
                app.destroy()
            except tk.TclError:
                pass
            gc.collect()


if __name__ == "__main__":
    unittest.main()
