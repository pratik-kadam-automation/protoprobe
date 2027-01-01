"""Buttons that broke when they moved: the troubleshooting tools on Network tools, and "I don't know the IP" on Modbus test."""
import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class Buttons(unittest.TestCase):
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

    def test_a_troubleshooting_tool_opens_for_the_chosen_connection(self):
        self.app.connections["press"] = self.pp.Connection("press", "modbus_tcp", {"ip": "192.168.1.50", "port": "502", "unit_id": 1})
        connections = self.app.screens["connections"]
        connections.refresh()
        called = []
        for tool in ("open_doctor", "open_capture"):
            setattr(connections, tool, lambda t=tool: called.append(t))
        network = self.app.screens["network"]
        network.load_connections()
        network.connection_box.set("press")
        network.open_tool("open_doctor")
        network.open_tool("open_capture")
        self.assertEqual(called, ["open_doctor", "open_capture"])
        self.assertEqual(connections.conn_tree.selection(), ("press",))

    def test_the_unknown_ip_help_opens(self):
        screen = self.app.screens["modbus_test"]
        screen.show_unknown_help()
        self.app.update()


if __name__ == "__main__":
    unittest.main()
