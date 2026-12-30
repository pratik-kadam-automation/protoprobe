"""Find my PLC: the engine (fake ping, ports, ARP and SLMP) and the window (fake search, one-click add). Synthetic addresses only."""
import gc
import os
import re
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import find_plc as fp  # noqa: E402

NET = "10.0.0"            # a documentation-style test network, not a real one


def fake_net(alive, ports, arp=(), slmp=None):
    return dict(ping=lambda ip: ip in alive, tcp_open=lambda ip, p: p in ports.get(ip, ()), read_arp=lambda: [dict(e) for e in arp],
                probe=lambda ip, ports=None, timeout=1.0, transports=None, progress=None: (slmp or {}).get(ip, []))


class Engine(unittest.TestCase):
    def run_scan(self, **kw):
        return fp.scan(NET, 1, 20, oui={}, **fake_net(**kw))

    def test_brands_without_a_reader_are_named_once_and_cannot_be_added(self):
        out = fp.suggest(f"{NET}.7", [9600, 3004, 3005])
        self.assertEqual([x["title"] for x in out], ["Maybe Omron FINS (port 9600 is open): found, not readable",
                                                     "Maybe Hitachi EHV (port 3004 is open): found, not readable"])
        self.assertFalse(any(x["can_add"] or x["proven"] for x in out))
        self.assertTrue({1025, 4999} <= set(fp.MC_PORTS))
        self.assertNotIn(201, set(fp.OTHER_PORTS) | set(fp.MC_PORTS) | set(fp.TCP_PORTS))
        r = self.run_scan(alive={f"{NET}.3"}, ports={f"{NET}.3": (48898,)})
        self.assertEqual(r["devices"][0]["open_ports"], [48898])

    def test_a_siemens_a_modbus_and_a_silent_device(self):
        r = self.run_scan(alive={f"{NET}.5", f"{NET}.6", f"{NET}.7"}, ports={f"{NET}.5": (102,), f"{NET}.6": (502, 4840)})
        d = {x["ip"]: x for x in r["devices"]}
        s5 = d[f"{NET}.5"]["suggestions"][0]
        self.assertEqual((s5["key"], s5["protocol"], s5["interface"]["slot"], s5["can_add"]), ("S7_1200", "s7comm", "1", True))
        self.assertEqual([s["protocol"] for s in d[f"{NET}.6"]["suggestions"]], ["modbus_tcp", "opcua"])
        self.assertFalse(d[f"{NET}.7"]["suggestions"][0]["can_add"])
        self.assertIn("no known PLC port", d[f"{NET}.7"]["suggestions"][0]["title"])

    def test_a_device_that_ignores_ping_is_found_by_arp(self):
        r = self.run_scan(alive=set(), ports={f"{NET}.9": (502,)}, arp=[{"ip": f"{NET}.9", "mac": "AA:BB:CC:00:00:09"}])
        self.assertEqual([x["ip"] for x in r["devices"]], [f"{NET}.9"])
        self.assertEqual(r["devices"][0]["suggestions"][0]["protocol"], "modbus_tcp")

    def test_mitsubishi_is_proven_by_an_slmp_answer_and_keeps_its_transport_and_port(self):
        ip = f"{NET}.8"
        hit = {"transport": "udp", "port": 5007, "status": "ok", "end_code": 0, "text": "", "reply_hex": ""}
        r = self.run_scan(alive={ip}, ports={ip: (5007,)}, slmp={ip: [hit]})
        s = r["devices"][0]["suggestions"][0]
        self.assertEqual((s["protocol"], s["interface"]["port"], s["interface"]["transport"], s["proven"]), ("mc_protocol_3e", "5007", "udp", True))

    def test_an_open_mc_port_without_an_slmp_answer_is_not_added(self):
        ip = f"{NET}.8"
        r = self.run_scan(alive={ip}, ports={ip: (5001,)}, slmp={ip: [{"transport": "tcp", "port": 5001, "status": "timeout", "text": ""}]})
        self.assertFalse(r["devices"][0]["suggestions"][0]["can_add"])

    def test_ethernet_ip_is_found_but_cannot_be_added(self):
        r = self.run_scan(alive={f"{NET}.3"}, ports={f"{NET}.3": (44818,)})
        s = r["devices"][0]["suggestions"][0]
        self.assertFalse(s["can_add"])
        self.assertIn("no reader", s["why"])

    def test_stop_gives_a_partial_result(self):
        r = fp.scan(NET, 1, 20, oui={}, stop=lambda: True, **fake_net(alive={f"{NET}.5"}, ports={}))
        self.assertEqual(r["devices"], [])

    def test_prefix_of(self):
        self.assertEqual(fp.prefix_of("10.0.0.7"), "10.0.0")
        self.assertIsNone(fp.prefix_of("10.0.0"))
        self.assertIsNone(fp.prefix_of("a.b.c.d"))
        self.assertIsNone(fp.prefix_of("10.0.0.999"))

    def test_the_suggested_types_exist_and_connect(self):
        import plc_catalog
        for s in fp.suggest("10.0.0.1", [102, 502, 4840], {"status": "ok", "port": 5000, "transport": "tcp", "text": ""}):
            if s["key"]:
                self.assertTrue(plc_catalog.get(s["key"]).driver, s["key"])

    def test_no_real_address_is_written_in_the_public_modules(self):
        for name in ("find_plc.py", "find_plc_ui.py"):
            src = open(os.path.join(HERE, "..", name), encoding="utf-8").read()
            self.assertIsNone(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", src), name)


class Window(unittest.TestCase):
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
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def pump(self, until, seconds=5):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until())

    def test_search_list_select_and_add(self):
        import find_plc_ui
        added = []
        result = {"devices": [{"ip": f"{NET}.5", "mac": "", "vendor": "", "status": "", "open_ports": [102], "slmp": None,
                               "suggestions": fp.suggest(f"{NET}.5", [102])}], "skipped": 0}
        w = find_plc_ui.FindPlcWindow(self.app, [(f"{NET}.50", "255.255.255.0")], lambda pre, a, b, prog, stop, **kw: result,
                                      lambda ip, s: added.append((ip, s["protocol"])) or "plc_5")
        self.assertEqual(w.prefix.get(), NET)                         # the PC's own network is filled in
        w.start()
        self.pump(lambda: len(w.tree.get_children()) == 1)
        self.assertEqual(str(w.add_btn.cget("state")), "disabled")
        w.tree.selection_set("0")
        w.show_selected()
        self.assertEqual(str(w.add_btn.cget("state")), "normal")
        w.add()
        self.assertEqual(added, [(f"{NET}.5", "s7comm")])
        self.assertIn("Read a Value", w.status.cget("text"))

    def test_add_found_connection_makes_the_connection_with_a_free_name(self):
        screen = self.app.screens["connections"]
        s = fp.suggest(f"{NET}.5", [102])[0]
        self.assertEqual(screen.add_found_connection(f"{NET}.5", s), "plc_5")
        self.assertEqual(screen.add_found_connection(f"{NET}.5", s), "plc_5_2")
        c = self.app.connections["plc_5"]
        self.assertEqual((c.protocol, c.plc_type, c.interface["rack"], c.interface["slot"]), ("s7comm", "S7_1200", "0", "1"))
        self.assertEqual(c.interface["ip"], f"{NET}.5")

    def test_options_extra_services_titles_and_a_second_try(self):
        calls = []

        def ping(ip):
            calls.append(ip)
            return ip.endswith(".7") and calls.count(ip) > 1        # answers only the second time
        def tcp(ip, port):
            return port in (102, 80, 8080)
        res = fp.scan(NET, 5, 9, ping, tcp, lambda: [], progress=None, options={"accurate": True, "services": ["http", "ftp"], "custom_ports": "8080, x, 9000-9001", "web_titles": True},
                      web_title=lambda ip, port: "Gateway page" if port == 80 else "")
        self.assertEqual([d["ip"] for d in res["devices"]], [f"{NET}.7"])         # the second try found it
        d = res["devices"][0]
        self.assertEqual(d["open_ports"], [102])                                     # the PLC ports stay separate
        self.assertEqual([(x["port"], x["label"], x["title"]) for x in d["services"]], [(80, "HTTP", "Gateway page"), (8080, "port 8080", "")])
        self.assertEqual(fp.custom_ports("8080, x, 9000-9002, 99999"), [8080, 9000, 9001, 9002])

    def test_options_window_saves_and_the_comment_lists_services(self):
        import find_plc_ui, prefs
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        w = find_plc_ui.FindPlcWindow(self.app, [], lambda *a, **k: {"devices": [], "skipped": 0}, lambda *a: "x")
        win = w.open_options()
        self.app.update()
        win.destroy()
        w.options["services"] = ["http"]
        w._save_options()
        w2 = find_plc_ui.FindPlcWindow(self.app, [], lambda *a, **k: {"devices": [], "skipped": 0}, lambda *a: "x")
        self.assertEqual(w2.options["services"], ["http"])
        d = {"ip": f"{NET}.5", "suggestions": fp.suggest(f"{NET}.5", []), "services": [{"port": 80, "label": "HTTP", "title": "My gateway"}], "open_ports": []}
        self.assertIn('HTTP "My gateway"', find_plc_ui.FindPlcWindow._comment(d))

    def test_a_bad_network_text_is_refused_in_words(self):
        import find_plc_ui
        w = find_plc_ui.FindPlcWindow(self.app, [], lambda *a: self.fail("must not search"), lambda *a: "x")
        w.prefix.set("hello")
        w.start()
        self.assertIn("first three numbers", w.status.cget("text"))


if __name__ == "__main__":
    unittest.main()
