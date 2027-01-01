"""The Test lab: tool detection, process handling (stand-in program), the simulated PLC (real sockets on loopback, decoded with the real driver), the lab copy of a flow,
the MQTT guards (fake client) and the screens. Nothing here starts a real Node-RED / Mosquitto / Grafana."""
import gc
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import lab  # noqa: E402
from drivers.base_driver import BaseDriver  # noqa: E402


class Finding(unittest.TestCase):
    def test_path_and_windows_folders(self):
        self.assertEqual(lab.find_tool("nodered", which=lambda n: "/usr/bin/node-red"), "/usr/bin/node-red")
        env = {"ProgramFiles": r"C:\PF", "APPDATA": r"C:\Users\x\AppData\Roaming"}
        want = os.path.join(r"C:\PF", "mosquitto", "mosquitto.exe")
        self.assertEqual(lab.find_tool("mosquitto", which=lambda n: None, exists=lambda p: p == want, env=env, platform="win32"), want)
        self.assertEqual(lab.find_tool("grafana", which=lambda n: None, exists=lambda p: False, env=env, platform="win32"), "")

    def test_status_says_when_a_port_already_answers(self):
        st = lab.status_of("nodered", finder=lambda n: "", port_check=lambda h, p: True)
        self.assertEqual((st["installed"], st["port_open"]), (False, True))

    def test_files_written_for_each_tool_bind_to_this_laptop(self):
        with tempfile.TemporaryDirectory() as d:
            cmd, cwd, env = lab.prepare("nodered", d, "node-red")
            self.assertEqual(cmd[0], "node-red")
            with open(os.path.join(d, "nodered", "settings.js"), encoding="utf-8") as f:
                self.assertIn('uiHost: "127.0.0.1"', f.read())
            lab.prepare("mosquitto", d, "mosquitto")
            with open(os.path.join(d, "mosquitto", "mosquitto.conf"), encoding="utf-8") as f:
                self.assertIn("listener 1883 127.0.0.1", f.read())
            _, home, genv = lab.prepare("grafana", d, os.path.join("x", "grafana", "bin", "grafana-server.exe"))
            self.assertEqual(genv["GF_SERVER_HTTP_ADDR"], "127.0.0.1")
            self.assertEqual(genv["GF_ANALYTICS_REPORTING_ENABLED"], "false")


class Processes(unittest.TestCase):
    def test_start_stop_only_what_we_started(self):
        with tempfile.TemporaryDirectory() as d:
            p = lab.Processes()
            self.addCleanup(p.stop_all)
            self.assertEqual(p.start("x", [sys.executable, "-c", "import time; time.sleep(30)"], d, None, os.path.join(d, "x.log")), "")
            self.assertTrue(p.running("x"))
            self.assertEqual(p.start("x", ["whatever"], d), "already running")
            p.stop("x")
            self.assertFalse(p.running("x"))
            self.assertIn("could not start", p.start("y", ["/no/such/program"], d))
            p.stop("never-started")                                       # no error


class Hidden(unittest.TestCase):
    def test_children_start_without_a_console_window_and_stop_with_their_tree(self):
        import protoprobe as pp
        seen, killed = {}, []

        class P:
            pid = 77

            def poll(self):
                return None

            def terminate(self):
                seen["terminated"] = True

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        def popen(cmd, **kw):
            seen.update(kw)
            return P()
        with tempfile.TemporaryDirectory() as d:
            p = lab.Processes(popen=popen, hidden_kwargs=pp.hidden_subprocess_kwargs("win32"), kill_tree=killed.append)
            self.assertEqual(p.start("n", ["node-red.cmd"], d, None, os.path.join(d, "n.log")), "")
            self.assertEqual(seen["creationflags"], 0x08000000)            # CREATE_NO_WINDOW
            self.assertEqual(seen["startupinfo"].wShowWindow, 0) if "startupinfo" in seen else None
            real = sys.platform
            try:
                sys.platform = "win32"
                p.stop("n")
            finally:
                sys.platform = real
            self.assertEqual(killed, [77])                                  # the whole tree, not just the .cmd wrapper

    def test_lab_screen_hands_the_hidden_flags_to_its_processes(self):
        import protoprobe as pp
        import lab_screen
        with open(lab_screen.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("hidden_kwargs=protoprobe.hidden_subprocess_kwargs()", src)


class AppWindow(unittest.TestCase):
    ENV = {"ProgramFiles(x86)": r"C:\PF86", "ProgramFiles": r"C:\PF", "LOCALAPPDATA": r"C:\L"}

    def test_edge_then_chrome_then_none(self):
        edge = os.path.join(r"C:\PF86", "Microsoft", "Edge", "Application", "msedge.exe")
        cmd = lab.app_window_command("http://127.0.0.1:1880", "win32", exists=lambda p: p == edge, env=self.ENV)
        self.assertEqual(cmd[:2], [edge, "--app=http://127.0.0.1:1880"])
        chrome = os.path.join(r"C:\PF", "Google", "Chrome", "Application", "chrome.exe")
        self.assertEqual(lab.app_window_command("http://x", "win32", exists=lambda p: p == chrome, env=self.ENV)[0], chrome)
        self.assertIsNone(lab.app_window_command("http://x", "win32", exists=lambda p: False, env=self.ENV))
        self.assertIsNone(lab.app_window_command("http://x", "linux"))

    def test_open_page_falls_back_to_the_default_browser(self):
        opened = []
        self.assertEqual(lab.open_page("http://127.0.0.1:1880", popen=lambda c: None, opener=opened.append, platform="linux"), "browser")
        self.assertEqual(opened, ["http://127.0.0.1:1880"])
        started = []
        edge = os.path.join(r"C:\PF86", "Microsoft", "Edge", "Application", "msedge.exe")
        self.assertEqual(lab.open_page("http://u", popen=started.append, opener=opened.append, platform="win32", exists=lambda p: p == edge, env=self.ENV), "app")
        self.assertEqual(len(started), 1)


class Sim(unittest.TestCase):
    def ask(self, port, fn, start, count, unit=1):
        s = socket.create_connection(("127.0.0.1", port), 2)
        s.settimeout(1.0)
        s.sendall(struct.pack(">HHHBBHH", 7, 0, 6, unit, fn, start, count))
        try:
            data = s.recv(300)
        except socket.timeout:
            data = b""                                                   # a silent device
        s.close()
        return data

    def test_reads_answer_with_decodable_values_and_writes_are_refused(self):
        sim = lab.SimPLC(0, clock=lambda: 1000.0)
        sim.t0 = 1000.0 - 10.0                                            # 10 s in
        port = sim.start()
        try:
            self.assertEqual(sim.srv.getsockname()[0], "127.0.0.1")        # this laptop only
            r = self.ask(port, 3, 0, 6)
            self.assertEqual(r[:2], b"\x00\x07")
            regs = list(struct.unpack(">6H", r[9:21]))
            self.assertEqual(BaseDriver.decode_value(regs[0:1], "uint16"), round(1000 * 10 / 30))
            self.assertEqual(BaseDriver.decode_value(regs[2:4], "uint32"), 5)                    # 10 s / 2 s
            flow = BaseDriver.decode_value(regs[4:6], "float32_le")
            self.assertAlmostEqual(flow, 5 + 5 * __import__("math").sin(2 * 3.141592653589793 * 10 / 120), places=4)
            self.assertEqual(self.ask(port, 4, 0, 1)[7:9], b"\x04\x02")
            for fn in (5, 6, 15, 16):                                       # no write exists, even in the simulator
                w = self.ask(port, fn, 0, 1)
                self.assertEqual(w[7], fn | 0x80)
            self.assertEqual(self.ask(port, 3, 0, 0)[8], 3)                 # illegal data value
            self.assertEqual(self.ask(port, 3, 0, 1, unit=9), b"")         # another unit: silent
        finally:
            sim.stop()
        self.assertFalse(sim.running())

    def test_spec_matches_what_is_served(self):
        iface, tags = lab.sim_connection_spec(1502)
        self.assertEqual(iface["ip"], "127.0.0.1")
        self.assertEqual(len(tags), len(lab.SIM_TAGS))
        self.assertTrue(all(t["name"].startswith("Sim_") for t in tags))      # a simulated value is never mistaken for a real tag


FLOW = [
    {"id": "t", "type": "tab", "label": "Press (Modbus 10.0.0.20)", "info": "Generated"},
    {"id": "r", "type": "tcp request", "server": "10.0.0.20", "port": "502"},
    {"id": "m", "type": "mqtt out", "broker": "b"},
    {"id": "b", "type": "mqtt-broker", "broker": "REPLACE_WITH_AWS_IOT_ENDPOINT", "port": "8883", "tls": "c", "usetls": True, "clientid": "REPLACE_WITH_UNIQUE_CLIENT_ID"},
    {"id": "c", "type": "tls-config", "name": "AWS IoT certificates"},
]


class LabCopy(unittest.TestCase):
    def test_lab_copy_reaches_only_this_laptop_and_the_original_is_untouched(self):
        before = json.dumps(FLOW)
        out = lab.lab_copy(FLOW, 1502)
        self.assertEqual(json.dumps(FLOW), before)
        by = {n["type"]: n for n in out}
        self.assertEqual((by["tcp request"]["server"], by["tcp request"]["port"]), ("127.0.0.1", "1502"))
        self.assertEqual((by["mqtt-broker"]["broker"], by["mqtt-broker"]["port"], by["mqtt-broker"]["usetls"]), ("127.0.0.1", "1883", False))
        self.assertTrue(by["mqtt-broker"]["clientid"].startswith("protoprobe-lab-"))
        self.assertTrue(by["tab"]["label"].startswith("[LAB - SIMULATION]"))
        self.assertNotIn("tls-config", by)
        self.assertNotIn("AWS", json.dumps(out))
        self.assertTrue(lab.assert_local(out))

    def test_anything_that_could_reach_outside_is_refused(self):
        for bad in ({"type": "tcp request", "server": "10.0.0.20"}, {"type": "mqtt-broker", "broker": "broker.example.com"}, {"type": "exec"}, {"type": "http request"}):
            with self.assertRaises(lab.NotLocal):
                lab.assert_local([bad])
        with self.assertRaises(lab.NotLocal):
            lab.lab_copy(FLOW + [{"id": "x", "type": "http request"}])


class Fake:
    def __init__(self, ok=True):
        self.ok, self.published, self.subscribed = ok, [], []
        self.on_connect = self.on_message = None

    def connect(self, host, port, keepalive):
        self.host = host

    def loop_start(self):
        if self.on_connect:
            self.on_connect(self, None, {}, 0 if self.ok else 5)

    def subscribe(self, t):
        self.subscribed.append(t)

    def publish(self, t, p, qos=0):
        self.published.append((t, p))

        class M:
            topic, payload = t, p.encode()
        self.on_message(self, None, M)

    def loop_stop(self):
        pass

    def disconnect(self):
        pass


class Mqtt(unittest.TestCase):
    def test_guards(self):
        self.assertTrue(lab.can_publish("127.0.0.1", "protoprobe-lab/test")[0])
        self.assertFalse(lab.can_publish("broker.example.com", "protoprobe-lab/test")[0])
        self.assertFalse(lab.can_publish("127.0.0.1", "HyperGrid/DP/GW/data")[0])
        self.assertFalse(lab.can_publish("127.0.0.1", "protoprobe-lab/#")[0])

    def test_listen_and_local_test_publish(self):
        f = Fake()
        r = lab.mqtt_probe("127.0.0.1", 1883, "protoprobe-lab/#", 0, ("protoprobe-lab/test", "hello"), client_factory=lambda: f)
        self.assertTrue(r["connected"] and r["published"])
        self.assertEqual(r["messages"], [("protoprobe-lab/test", "hello")])

    def test_a_real_broker_is_listen_only_and_never_published_to(self):
        f = Fake()
        r = lab.mqtt_probe("broker.example.com", 1883, "#", 0, ("protoprobe-lab/test", "x"), client_factory=lambda: f)
        self.assertIn("only published to a broker on this laptop", r["error"])
        self.assertEqual(f.published, [])
        f2 = Fake()
        r2 = lab.mqtt_probe("broker.example.com", 1883, "x/#", 0, None, client_factory=lambda: f2)
        self.assertTrue(r2["connected"])
        self.assertEqual(f2.published, [])

    def test_refused_connection_in_words(self):
        r = lab.mqtt_probe("127.0.0.1", 1883, "x", 0, None, client_factory=lambda: Fake(ok=False))
        self.assertIn("refused", r["error"])


class PortLook(unittest.TestCase):
    def test_all_ports_are_asked_at_the_same_time(self):
        import time
        import types
        from unittest import mock
        import lab_screen
        fake = types.SimpleNamespace(ports={}, _looking=True)
        with mock.patch.object(lab, "port_open", side_effect=lambda h, p: time.sleep(0.3) or p == 1883):
            t0 = time.perf_counter()
            lab_screen.LabScreen.look(fake)
        self.assertLess(time.perf_counter() - t0, 0.9)
        self.assertTrue(fake.ports["mosquitto"] and not fake.ports["nodered"])
        self.assertFalse(fake._looking)


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.tk, self.pp = tk, pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")

    def tearDown(self):
        self.app.screens["lab"].stop_all()
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def test_screen_in_sidebar_missing_tools_are_said_in_words(self):
        scr = self.app.screens["lab"]
        self.assertIn("lab", self.app.nav_buttons)
        scr.base = lambda: tempfile.mkdtemp()
        scr.finder = lambda n: ""
        scr.refresh()
        self.assertIn("not found", scr.rows["nodered"]["status"].cget("text"))
        self.assertEqual(str(scr.rows["nodered"]["start"].cget("state")), "disabled")
        self.assertEqual(str(scr.rows["nodered"]["setup"].cget("state")), "normal")       # "Set up for me" is offered
        self.assertEqual(scr.start("nodered"), "not found")
        self.assertIn("npm install", scr.log.get("1.0", "end"))
        self.assertIn("Set up for me", scr.log.get("1.0", "end"))

    def test_mqtt_works_without_mosquitto_through_the_built_in_broker(self):
        scr = self.app.screens["lab"]
        scr.base = lambda: tempfile.mkdtemp()
        scr.finder = lambda n: ""
        self.assertIn("built-in broker ready", (scr.refresh(), scr.rows["mosquitto"]["status"].cget("text"))[1])
        self.assertEqual(str(scr.rows["mosquitto"]["start"].cget("state")), "normal")          # Start is possible with nothing installed
        orig = lab.MQTT_PORT
        import lab_broker
        real = lab_broker.LabBroker
        lab_broker.LabBroker = lambda port: real(0)                                              # a free port: never the real 1883 in a test
        try:
            self.assertIsNone(scr.start("mosquitto"))
            self.assertTrue(scr.broker.running())
            self.assertIn("running: built-in broker", scr.rows["mosquitto"]["status"].cget("text"))
            r = lab.mqtt_probe("127.0.0.1", scr.broker.port, "protoprobe-lab/#", 1.0, ("protoprobe-lab/test", "hi"))
            self.assertTrue(r["connected"], r)
            self.assertEqual(r["messages"], [("protoprobe-lab/test", "hi")])
            scr.stop("mosquitto")
            self.assertIsNone(scr.broker)
        finally:
            lab_broker.LabBroker = real
            scr.stop_all()

    def test_set_up_for_me_asks_first_and_reports_in_words(self):
        scr = self.app.screens["lab"]
        scr.base = lambda: tempfile.mkdtemp()
        scr.finder = lambda n: ""
        asked = []
        self.assertEqual(scr.setup("nodered", ask=lambda t: (asked.append(t), False)[1]), "declined")
        self.assertIn("npm registry", asked[0])
        self.assertNotIn("nodered", scr.setting_up)                                              # nothing happens without a yes
        import lab_setup
        real = lab_setup.setup_nodered

        def boom(base, say):
            say("Installing...")
            raise lab_setup.SetupError("no internet")
        lab_setup.setup_nodered = boom
        try:
            self.assertIsNone(scr.setup("nodered", ask=lambda t: True, sync=True))
            scr._tick()
        finally:
            lab_setup.setup_nodered = real
        text = scr.log.get("1.0", "end")
        self.assertIn("could not be set up. no internet", text)
        self.assertNotIn("nodered", scr.setting_up)

    def test_page_opens_by_itself_once_the_program_answers(self):
        scr = self.app.screens["lab"]
        opened = []
        scr.opener = opened.append
        scr.say = lambda t: None
        scr.pending_open["nodered"] = time.time()
        scr.procs.running = lambda n: True
        real = lab.port_open
        try:
            lab.port_open = lambda h, p, timeout=0.4: False
            scr._tick()
            self.assertEqual(opened, [])                                     # not yet
            lab.port_open = lambda h, p, timeout=0.4: True
            scr._tick()
            scr._tick()
        finally:
            lab.port_open = real
        self.assertEqual(opened, [scr.tabs_window.start()])                  # once only: the Lab window

    def test_simulated_plc_becomes_a_connection_that_reads(self):
        scr = self.app.screens["lab"]
        scr.sim_port.set("0")
        self.assertIsNone(scr.toggle_sim())
        try:
            name = scr.add_sim_connection()
            conn = self.app.connections[name]
            self.assertEqual(conn.protocol, "modbus_tcp")
            self.assertEqual(conn.interface["ip"], "127.0.0.1")
            self.assertEqual(conn.interface["port"], scr.sim.port)
            import protoprobe as pp
            res = pp.read_tags_once(conn, conn.tags[:2])
            self.assertEqual(set(res), {"Sim_Speed", "Sim_Temp"})
            self.assertTrue(all(v[1] is None for v in res.values()), res)
        finally:
            scr.stop_sim()

    def test_node_red_screen_offers_a_lab_flow_that_stays_local(self):
        node = self.app.screens["nodered"]
        node.result = {"flow": [dict(n) for n in FLOW]}
        node.lab_btn.configure(state="normal")
        self.assertIsNone(node.copy_lab_flow())
        out = json.loads(self.app.clipboard_get())
        self.assertTrue(lab.assert_local(out))
        self.assertIn("LAB flow copied", node.status.cget("text"))
        node.result = {"flow": FLOW + [{"id": "x", "type": "exec"}]}
        self.assertIn("exec", node.copy_lab_flow())


if __name__ == "__main__":
    unittest.main()


class DashboardDefault(unittest.TestCase):
    def test_address_is_remembered_when_pressed_and_env_is_a_fallback(self):
        import prefs
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "prefs.json")
            old = os.environ.pop("PROTOPROBE_DASHBOARD", None)
            try:
                self.assertEqual(prefs.dashboard_default(path), "")
                os.environ["PROTOPROBE_DASHBOARD"] = " http://dash.example:3000 "
                self.assertEqual(prefs.dashboard_default(path), "http://dash.example:3000")
                prefs.remember_dashboard(path, "http://typed.example:3000")
                self.assertEqual(prefs.dashboard_default(path), "http://typed.example:3000")      # the typed one wins
                prefs.remember_dashboard(path, "")                                                   # an empty box never erases it
                self.assertEqual(prefs.dashboard_default(path), "http://typed.example:3000")
            finally:
                os.environ.pop("PROTOPROBE_DASHBOARD", None)
                if old is not None:
                    os.environ["PROTOPROBE_DASHBOARD"] = old


class DoctorWords(unittest.TestCase):
    def test_siemens_is_told_what_to_use_instead(self):
        import protoprobe as pp
        t = pp.doctor_not_for("s7comm", "192.168.1.50")
        self.assertIn("Siemens", t)
        self.assertIn("Read a Value", t)
        self.assertIn("Capture traffic", t)
        self.assertNotIn("needs an IP", t)                                  # the old, misleading wording
        self.assertIn("no IP", pp.doctor_not_for("mc_protocol_3e", ""))
        self.assertIn("different type", pp.doctor_not_for("modbus_tcp", "1.2.3.4"))
