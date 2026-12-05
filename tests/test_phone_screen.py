"""The phone page on the Guided checklist: Start / Stop, the address and QR code, and what the phone sends landing in the checklist state (synthetic data, local sockets)."""
import gc
import http.client
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]


class PhoneScreen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.tk = tk
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.tmp = tempfile.TemporaryDirectory()
        self.app.workspace_file = os.path.join(self.tmp.name, "workspace.json")
        self.scr = self.app.screens["guided"]
        self.scr.attach(os.path.join(self.tmp.name, "guided.json"))

    def tearDown(self):
        self.scr.phone_stop()
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root
        self.tmp.cleanup()

    def pump(self, until, seconds=5):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until())

    def test_start_shows_the_address_and_a_qr_code_and_stop_closes_the_port(self):
        import netcheck
        netcheck_real = netcheck.local_adapters
        netcheck.local_adapters = lambda *a, **k: [("192.168.7.20", "255.255.255.0")]
        try:
            urls = self.scr.phone_start()
        finally:
            netcheck.local_adapters = netcheck_real
        self.assertTrue(urls and urls[0].startswith("http://192.168.7.20:"))
        self.assertIn("?t=", urls[0])
        self.assertEqual(self.scr.phone_btn.cget("text"), "Stop the phone page")
        self.assertTrue(self.scr.qr_drawn)                                  # segno is installed here; drawn as squares on the canvas
        port = self.scr.phone.port
        self.scr.phone_toggle()                                             # the same button stops it
        self.assertIsNone(self.scr.phone)
        self.assertEqual(self.scr.phone_btn.cget("text"), "Use my phone (QR code)")
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        with self.assertRaises(OSError):
            c.request("GET", "/")
            c.getresponse()

    def test_a_file_and_an_event_from_the_phone_reach_the_checklist(self):
        self.scr.phone_start()
        srv = self.scr.phone
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        c.request("POST", f"/api/file?t={srv.token}&label=hmi_running&name=a.jpg", body=b"\xff\xd8fake", headers={"Content-Length": "6"})
        r = c.getresponse()
        self.assertEqual(r.status, 200, r.read())
        r.read()
        c2 = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        c2.request("POST", f"/api/event?t={srv.token}", body=b'{"what": "Stop"}', headers={"Content-Length": "16", "Content-Type": "application/json"})
        self.assertEqual(c2.getresponse().status, 200)
        self.pump(lambda: self.scr.state.get("files") and self.scr.state["events"])
        self.assertEqual(self.scr.state["files"][0]["kind"], "photos")
        self.assertIn("from the phone", self.scr.state["events"][-1]["note"])
        self.assertEqual(self.scr.event_list.size(), 1)
        self.assertIn("1 photos", self.scr.files_label.cget("text"))

    def test_without_segno_the_address_is_still_shown(self):
        import guided_screen
        saved = dict(sys.modules)
        sys.modules["segno"] = None                                         # makes `import segno` fail
        try:
            canvas = self.tk.Canvas(self.app)
            self.assertFalse(guided_screen.draw_qr(canvas, "http://x", 100))
        finally:
            sys.modules.clear()
            sys.modules.update(saved)


if __name__ == "__main__":
    unittest.main()
