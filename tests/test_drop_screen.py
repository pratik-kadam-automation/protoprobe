"""The 'Send this visit to the dashboard' part of the Guided checklist: setting a pass, the first-Start question, sending a file and an event to a fake drop box on this PC,
pausing and forgetting. Synthetic data only; the pass is a made-up token."""
import gc
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
from test_drop_client import TOKEN_OK, FakeServer, make_pass  # noqa: E402


class DropScreen(unittest.TestCase):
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
        self.srv = FakeServer()
        self.root = os.path.join(self.tmp.name, "visit")
        for s in ("photos", "clips", "audio", "logs"):
            os.makedirs(os.path.join(self.root, s))
        self.scr.state["folder"] = self.root

    def tearDown(self):
        self.srv.close()
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root
        self.tmp.cleanup()

    def pump(self, until, seconds=8):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.05)
        self.assertTrue(until())

    def good_pass(self):
        self.srv.token = make_pass()
        return self.srv.token

    def test_the_pass_is_checked_saved_privately_and_does_not_start_sending(self):
        s = self.scr
        self.assertIn("No visit pass", s.drop_label.cget("text"))
        self.assertIn("address", s.drop_set_pass("", make_pass()).lower())
        self.assertIn("https", s.drop_set_pass("http://plant.example.test", make_pass()))
        self.assertIn("does not look like a visit pass", s.drop_set_pass(self.srv.url, "not-a-pass"))
        self.assertEqual(s.drop_set_pass(self.srv.url, self.good_pass()), "")
        cfg = s.drop.store.load()
        self.assertEqual(cfg["url"], self.srv.url)
        self.assertFalse(cfg["enabled"])
        self.assertIn("not sending", s.drop_label.cget("text"))
        s._save()
        with open(s.path, "r", encoding="utf-8") as f:
            self.assertNotIn(cfg["token"].split(".")[2], f.read())         # the pass is not in the progress file

    def test_start_asks_first_then_sends_a_file_and_an_event_and_pause_stops(self):
        s = self.scr
        self.assertIsNone(s.drop_toggle(confirm=lambda t: True))             # no pass yet: nothing happens
        s.drop_set_pass(self.srv.url, self.good_pass())
        asked = []
        self.assertIsNone(s.drop_toggle(confirm=lambda t: asked.append(t) or False))
        self.assertIn(self.srv.url, asked[0])
        self.assertFalse(s.drop.store.load()["enabled"])                     # said no: still off
        p = os.path.join(self.root, "clips", "video_running_101010_a.mp4")
        with open(p, "wb") as f:
            f.write(os.urandom(2500))
        os.utime(p, (time.time() - 60,) * 2)
        s.log_event("Stop")
        self.assertTrue(s.drop_toggle(confirm=lambda t: True))
        self.assertTrue(s.drop.store.load()["enabled"])
        self.pump(lambda: any(i["status"] == "complete" for i in self.srv.items.values()) and any(n["kind"] == "event" for n in self.srv.notes.values()))
        s._drop_refresh()
        self.assertIn("everything sent", s.drop_label.cget("text"))
        self.assertFalse(s.drop_toggle())                                    # already on: this pauses, no question
        self.assertFalse(s.drop.store.load()["enabled"])
        self.assertEqual(s.drop_btn.cget("text"), "Start sending")

    def test_an_event_pressed_before_the_pass_is_sent_later_once(self):
        s = self.scr
        s.log_event("Alarm")
        s.drop_set_pass(self.srv.url, self.good_pass())
        s.drop_toggle(confirm=lambda t: True)
        self.pump(lambda: len(self.srv.notes) == 1)
        s._drop_refresh()
        time.sleep(0.5)
        self.app.update()
        self.assertEqual(len(self.srv.notes), 1)

    def test_a_pass_the_server_refuses_shows_a_sentence_and_a_new_pass_clears_it(self):
        s = self.scr
        p = os.path.join(self.root, "photos", "a.jpg")
        with open(p, "wb") as f:
            f.write(b"x" * 50)
        os.utime(p, (time.time() - 60,) * 2)
        s.drop_set_pass(self.srv.url, make_pass(vis="VIS-OLD111"))           # the fake accepts only TOKEN_OK / srv.token
        s.drop_toggle(confirm=lambda t: True)
        self.pump(lambda: s.drop.status()["blocked"])
        s._drop_refresh()
        self.assertIn("STOPPED", s.drop_label.cget("text"))
        self.assertEqual(s.drop_set_pass(self.srv.url, self.good_pass()), "")
        s.drop_toggle(confirm=lambda t: True)
        self.pump(lambda: any(i["status"] == "complete" for i in self.srv.items.values()))

    def test_forget_removes_the_pass_but_not_the_files(self):
        s = self.scr
        s.drop_set_pass(self.srv.url, self.good_pass())
        s.drop_forget(confirm=lambda t: False)
        self.assertTrue(s.drop.store.load()["token"])
        s.drop_forget(confirm=lambda t: True)
        self.assertEqual(s.drop.store.load()["token"], "")
        self.assertTrue(os.path.isdir(self.root))
        self.assertIn("No visit pass", s.drop_label.cget("text"))

    def test_the_phone_link_button_needs_a_pass_then_shows_the_link_from_the_server(self):
        s = self.scr
        self.assertFalse(s.drop_phone_link())
        s.drop_set_pass(self.srv.url, self.good_pass())
        shown = []
        self.assertTrue(s.drop_phone_link(show=shown.append))
        self.pump(lambda: (self.app.update() or True) and shown)
        self.assertTrue(shown[0].startswith("https://drop.example.test/m/#t="))
        s._save()
        with open(s.path, "r", encoding="utf-8") as f:
            self.assertNotIn("#t=", f.read())                                # the phone's link is not in the progress file
        self.srv.no_phone_host = True
        s.drop.store.save(phone_url="")
        s.drop_phone_link(show=shown.append)
        self.pump(lambda: "No phone link" in s.msg.cget("text"))

    def test_the_missing_list_button_shows_a_shared_review_and_says_so_when_there_is_none(self):
        s = self.scr
        self.assertFalse(s.drop_visit_review())
        s.drop_set_pass(self.srv.url, self.good_pass())
        shown = []
        s.drop_visit_review(show=shown.append)
        self.pump(lambda: (self.app.update() or True) and "No review has been shared" in s.msg.cget("text"))
        self.assertEqual(shown, [])
        self.srv.review = {"id": 3, "generated_at": "2026-12-06T10:00:00Z", "missing": ["Nameplate", "Alarm list"], "questions": [{"text": "What counts as a piece?", "why": "OEE"}], "facts": {"x": "must not be shown"}}
        s.drop_visit_review(show=shown.append)
        self.pump(lambda: (self.app.update() or True) and shown)
        self.assertEqual(shown[0]["missing"], ["Nameplate", "Alarm list"])
        self.assertEqual(shown[0]["questions"][0]["text"], "What counts as a piece?")
        self.assertNotIn("facts", shown[0])                                  # only questions and the missing list are kept

    def test_ask_for_a_review_needs_a_pass_leaves_a_request_and_the_missing_button_mentions_it(self):
        s = self.scr
        self.assertFalse(s.drop_ask_review(note=""))
        self.assertIn("Set the visit pass first", s.msg.cget("text"))
        s.drop_set_pass(self.srv.url, self.good_pass())
        self.assertTrue(s.drop_ask_review(note="HMI photos please"))
        self.pump(lambda: (self.app.update() or True) and "Review asked for" in s.msg.cget("text"))
        self.assertEqual(self.srv.requests[0]["note"], "HMI photos please")
        s.drop_visit_review(show=lambda r: None)
        self.pump(lambda: (self.app.update() or True) and "You asked for a review" in s.msg.cget("text"))
        self.assertNotIn("Review asked for", s.msg.cget("text"))

    def test_the_pass_dialog_opens_and_shows_the_token_as_dots(self):
        win = self.scr.drop_pass_dialog()
        self.app.update()
        entries = [w for w in win.winfo_children() if w.winfo_class() in ("TEntry", "Entry")]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1].cget("show"), "*")
        win.destroy()


if __name__ == "__main__":
    unittest.main()
