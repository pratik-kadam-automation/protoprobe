"""Connections: the table in words, buttons that need a choice, and the Add / Edit window with Test connection."""
import gc
import os
import socket
import sys
import threading
import time
import tkinter as tk
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import connection_dialog as cd  # noqa: E402
import protoprobe as pp  # noqa: E402
from test_slmp import SimUdp  # noqa: E402


def modbus_device(reply_body):
    """Answers one request with this body (after the unit ID)."""
    srv = socket.create_server(("127.0.0.1", 0))

    def serve():
        with srv, srv.accept()[0] as c:
            req = c.recv(64)
            c.sendall(req[:4] + (len(reply_body) + 1).to_bytes(2, "big") + req[6:7] + reply_body)
    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1]


class Check(unittest.TestCase):
    def test_mitsubishi_on_the_wrong_transport_offers_the_right_one(self):
        plc = SimUdp({0: 1}); plc.start()
        try:
            iface = {"ip": "127.0.0.1", "port": plc.port, "transport": "tcp"}
            level, text, fix = cd.check("mc_protocol_3e", iface, pp, 0.5)
            self.assertEqual((level, fix), ("fail", {"transport": "udp"}), text)
            self.assertEqual(cd.check("mc_protocol_3e", {**iface, **fix}, pp, 0.5)[0], "ok")
        finally:
            plc.close()

    def test_modbus_refusing_address_0_still_proves_the_link(self):
        for body in (b"\x03\x02\x00\x07", b"\x83\x02"):
            port = modbus_device(body)
            self.assertEqual(cd.check("modbus_tcp", {"ip": "127.0.0.1", "port": port, "unit_id": 3}, pp, 1)[0], "ok", body)
        self.assertEqual(cd.check("modbus_tcp", {"ip": "127.0.0.1", "port": port, "unit_id": 3}, pp, 1)[0], "fail")

    def test_a_dead_siemens_or_opcua_address_fails_in_words(self):
        s = socket.create_server(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        for protocol, iface in (("s7comm", {"ip": "127.0.0.1", "rack": 0, "slot": 1, "port": port}), ("opcua", {"endpoint": f"opc.tcp://127.0.0.1:{port}"})):
            level, text, _ = cd.check(protocol, iface, pp)
            self.assertEqual(level, "fail")
            self.assertGreater(len(text), len("Not connected: "))

    def test_settings_are_checked_in_words(self):
        self.assertIn("IP address is empty", cd.problem("modbus_tcp", {"ip": "", "port": 502}))
        self.assertIn("1 to 65535", cd.problem("modbus_tcp", {"ip": "a", "port": "x"}))
        self.assertIsNone(cd.problem("modbus_rtu", {"port": "COM3", "baudrate": 9600}))


class Window(unittest.TestCase):
    def setUp(self):
        self._saved_root, tk._default_root = tk._default_root, None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.geometry("1000x700")
        self.app.show_screen("connections")
        self.screen = self.app.screens["connections"]

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        tk._default_root = self._saved_root

    def add(self, name, protocol, iface, **kw):
        self.app.connections[name] = pp.Connection(name, protocol, iface, **kw)
        self.screen.refresh()

    def test_table_and_buttons(self):
        s = self.screen
        s.refresh()
        self.assertEqual({str(b["state"]) for b in s.selected_buttons}, {"disabled"})
        self.add("press", "modbus_tcp", {"ip": "192.168.1.50", "port": 502, "unit_id": 4})
        self.assertEqual(s.conn_tree.set("press", "name"), "press")
        self.assertEqual(s.conn_tree.set("press", "address"), "192.168.1.50:502, unit 4")
        self.assertEqual({str(b["state"]) for b in s.selected_buttons}, {"normal"}, "the only connection is chosen for you")
        self.app.connections["press"].status = "error: " + "very long reason " * 12
        s.refresh()
        self.assertIn("very long reason", s.detail.cget("text"))
        self.app.update()
        for w in s.selected_buttons + [s.start_btn, s.detail]:
            self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), self.app.winfo_rootx() + 1000)
            self.assertLessEqual(w.winfo_rooty() + w.winfo_height(), self.app.winfo_rooty() + 700)

    def test_editing_keeps_the_unit_id_and_settings_without_a_field(self):
        self.add("m", "modbus_tcp", {"ip": "192.168.1.50", "port": 502, "unit_id": 7, "timeout_s": 3})
        win = self.screen._connection_dialog(self.app.connections["m"])
        self.assertEqual(win.vars["unit_id"].get(), "7")
        win.vars["port"].set("503")
        win.save()
        self.assertEqual(self.app.connections["m"].interface, {"ip": "192.168.1.50", "port": 503, "unit_id": 7, "timeout_s": 3})

    def test_wrong_input_stays_in_the_window(self):
        win = self.screen._connection_dialog(None)
        win.vars["ip"].set("")
        win.save()
        self.assertTrue(win.winfo_exists())
        self.assertIn("empty", win.verdict.cget("text"))
        self.assertEqual(self.app.connections, {})
        win.destroy()

    def test_a_typed_ip_survives_a_change_of_type(self):
        win = self.screen._connection_dialog(None)
        win.vars["ip"].set("10.0.0.5")
        win.protocol_cb.set(pp.PROTOCOL_LABELS["s7comm"])
        win.protocol_chosen()
        self.assertEqual(win.vars["ip"].get(), "10.0.0.5")
        win.destroy()

    def test_test_connection_shows_the_answer_and_a_change_removes_it(self):
        seen = []

        def checker(protocol, iface, host):
            seen.append(iface["transport"])
            return ("fail", "No answer over TCP", {"transport": "udp"}) if iface["transport"] == "tcp" else ("ok", "It answered", None)
        win = cd.ConnectionDialog(self.screen, pp, None, checker)

        def until(words):
            end = time.time() + 5
            while words not in win.verdict.cget("text") and time.time() < end:
                win.update(); time.sleep(0.02)
            self.assertIn(words, win.verdict.cget("text"))
        win.test(); until("No answer")
        self.assertTrue(win.btn_fix.winfo_manager())
        win.btn_fix.invoke(); until("It answered")
        self.assertEqual(seen, ["tcp", "udp"])
        win.vars["ip"].set("10.0.0.6")
        self.assertEqual(win.verdict.cget("text"), "", "the answer was for the old address")
        win.destroy()


if __name__ == "__main__":
    unittest.main()
