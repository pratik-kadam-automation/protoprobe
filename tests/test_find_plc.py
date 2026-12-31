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

    def panel(self, scan_fn=None, add_fn=None, adapters=()):
        import find_plc_ui
        w = find_plc_ui.ScannerPanel(self.app, self.app, lambda: list(adapters), scan_fn or (lambda *a: {"devices": [], "skipped": 0}), add_fn or (lambda *a: "x"))
        w.load_adapters()
        return w

    def test_search_list_select_and_add(self):
        added, asked = [], []
        result = {"devices": [{"ip": f"{NET}.5", "mac": "", "vendor": "", "status": "Answers ping", "open_ports": [102], "slmp": None,
                               "suggestions": fp.suggest(f"{NET}.5", [102])}], "skipped": 0}
        w = self.panel(lambda targets, *a: asked.extend(targets) or result, lambda ip, s: added.append((ip, s["protocol"])) or "plc_5",
                       [{"name": "Wi-Fi", "ip": "10.0.0.9", "kind": "Wi-Fi"}, {"name": "Ethernet", "ip": f"{NET}.50", "kind": "Ethernet"}])
        self.assertEqual(w.range.get(), f"{NET}.1-254")                   # the wired network is filled in first
        w.start()
        self.pump(lambda: len(w.tree.get_children()) == 1)
        self.assertEqual(len(asked), 254)
        self.assertEqual(str(w.add_btn.cget("state")), "disabled")
        w.tree.selection_set(f"{NET}.5")
        w.show_selected()
        self.assertEqual(str(w.add_btn.cget("state")), "normal")
        w.add()
        self.assertEqual(added, [(f"{NET}.5", "s7comm")])
        self.assertIn("Read a Value", w.status.cget("text"))

    def test_search_box_filters_favourites_and_saving_the_list(self):
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        w = self.panel()
        w.devices = [{"ip": f"{NET}.{n}", "name": name, "mac": "", "vendor": "", "status": status, "open_ports": [], "services": [], "slmp": None,
                      "suggestions": fp.suggest(f"{NET}.{n}", [])} for n, name, status in ((5, "press", "Answers ping"), (6, "oven", "ARP only: does not answer ping"))]
        w.redraw()
        self.assertEqual(len(w.tree.get_children()), 2)
        w.search.set("ove")
        self.assertEqual(list(w.tree.get_children()), [f"{NET}.6"])
        w.search.set("")
        w.show_arp.set(False)
        w.redraw()
        self.assertEqual(list(w.tree.get_children()), [f"{NET}.5"])
        w.tree.selection_set(f"{NET}.5")
        w.add_favourite()
        w.set_note(f"{NET}.5", "line 2 press")
        path = os.path.join(tempfile.mkdtemp(), "list.csv")
        w.save_list(path)
        with open(path, encoding="utf-8") as f:
            saved = f.read()
        self.assertIn("line 2 press", saved)
        self.assertNotIn("oven", saved)
        again = self.panel()                                             # favourites are kept without a new search
        again.only_favourites.set(True)
        again.redraw()
        self.assertEqual(list(again.tree.get_children()), [f"{NET}.5"])

    def test_pause_holds_the_search_until_resume_or_stop(self):
        import threading
        asked, paused = [], threading.Event()
        paused.set()
        t = threading.Thread(target=fp.scan, args=(NET, 1, 3, lambda ip: asked.append(ip), lambda ip, p: False, lambda: []),
                             kwargs={"pause": paused.is_set}, daemon=True)
        t.start()
        time.sleep(0.3)
        self.assertEqual(asked, [])
        paused.clear()
        t.join(5)
        self.assertEqual(len(asked), 3)

    def test_device_tools_build_safe_commands(self):
        import find_plc_ui
        ran = []
        run = lambda kind, user="": find_plc_ui.open_tool(kind, f"{NET}.5", user, "win32", lambda cmd, **kw: ran.append(cmd), ran.append)
        for kind in ("ping", "tracert", "rdp", "shares"):
            run(kind)
        run("ssh", "admin")
        self.assertEqual(ran, [["cmd", "/k", "ping", f"{NET}.5"], ["cmd", "/k", "tracert", f"{NET}.5"], ["mstsc", f"/v:{NET}.5"], "\\\\" + f"{NET}.5",
                               ["cmd", "/k", "ssh", f"admin@{NET}.5"]])
        for ip, user in ((f"{NET}.5 & calc", ""), (f"{NET}.5", "a&calc"), (f"{NET}.5", "-oProxyCommand=x")):
            with self.assertRaises(ValueError):
                find_plc_ui.open_tool("ssh", ip, user, "win32", lambda *a, **k: self.fail("must not start"))

    def test_this_pc_is_labelled_and_rows_keep_their_colour(self):
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        mine, other = f"{NET}.50", f"{NET}.5"
        adapters = [{"name": "Wi-Fi", "ip": mine, "kind": "Wi-Fi"}]
        w = self.panel(adapters=adapters)
        w.devices = [{"ip": ip, "name": "", "mac": "", "vendor": "", "status": "Answers ping", "open_ports": [102], "services": [], "slmp": None,
                      "suggestions": fp.suggest(ip, [102])} for ip in (mine, other)]
        w.redraw()
        self.assertIn("This PC", str(w.tree.item(mine)["values"][6]))
        self.assertIn("Siemens", str(w.tree.item(other)["values"][6]))
        w.tree.selection_set(mine)
        w.show_selected()
        self.assertEqual(str(w.add_btn.cget("state")), "disabled")
        w.tree.selection_set(other)
        w.set_colour("Green")
        self.assertIn("Green", w.tree.item(other)["tags"])
        self.assertEqual(self.panel(adapters=adapters).colours, {other: "Green"})

    def test_an_adapter_plugged_in_later_shows_when_the_list_is_opened(self):
        adapters = [{"name": "Wi-Fi", "ip": f"{NET}.9", "kind": "Wi-Fi"}]
        w = self.panel(adapters=())
        w._adapters_fn = lambda: list(adapters)
        w.load_adapters(again=True)
        self.assertEqual(w.range.get(), f"{NET}.1-254")
        adapters.insert(0, {"name": "Ethernet", "ip": "10.0.1.9", "kind": "Ethernet"})
        w.load_adapters(again=True)
        self.assertEqual(list(w.adapter["values"])[0], "Ethernet  10.0.1.9")
        self.assertTrue(w.adapter.get().startswith("Wi-Fi"))              # the choice and the range stay
        self.assertEqual(w.range.get(), f"{NET}.1-254")

    def test_ranges(self):
        self.assertEqual(fp.parse_ranges(f"{NET}.9-10, {NET}.9 {NET}.20"), [f"{NET}.9", f"{NET}.10", f"{NET}.20"])
        self.assertEqual(len(fp.parse_ranges(NET)), 254)
        self.assertEqual(len(fp.parse_ranges(f"{NET}.250-{NET}.255")), 6)
        for bad in ("", "hello", f"{NET}.9-3", f"{NET}.300", "10.0.0.0-10.1.0.0"):
            with self.assertRaises(ValueError, msg=bad):
                fp.parse_ranges(bad)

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
        import find_plc_ui
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        w = self.panel()
        win = w.open_options()
        self.app.update()
        win.destroy()
        w.options["services"] = ["http"]
        w._save_options()
        self.assertEqual(self.panel().options["services"], ["http"])
        d = {"ip": f"{NET}.5", "suggestions": fp.suggest(f"{NET}.5", []), "services": [{"port": 80, "label": "HTTP", "title": "My gateway"}], "open_ports": []}
        self.assertIn('HTTP "My gateway"', find_plc_ui.ScannerPanel._comment(d))

    def test_a_bad_range_is_refused_in_words(self):
        w = self.panel(lambda *a: self.fail("must not search"))
        w.range.set("hello")
        w.start()
        self.assertIn("is not an IP address", w.status.cget("text"))

    def test_find_my_plc_opens_the_scanner_on_network_tools(self):
        panel = self.app.screens["connections"].open_find_plc()
        panel.adapters = []
        self.assertIs(panel, self.app.screens["network"].scanner)


if __name__ == "__main__":
    unittest.main()
