"""The Capture traffic window opens for a connection with an IP, and without administrator rights says so in words (no crash)."""
import os
import sys
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import capture  # noqa: E402
import protoprobe as pp  # noqa: E402


class CaptureWindow(unittest.TestCase):
    def test_opens_and_reports_missing_admin(self):
        app = pp.App()
        try:
            app.connections["c"] = pp.Connection("c", "mc_protocol_3e", {"ip": "192.168.3.39", "port": 1388, "transport": "udp"})
            screen = app.screens["connections"]
            screen.refresh()
            screen.conn_tree.selection_set("c")
            with mock.patch.object(capture, "is_admin", return_value=False):
                screen.open_capture()
                app.update()
                tops = [w for w in screen.winfo_children() if isinstance(w, tk.Toplevel)]
                self.assertTrue(tops)
                top = tops[0]
                start = [b for f in top.winfo_children() if isinstance(f, pp.ttk.Frame) for b in f.winfo_children() if b.cget("text") == "Start"][0]
                start.invoke()
                app.update()
                texts = [w.get("1.0", "end") for w in top.winfo_children() if isinstance(w, tk.Text)]
                self.assertTrue(any("administrator" in t for t in texts))
                top.destroy()
        finally:
            app.destroy()
            __import__('gc').collect()    # finalise Tk variables on the main thread (see test_guided_s7_tag.collect_tk_garbage)

    def test_open_a_capture_file_gives_the_verdict(self):
        import struct, socket, tempfile

        def ip_udp(src, dst, sport, dport, payload, ts):
            body = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
            head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0, 64, 17, 0, socket.inet_aton(src), socket.inet_aton(dst))
            return capture.parse_ipv4(head + body, ts=ts)
        path = os.path.join(tempfile.mkdtemp(), "c.pcap")
        capture.write_pcap(path, [ip_udp("10.0.0.2", "10.0.0.9", 5000, 5006, b"req", 1.0)])         # a request and no reply
        app = pp.App()
        try:
            app.connections["c"] = pp.Connection("c", "mc_protocol_3e", {"ip": "10.0.0.9", "port": 5006, "transport": "udp"})
            screen = app.screens["connections"]
            screen.refresh()
            screen.conn_tree.selection_set("c")
            screen.open_capture()
            app.update()
            top = [w for w in screen.winfo_children() if isinstance(w, tk.Toplevel)][0]
            top.capture_open(path)
            app.update()
            texts = " ".join(w.get("1.0", "end") for w in top.winfo_children() if isinstance(w, tk.Text))
            self.assertIn("NOTHING came back", texts)
            top.destroy()
        finally:
            app.destroy()
            __import__('gc').collect()


if __name__ == "__main__":
    unittest.main()
