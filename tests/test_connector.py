"""The AI connector: what goes out, what never does, and the small program in between. Made-up devices, project and capture; nothing leaves this PC."""
import gc
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import ask  # noqa: E402
import capture  # noqa: E402
import connector as cn  # noqa: E402
import connector_tools as ct  # noqa: E402
import console  # noqa: E402
import help_content  # noqa: E402
import project_files as pf  # noqa: E402
import protoprobe_connector as pc  # noqa: E402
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


class Tools(Case):
    def test_every_tool_is_there_and_only_reads(self):
        self.assertEqual({n[3:] for n in dir(cn.Work) if n.startswith("do_")}, ct.NAMES)
        for t in ct.TOOLS:
            self.assertTrue(t["annotations"]["readOnlyHint"], t["name"])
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

    @unittest.skipUnless(made.NODE, "Node.js is not installed")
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
