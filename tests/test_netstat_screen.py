"""The Connection states window (fake netstat), the tshark engine choice in Capture traffic (fake tshark), and the coalesced / in-place Live values refresh."""
import gc
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import netstat_tools  # noqa: E402
import protoprobe as pp  # noqa: E402
import tshark_live  # noqa: E402
import tshark_tools  # noqa: E402
import wireshark_tools  # noqa: E402

ROWS = [{"proto": "TCP", "local": "10.0.0.5:50111", "remote": "10.0.0.31:502", "state": "ESTABLISHED", "pid": "1", "process": "ProtoProbe.exe"},
        {"proto": "TCP", "local": "10.0.0.5:50112", "remote": "10.0.0.31:102", "state": "SYN_SENT", "pid": "1", "process": "ProtoProbe.exe"},
        {"proto": "TCP", "local": "10.0.0.5:1", "remote": "8.8.8.8:443", "state": "ESTABLISHED", "pid": "9", "process": "x"}]


def collect(app):
    app.destroy()
    gc.collect()


class Netstat(unittest.TestCase):
    def test_window_lists_and_filters(self):
        app = pp.App()
        try:
            app.connections["c"] = pp.Connection("c", "modbus_tcp", {"ip": "10.0.0.31", "port": 502})
            screen = app.screens["connections"]
            screen.refresh()
            screen.conn_tree.selection_set("c")
            with mock.patch.object(netstat_tools, "read_connections", return_value=(ROWS, "")):
                win = screen.open_netstat()
                for _ in range(30):
                    app.update()
                    if win.netstat_state["rows"]:
                        break
                    app.after(50)
                self.assertEqual(len(win.netstat_state["rows"]), 3)
                self.assertEqual(len(win.netstat_tree.get_children()), 2)               # only this PLC
                text = [w for w in win.winfo_children() if w.winfo_class() == "Text"][0].get("1.0", "end")
                self.assertIn("never answered", text)
                win.update()
                self.assertLessEqual(win.btn_who.winfo_rooty() + win.btn_who.winfo_height(), win.winfo_rooty() + win.winfo_height())     # not cut off
                with mock.patch.object(netstat_tools, "port_users", side_effect=lambda p, **_kw: f"Port {p} is in use: demo.exe"):
                    win.port_entry.insert(0, "1883")
                    win.btn_who.invoke()
                    for _ in range(40):
                        app.update()
                        if "demo.exe" in win.verdict.get("1.0", "end"):
                            break
                        app.after(50)
                self.assertIn("Port 1883 is in use: demo.exe", win.verdict.get("1.0", "end"))
                self.assertEqual(str(win.btn_who.cget("state")), "normal")
                win.port_entry.insert(0, "x")
                win.btn_who.invoke()
                self.assertIn("Type a port number", win.verdict.get("1.0", "end"))
        finally:
            collect(app)


class FakeLive:
    def __init__(self, *a, **k):
        import queue
        self.lines = queue.Queue()
        self.started = False
        self.pcap_path = a[2] if len(a) > 2 else ""

    def start(self):
        self.started = True
        self.lines.put(tshark_live.parse_line("    1 0.000000 10.0.0.5 → 10.0.0.31 TCP 66 50111 → 502 [SYN]"))
        return ""

    def failure(self): return ""
    def stop(self): pass
    def stderr_text(self): return ""


class Engine(unittest.TestCase):
    def test_tshark_engine_shows_lines_and_stops(self):
        app = pp.App()
        try:
            app.connections["c"] = pp.Connection("c", "modbus_tcp", {"ip": "10.0.0.31", "port": 502})
            screen = app.screens["connections"]
            screen.refresh()
            screen.conn_tree.selection_set("c")
            adapters = [{"name": "Wi-Fi", "kind": "Wi-Fi", "ip": "10.0.0.5", "mask": "255.255.255.0"}]
            with mock.patch.object(pp.netcheck, "named_adapters", return_value=adapters), \
                    mock.patch.object(tshark_tools, "find_tshark", return_value="/x/tshark"), \
                    mock.patch.object(wireshark_tools, "list_interfaces", return_value=[{"number": "5", "device": "d", "name": "Wi-Fi"}]), \
                    mock.patch.object(tshark_live, "LiveCapture", FakeLive):
                win = screen.open_capture()
                win.capture_engine.set("tshark")
                win.capture_start()
                for _ in range(10):
                    app.update()
                    app.after(30)
                box = [w for w in win.winfo_children() if w.winfo_class() == "Text"][0]
                self.assertIn("50111", box.get("1.0", "end"))
                self.assertIsNotNone(win.capture_state.get("live"))
                win.capture_stop()
                self.assertIsNone(win.capture_state.get("live"))
        finally:
            collect(app)

    def test_missing_wireshark_says_where_to_get_it(self):
        app = pp.App()
        try:
            app.connections["c"] = pp.Connection("c", "modbus_tcp", {"ip": "10.0.0.31", "port": 502})
            screen = app.screens["connections"]
            screen.refresh()
            screen.conn_tree.selection_set("c")
            with mock.patch.object(pp.netcheck, "named_adapters", return_value=[]), mock.patch.object(tshark_tools, "find_tshark", return_value=None):
                win = screen.open_capture()
                win.capture_engine.set("tshark")
                win.capture_start()
                app.update()
                texts = " ".join(w.get("1.0", "end") for w in win.winfo_children() if w.winfo_class() == "Text")
                self.assertIn("wireshark.org", texts)
        finally:
            collect(app)


class LiveValues(unittest.TestCase):
    def test_in_place_update_keeps_rows_and_selection(self):
        app = pp.App()
        try:
            conn = pp.Connection("c", "modbus_tcp", {"ip": "127.0.0.1", "port": 502})
            conn.tags = [{"name": "a", "data_type": "int16", "address": 1}, {"name": "b", "data_type": "int16", "address": 2}]
            app.connections["c"] = conn
            lv = app.screens["live_values"]
            lv.refresh()
            lv.live_tree.selection_set("c::b")
            before = lv.live_tree.get_children()
            conn.latest_values["b"] = 7
            conn.last_updated["b"] = "10:00:00"
            with mock.patch.object(lv.live_tree, "delete", wraps=lv.live_tree.delete) as deleted:
                lv.refresh()
                deleted.assert_not_called()                                           # same rows: cells changed, table not rebuilt
            self.assertEqual(lv.live_tree.get_children(), before)
            self.assertEqual(lv.live_tree.selection(), ("c::b",))
            self.assertEqual(lv.live_tree.item("c::b", "values")[5], "7")
            conn.tags.append({"name": "c", "data_type": "int16", "address": 3})
            lv.refresh()
            self.assertEqual(len(lv.live_tree.get_children()), 3)
        finally:
            collect(app)

    def test_one_redraw_per_burst(self):
        app = pp.App()
        try:
            conn = pp.Connection("c", "modbus_tcp", {"ip": "127.0.0.1", "port": 502})
            app.connections["c"] = conn
            for i in range(20):
                app.out_queue.put(("values", ("c", {"a": i}, "t")))
            with mock.patch.object(app.screens["live_values"], "refresh") as r:
                app._poll_queue()
                self.assertEqual(r.call_count, 1)
            self.assertEqual(conn.latest_values["a"], 19)
        finally:
            collect(app)


if __name__ == "__main__":
    unittest.main()


class OneScreen(unittest.TestCase):
    def test_only_the_visible_screen_is_mapped(self):
        app = pp.App()
        try:
            app.show_screen("connections")
            app.update()
            mapped = [k for k, s in app.screens.items() if s.winfo_ismapped()]
            self.assertEqual(mapped, ["connections"])
            app.show_screen("settings")
            app.update()
            self.assertEqual([k for k, s in app.screens.items() if s.winfo_ismapped()], ["settings"])
        finally:
            collect(app)
