"""Sending diagnostics to the dashboard: the address, the request, the failures in words, and the Send window (read-it box, hidden addresses, nothing
remembered but the address). Fake network and a fake report text; nothing leaves this machine."""
import gc
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import support_send as ss  # noqa: E402


class Endpoint(unittest.TestCase):
    def test_forms_of_the_address(self):
        for a in ("http://dash:3000", "dash:3000", "http://dash:3000/", "http://dash:3000/api/support-reports", " DASH:3000 "):
            self.assertTrue(ss.endpoint(a).lower().endswith("dash:3000/api/support-reports"), a)

    def test_empty_or_odd_is_refused_in_words(self):
        for a in ("", "   ", "http://", "ftp://x", "http://bad host"):
            with self.assertRaises(ValueError):
                ss.endpoint(a)


class Send(unittest.TestCase):
    def test_success_returns_the_id_and_sends_only_app_version_text(self):
        seen = {}

        def post(url, body, headers):
            seen.update(url=url, body=json.loads(body), headers=headers)
            return 200, '{"ok": true, "id": 7}'
        self.assertEqual(ss.send("dash:3000", "ProtoProbe", "0.5.6", "the text", "", post), 7)
        self.assertEqual(sorted(seen["body"]), ["app", "text", "version"])
        self.assertNotIn("X-Support-Code", seen["headers"])
        ss.send("dash:3000", "ProtoProbe", "0.5.6", "t", "abc", lambda u, b, h: (200, '{"id": 1}'))

    def test_the_code_goes_in_a_header(self):
        got = {}
        ss.send("dash:3000", "ProtoProbe", "0.5.6", "t", "abc", lambda u, b, h: got.update(h) or (200, '{"id": 1}'))
        self.assertEqual(got["X-Support-Code"], "abc")

    def test_failures_are_words(self):
        def http(code):
            def post(u, b, h):
                raise urllib.error.HTTPError(u, code, "x", {}, None)
            return post

        def down(u, b, h):
            raise urllib.error.URLError("timed out")
        for code, word in ((403, "support code"), (429, "too many"), (413, "too large"), (500, "error (500)")):
            with self.assertRaises(ValueError) as c:
                ss.send("dash:3000", "P", "1.0.0", "t", "", http(code))
            self.assertIn(word, str(c.exception).lower())
        with self.assertRaises(ValueError) as c:
            ss.send("dash:3000", "P", "1.0.0", "t", "", down)
        self.assertIn("VPN", str(c.exception))
        with self.assertRaises(ValueError):
            ss.send("dash:3000", "P", "1.0.0", "t", "", lambda u, b, h: (200, "<html>"))

    def test_too_large_is_refused_before_sending(self):
        with self.assertRaises(ValueError):
            ss.send("dash:3000", "P", "1.0.0", "x" * (ss.MAX_BYTES + 1), "", lambda *a: self.fail("must not send"))

    def test_no_address_is_written_in_the_public_module(self):
        import re
        for name in ("support_send.py", "support_ui.py"):
            src = open(os.path.join(HERE, "..", name), encoding="utf-8").read()
            self.assertIsNone(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", src), name)


class Window(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.pp = pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        self.posts = []

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        import tkinter
        tkinter._default_root = self._saved_root

    def pump(self, until, seconds=5):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until())

    def window(self):
        import support_ui

        def post(url, body, headers):
            self.posts.append((url, json.loads(body), headers))
            return 200, '{"id": 3}'
        return support_ui.SendDiagnosticsWindow(self.app, "ProtoProbe", "0.5.6", lambda hide, what, capture: ("hidden" if hide else "shown") + what, post=post)

    def test_a_picture_goes_in_the_saved_zip_and_never_with_send(self):
        import tempfile
        import zipfile
        w = self.window()
        with tempfile.TemporaryDirectory() as d:
            shot, out = os.path.join(d, "Some Client.PNG"), os.path.join(d, "r.zip")
            with open(shot, "wb") as f:
                f.write(b"picture bytes")
            w.add_picture(shot)
            self.assertIn("not hidden", w.status.cget("text"))
            w.save(out)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(sorted(z.namelist()), ["picture.png", "report.txt"])
                self.assertEqual((z.read("picture.png"), z.read("report.txt").decode()), (b"picture bytes", w.report()))
            w.add_picture()                                   # the same button takes it out
            self.assertIsNone(w.picture)
            w.save(os.path.join(d, "r.txt"))
            with open(os.path.join(d, "r.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read(), w.report())

    def test_send_needs_the_read_it_box_and_a_changed_text_needs_reading_again(self):
        w = self.window()
        self.assertEqual(str(w.send_btn.cget("state")), "disabled")
        w.agree.set(True)
        w._sync()
        self.assertEqual(str(w.send_btn.cget("state")), "normal")
        w.hide.set(False)
        w.refresh()
        self.assertEqual(str(w.send_btn.cget("state")), "disabled")
        self.assertIn("shown", w.text.get("1.0", "end"))

    def test_send_posts_the_visible_text_and_remembers_only_the_address(self):
        import prefs
        w = self.window()
        w.address.set("dash:3000")
        w.code.set("secret-code")
        w.agree.set(True)
        w._sync()
        w.send()
        self.pump(lambda: "Sent" in w.status.cget("text"))
        url, body, headers = self.posts[0]
        self.assertEqual(body["text"], "hidden")
        self.assertEqual(headers["X-Support-Code"], "secret-code")
        saved = prefs.load(self.app.prefs_path)
        self.assertEqual(saved["support_url"], "dash:3000")
        self.assertNotIn("secret-code", json.dumps(saved))

    def test_no_address_says_so_and_sends_nothing(self):
        w = self.window()
        w.agree.set(True)
        w._sync()
        w.send()
        self.assertIn("dashboard address", w.status.cget("text"))
        self.assertEqual(self.posts, [])
        self.assertEqual(w.asked, {"address"})                          # only now is the field shown

    def test_the_address_and_code_are_asked_only_when_needed(self):
        import prefs
        import support_ui
        prefs.remember_dashboard(self.app.prefs_path, "dash:3000")

        def refuse(url, _body, _headers):
            raise urllib.error.HTTPError(url, 403, "no", {}, None)
        w = support_ui.SendDiagnosticsWindow(self.app, "ProtoProbe", "1", lambda *a: "text", post=refuse)
        self.assertEqual(w.asked, set())
        w.agree.set(True)
        w._sync()
        w.send()
        self.pump(lambda: "support code" in w.status.cget("text"))
        self.assertEqual(w.asked, {"code"})


if __name__ == "__main__":
    unittest.main()


class BarePort(unittest.TestCase):
    def test_address_without_a_port_uses_3000(self):
        import flow_client
        for mod in (ss, flow_client):
            self.assertTrue(mod.endpoint("10.1.2.3").startswith("http://10.1.2.3:3000/api/"))
            self.assertTrue(mod.endpoint("10.1.2.3/").startswith("http://10.1.2.3:3000/api/"))
            self.assertTrue(mod.endpoint("10.1.2.3:8080").startswith("http://10.1.2.3:8080/api/"))
            self.assertTrue(mod.endpoint("https://dash.example").startswith("https://dash.example/api/"))   # a typed scheme is respected
