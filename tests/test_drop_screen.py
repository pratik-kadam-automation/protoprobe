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

    def pump(self, until, seconds=30):                 # 8 s was too short once on a loaded Windows release runner
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.05)
        self.assertTrue(until())

    def good_pass(self):
        self.srv.token = make_pass()
        return self.srv.token

    def test_the_key_is_checked_saved_privately_and_starts_sending_by_itself(self):
        s = self.scr
        self.assertIn("No visit key", s.drop_label.cget("text"))
        self.assertIn("address", s.drop_set_pass("", make_pass()).lower())
        self.assertIn("https", s.drop_set_pass("http://plant.example.test", make_pass()))
        self.assertIn("does not look like a visit key", s.drop_set_pass(self.srv.url, "not-a-pass"))
        self.assertEqual(s.drop_set_pass(self.srv.url, self.good_pass()), "")
        cfg = s.drop.store.load()
        self.assertEqual(cfg["url"], self.srv.url)
        self.assertTrue(cfg["enabled"])                                      # nothing else to press
        self.assertNotIn("paused", s.drop_label.cget("text"))
        s._save()
        with open(s.path, "r", encoding="utf-8") as f:
            self.assertNotIn(cfg["token"].split(".")[2], f.read())         # the pass is not in the progress file

    def test_setting_the_key_sends_a_file_and_an_event_with_no_question_and_pause_stops_it(self):
        s = self.scr
        self.assertIsNone(s.drop_toggle(confirm=lambda t: True))             # no key yet: nothing happens
        p = os.path.join(self.root, "clips", "video_running_101010_a.mp4")
        with open(p, "wb") as f:
            f.write(os.urandom(2500))
        os.utime(p, (time.time() - 60,) * 2)
        s.log_event("Stop")
        s.drop_set_pass(self.srv.url, self.good_pass())
        self.assertTrue(s.drop.store.load()["enabled"])
        self.pump(lambda: any(i["status"] == "complete" for i in self.srv.items.values()) and any(n["kind"] == "event" for n in self.srv.notes.values()))
        s._drop_refresh()
        self.assertIn("everything sent", s.drop_label.cget("text"))
        self.assertFalse(s.drop_toggle())                                    # on: this pauses, no question
        self.assertFalse(s.drop.store.load()["enabled"])
        self.assertEqual(s.drop_btn.cget("text"), "Start sending")
        self.assertTrue(s.drop_toggle(confirm=lambda t: self.fail("no question is asked any more")))
        self.assertTrue(s.drop.store.load()["enabled"])

    def test_a_one_piece_visit_key_fills_in_the_address_and_the_pass(self):
        import base64
        s = self.scr
        tok = self.good_pass()
        key = "PPV1." + base64.urlsafe_b64encode(json.dumps({"u": self.srv.url, "t": tok}).encode()).decode().rstrip("=")
        self.assertEqual(s.drop_set_pass("", key), "")
        cfg = s.drop.store.load()
        self.assertEqual((cfg["url"], cfg["token"], cfg["enabled"]), (self.srv.url, tok, True))

    def test_enrolling_the_laptop_keeps_the_secret_only_in_the_profile_and_opens_a_visit_for_the_folder(self):
        import base64
        s = self.scr
        self.assertIn("enrolment key", s.drop_enrol("nonsense", self.srv.url))
        key = "PPE1." + base64.urlsafe_b64encode(json.dumps({"u": self.srv.url, "s": self.srv.laptop_secret}).encode()).decode().rstrip("=")
        self.assertEqual(s.drop_enrol(key), "")
        cfg = s.drop.store.load()
        self.assertEqual((cfg["laptop_url"], cfg["laptop_secret"], cfg["token"], cfg["enabled"]), (self.srv.url, self.srv.laptop_secret, "", True))
        s._save()
        with open(s.path, "r", encoding="utf-8") as f:
            self.assertNotIn(self.srv.laptop_secret, f.read())               # not in the progress file
        p = os.path.join(self.root, "photos", "nameplate_101010_a.jpg")
        with open(p, "wb") as f:
            f.write(b"x" * 400)
        os.utime(p, (time.time() - 60,) * 2)
        self.pump(lambda: s.drop.store.load()["token"] and any(i["status"] == "complete" for i in self.srv.items.values()))
        self.assertEqual(len(self.srv.laptop_visits), 1)

    def test_a_labelled_file_for_an_interview_line_gets_the_label_in_its_name_and_ticks_the_line(self):
        s = self.scr
        src = os.path.join(self.tmp.name, "IMG 1.jpg")
        with open(src, "wb") as f:
            f.write(b"x" * 100)
        s.iv_tree.selection_set("nameplate")
        self.app.update()
        self.assertEqual(s.iv_add_files([src]), "")
        names = os.listdir(os.path.join(self.root, "photos"))
        self.assertTrue(any(n.startswith("nameplate_") and n.endswith("_IMG_1.jpg") for n in names), names)
        self.assertEqual(s._iv_rows["nameplate"]["state"], "have")
        s.iv_tree.selection_set("voice_stops")
        self.app.update()
        self.assertEqual(s.iv_type_answer("It stops when the air drops."), "")
        self.assertTrue(any(n.startswith("note_voice_stops_") for n in os.listdir(os.path.join(self.root, "logs"))))
        self.assertEqual(s._iv_rows["voice_stops"]["state"], "have")

    def test_help_data_is_written_into_the_visit_folder_without_addresses(self):
        s = self.scr
        self.assertEqual(s.send_help_data(), "")
        names = os.listdir(os.path.join(self.root, "logs"))
        self.assertTrue(any(n.startswith("help_") and n.endswith("_diagnostics.txt") for n in names), names)

    def test_an_event_pressed_before_the_pass_is_sent_later_once(self):
        s = self.scr
        s.log_event("Alarm")
        s.drop_set_pass(self.srv.url, self.good_pass())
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
        self.pump(lambda: s.drop.status()["blocked"])
        s._drop_refresh()
        self.assertIn("STOPPED", s.drop_label.cget("text"))
        self.assertEqual(s.drop_set_pass(self.srv.url, self.good_pass()), "")
        self.pump(lambda: any(i["status"] == "complete" for i in self.srv.items.values()))

    def test_forget_removes_the_pass_but_not_the_files(self):
        s = self.scr
        s.drop_set_pass(self.srv.url, self.good_pass())
        s.drop_forget(confirm=lambda t: False)
        self.assertTrue(s.drop.store.load()["token"])
        s.drop_forget(confirm=lambda t: True)
        self.assertEqual(s.drop.store.load()["token"], "")
        self.assertTrue(os.path.isdir(self.root))
        self.assertIn("No visit key", s.drop_label.cget("text"))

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

    def test_the_enrol_dialog_opens_with_the_key_as_dots(self):
        win = self.scr.drop_enrol_dialog()
        self.app.update()
        entries = [w for w in win.winfo_children() if w.winfo_class() in ("TEntry", "Entry")]
        self.assertEqual(entries[0].cget("show"), "*")
        win.destroy()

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
        self.assertEqual(entries[0].cget("show"), "*")
        win.destroy()


if __name__ == "__main__":
    unittest.main()
