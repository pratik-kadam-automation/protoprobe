"""The site interview list (rules only, no network, no AI), the phone server's capture-time stamping and resent-upload handling, and the list on the Guided checklist screen."""
import gc
import http.client
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import guided  # noqa: E402
import interview  # noqa: E402
import phone_server as ps  # noqa: E402

NOW = 1700000000.0


def touch(root, sub, name, data=b"x"):
    os.makedirs(os.path.join(root, sub), exist_ok=True)
    with open(os.path.join(root, sub, name), "wb") as f:
        f.write(data)


class Rules(unittest.TestCase):
    def test_every_item_has_its_texts_and_a_label_the_phone_page_knows(self):
        known = dict(ps.LABELS)
        self.assertEqual(len(interview.KEYS), len(set(interview.KEYS)))
        for i in interview.ITEMS:
            for k in ("title", "ask", "why", "how", "group"):
                self.assertTrue(i[k], i["key"] + " " + k)
            self.assertIn(i["how"], ("video", "photo", "voice", "file"))
            for l in i["labels"]:
                self.assertIn(l, known, l)

    def test_nothing_is_claimed_without_files(self):
        self.assertEqual(interview.coverage(""), {})
        self.assertEqual(interview.coverage("/no/such/folder"), {})
        rows = interview.status({})
        self.assertTrue(all(r["state"] == "missing" for r in rows))

    def test_files_and_notes_with_a_label_cover_their_item(self):
        d = tempfile.mkdtemp()
        touch(d, "photos", "hmi_running_101500_a.jpg")
        touch(d, "clips", "video_running_101600_b.mp4")
        touch(d, "clips", "video_stopped_101700_b.mp4.part")                     # an unfinished upload does not count
        touch(d, "logs", "note_voice_stops_102000.txt")
        touch(d, "audio", "voice_output_103000_v.m4a")
        touch(d, "photos", "other_101010_x.jpg")
        touch(d, "photos", "random_name.jpg")
        c = interview.coverage(d)
        self.assertEqual(c, {"hmi_running": 1, "video_running": 1, "voice_stops": 1, "voice_output": 1})
        st = {r["key"]: r for r in interview.status(c)}
        self.assertEqual(st["run_video"]["state"], "have")
        self.assertEqual(st["stop_video"]["state"], "missing")
        self.assertEqual(st["voice_stops"]["state"], "have")

    def test_a_skip_needs_text_and_a_file_wins_over_a_skip(self):
        rows = {r["key"]: r for r in interview.status({}, {"drawing": "  ", "program": "customer has no program export"})}
        self.assertEqual(rows["drawing"]["state"], "missing")
        self.assertEqual(rows["program"]["state"], "skipped")
        rows = {r["key"]: r for r in interview.status({"program": 2}, {"program": "x"})}
        self.assertEqual(rows["program"]["state"], "have")

    def test_the_phone_list_puts_missing_first_and_hides_nothing_secret(self):
        pl = interview.phone_list({"video_running": 1}, {"drawing": "none on site"})
        self.assertEqual(pl[0]["state"], "missing")
        self.assertEqual([r["key"] for r in pl if r["state"] == "have"], ["run_video"])
        self.assertEqual(pl[-1]["state"], "skipped")
        self.assertEqual(set(pl[0]), {"key", "group", "title", "ask", "how", "label", "count", "state"})

    def test_the_site_report_lists_the_interview(self):
        st = guided.new_state()
        d = tempfile.mkdtemp()
        touch(d, "clips", "video_running_101600_b.mp4")
        st["folder"] = d
        st["interview_skipped"] = {"drawing": "no drawings on site"}
        text = guided.report_text(st)
        self.assertIn("Interview list: 1 of 15 collected, 1 skipped", text)
        self.assertIn("[x] Video: the machine running (1)", text)
        self.assertIn("(skipped: no drawings on site)", text)

    def test_saved_skips_survive_and_unknown_ones_are_dropped(self):
        st = guided.new_state()
        st["interview_skipped"] = {"drawing": "none", "bogus": "x"}
        path = os.path.join(tempfile.mkdtemp(), "g.json")
        self.assertTrue(guided.save(path, st))
        back = guided.load(path)
        self.assertEqual(back["interview_skipped"], {"drawing": "none"})


class PhoneBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "visit", "day")
        os.makedirs(self.root)
        self.files, self.events = [], []
        self.clock = [NOW]
        self.make_server()

    def make_server(self):
        self.srv = ps.PhoneServer(lambda: self.root, lambda *a: self.files.append(a), lambda *a: self.events.append(a), host="127.0.0.1", max_file_mb=1, now=lambda: self.clock[0])
        self.port = self.srv.start()

    def tearDown(self):
        self.srv.stop()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        sep = "&" if "?" in path else "?"
        c.request(method, path + f"{sep}t={self.srv.token}", body=body, headers={"Content-Length": str(len(body))} if body is not None else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if data[:1] in (b"{", b"[") else data)


class Phone(PhoneBase):
    def test_time_endpoint_and_contact(self):
        self.assertIsNone(self.srv.last_contact)
        code, j = self.call("GET", "/api/time")
        self.assertEqual((code, j["ms"]), (200, int(NOW * 1000)))
        self.assertEqual(self.srv.last_contact, NOW)

    def test_status_carries_the_interview_list_and_follows_the_folder(self):
        code, s = self.call("GET", "/api/status")
        self.assertEqual(code, 200)
        self.assertEqual(len(s["interview"]), 15)
        self.assertEqual(s["interview"][0]["state"], "missing")
        self.call("POST", "/api/file?label=video_running&name=run.mp4", b"clip")
        s = self.call("GET", "/api/status")[1]
        self.assertEqual([r["key"] for r in s["interview"] if r["state"] == "have"], ["run_video"])

    def test_a_late_file_is_stamped_with_when_it_was_taken_not_when_it_arrived(self):
        taken_ms = (NOW - 1800) * 1000                                          # half an hour before it arrived (the phone was out of reach)
        code, j = self.call("POST", f"/api/file?label=hmi_stopped&name=a.jpg&cid=cAAA&captured={int(taken_ms) - 5000}&offset=5000", b"jpeg")
        self.assertEqual(code, 200)
        stamp = time.strftime("%H%M%S", time.localtime(NOW - 1800))
        self.assertIn(f"hmi_stopped_{stamp}_a.jpg", j["saved"])
        log = open(os.path.join(self.root, "logs", ps.CLOCK_LOG), encoding="utf-8").read().splitlines()
        self.assertEqual(len(log), 2)
        cols = log[1].split(",")
        self.assertEqual((cols[2], cols[3], cols[5], cols[6], cols[7]), (str(int(taken_ms) - 5000), "5000", "1800", "cAAA", "yes"))

    def test_a_wrong_phone_date_is_ignored_and_the_arrival_time_is_used(self):
        code, j = self.call("POST", "/api/file?label=machine&name=b.jpg&captured=1000&offset=0", b"jpeg")
        self.assertEqual(code, 200)
        self.assertIn(time.strftime("%H%M%S", time.localtime(NOW)), j["saved"])
        self.assertTrue(open(os.path.join(self.root, "logs", ps.CLOCK_LOG), encoding="utf-8").read().strip().endswith(",no"))

    def test_the_same_upload_sent_again_is_saved_once_even_after_a_restart(self):
        url = "/api/file?label=program&name=tags.csv&cid=cDUP&captured=1700000000000&offset=0"
        self.assertEqual(self.call("POST", url, b"a,b")[0], 200)
        code, j = self.call("POST", url, b"a,b")
        self.assertEqual((code, j.get("again")), (200, True))
        self.srv.stop()
        self.make_server()                                                       # the laptop app was restarted: the log on disk remembers
        self.assertTrue(self.call("POST", url, b"a,b")[1].get("again"))
        self.assertEqual(len(os.listdir(os.path.join(self.root, "logs"))), 1 + 1)   # tags.csv + the clock log
        self.assertEqual(len(self.files), 1)

    def test_a_note_and_an_event_keep_the_time_they_were_made(self):
        ms = int((NOW - 600) * 1000)
        self.assertEqual(self.call("POST", "/api/note", json.dumps({"text": "alarm 12 = door", "label": "voice_stops", "cid": "cN1", "captured": ms, "offset": 0}).encode())[0], 200)
        names = os.listdir(os.path.join(self.root, "logs"))
        self.assertTrue(any(n.startswith("note_voice_stops_" + time.strftime("%H%M%S", time.localtime(NOW - 600))) for n in names), names)
        self.assertEqual(self.call("POST", "/api/event", json.dumps({"what": "Stop", "cid": "cE1", "captured": ms, "offset": 0}).encode())[0], 200)
        self.assertEqual(self.events[-1][0], "Stop")
        self.assertAlmostEqual(self.events[-1][2], NOW - 600, places=0)
        self.assertEqual(self.call("POST", "/api/event", json.dumps({"what": "Stop", "cid": "cE1", "captured": ms, "offset": 0}).encode())[1].get("again"), True)
        self.assertEqual(len(self.events), 1)

    def test_the_page_keeps_things_on_the_phone_and_sends_later(self):
        page = self.call("GET", "/")[1].decode("utf-8")
        for needle in ("indexedDB", "Laptop out of reach", "beforeunload", "/api/time", "captured=", "discard"):
            self.assertIn(needle, page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)


class Screen(unittest.TestCase):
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
        self.root = os.path.join(self.tmp.name, "visit")
        self.scr.state["folder"] = self.root

    def tearDown(self):
        self.scr.phone_stop()
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root
        self.tmp.cleanup()

    def test_the_list_shows_what_is_missing_and_ticks_when_a_file_arrives(self):
        self.scr._iv_refresh()
        self.assertEqual(len(self.scr.iv_tree.get_children()), 15)
        self.assertIn("0 of 15 collected", self.scr.iv_summary.cget("text"))
        self.assertTrue(self.scr.iv_tree.item("run_video")["values"][0].startswith("MISSING"))
        touch(self.root, "clips", "video_running_101600_late.mp4")              # arrives later, after the phone was out of reach
        self.scr._iv_refresh()
        self.assertTrue(self.scr.iv_tree.item("run_video")["values"][0].startswith("have"))
        self.assertIn("1 of 15 collected", self.scr.iv_summary.cget("text"))

    def test_a_skip_needs_a_reason_and_can_be_undone(self):
        self.scr._iv_refresh()
        self.scr.iv_tree.selection_set("drawing")
        self.assertIn("reason", self.scr.iv_skip(reason="  "))
        self.assertEqual(self.scr.state["interview_skipped"], {})
        self.assertIsNone(self.scr.iv_skip(reason="the plant has none"))
        self.assertTrue(self.scr.iv_tree.item("drawing")["values"][0].startswith("skipped"))
        self.scr.iv_unskip()
        self.assertTrue(self.scr.iv_tree.item("drawing")["values"][0].startswith("MISSING"))

    def test_an_event_from_the_phone_keeps_its_own_time(self):
        self.scr.phone_start()
        srv = self.scr.phone
        ms = int((time.time() - 900) * 1000)
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        body = json.dumps({"what": "Alarm", "cid": "cEV", "captured": ms, "offset": 0}).encode()
        c.request("POST", f"/api/event?t={srv.token}", body=body, headers={"Content-Length": str(len(body))})
        self.assertEqual(c.getresponse().status, 200)
        end = time.time() + 5
        while time.time() < end and not self.scr.state["events"]:
            self.app.update()
            time.sleep(0.02)
        self.assertAlmostEqual(self.scr.state["events"][-1]["at"], ms / 1000.0, delta=1)
        self.scr._iv_refresh()
        self.assertIn("in touch", self.scr.iv_phone.cget("text"))


if __name__ == "__main__":
    unittest.main()
