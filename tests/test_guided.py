"""The guided checklist: the steps and the progress rules (pure), the saved file, and the screen (under a virtual display). Synthetic names only."""
import gc
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import guided  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "guided-checklist.json")


class Engine(unittest.TestCase):
    def test_every_step_has_text_and_unique_key(self):
        keys = [s["key"] for s in guided.STEPS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys, ["safety", "evidence", "phone_log", "final"])                       # safety and permission come first
        for s in guided.STEPS:
            for f in ("title", "what", "why", "how"):
                self.assertTrue(s[f], (s["key"], f))
            if s.get("kind") == "items":
                self.assertIn(s["items_key"], guided.ITEM_SETS)

    def test_nothing_is_ticked_for_the_engineer_and_skip_needs_a_reason(self):
        st = guided.new_state()
        self.assertEqual(guided.progress(st), {"collected": 0, "collect": 15, "final": 0, "finals": len(guided.FINAL)})
        self.assertIn("reason", guided.set_status(st, "evidence", "skipped", ""))
        self.assertIsNone(guided.set_status(st, "safety", "done", "customer agreed by message"))
        self.assertEqual(guided.set_status(st, "comms", "done"), "unknown step")
        self.assertEqual(guided.set_status(st, "safety", "weird"), "unknown status")

    def test_final_items(self):
        st = guided.new_state()
        guided.set_item(st, "final", "vpn", True)
        guided.set_item(st, "final", "stored", False, "still on the phone")          # explained counts as answered
        self.assertEqual(guided.progress(st)["final"], 2)
        self.assertEqual(guided.set_item(st, "final", "bogus", True), "unknown item")

    def test_notes_from_the_old_seven_steps_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "guided.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"schema": 1, "steps": {"comms": {"status": "done", "note": "IP was on the drawing"}},
                           "items": {"good_enough": {"alarm": {"done": False, "note": "no alarm today"}}, "final": {}}}, f)
            st = guided.load(p)
            guided.save(p, st)
            again = guided.load(p)                                                  # and not twice after a second start
            self.assertEqual(again["old_notes"], ["Find the PLC: IP was on the drawing", "Do I have enough?: no alarm today"])
            self.assertIn("IP was on the drawing", guided.report_text(again))

    def test_the_final_check_carries_the_no_dummy_lines(self):
        text = " ".join(t for _, t in guided.FINAL).lower()
        self.assertIn("no test or dummy", text)
        self.assertIn("real plc tag", text)
        self.assertIn("never send a demo", guided.NO_DUMMY.lower())

    def test_hints_only_describe_they_never_claim_done(self):
        self.assertIn("No connection", guided.hints({"connections": 0})["comms"])
        self.assertIn("No value read yet", guided.hints({"connections": 1, "reads_ok": False})["comms"])
        self.assertIn("looked OK", guided.hints({"connections": 1, "reads_ok": True, "polling": 1})["comms"])
        self.assertIn("2 required", guided.hints({"connections": 1, "answers_missing": 2})["questions"])
        self.assertNotIn("questions", guided.hints({"connections": 1}))

    def test_events_get_the_laptop_time(self):
        st = guided.new_state()
        e = guided.add_event(st, "Stop", "belt jam", now=1_700_000_000)
        self.assertEqual(e["what"], "Stop")
        self.assertRegex(e["clock"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")

    def test_folders_are_made_inside_the_base_only(self):
        with tempfile.TemporaryDirectory() as base:
            path, err = guided.make_folders(base, "Acme", "Press 1", "2026-12-04")
            self.assertEqual(err, "")
            for sub in ("photos", "clips", "audio", "logs"):
                self.assertTrue(os.path.isdir(os.path.join(path, sub)))
            p2, e2 = guided.make_folders(base, "../../evil", "x", "2026-12-04")
            self.assertTrue(os.path.realpath(p2).startswith(os.path.realpath(base)))
            self.assertEqual(guided.make_folders(base, "", "x")[1], "Type both the customer and the machine name first.")

    def test_files_are_copied_by_kind_never_overwritten_and_big_ones_warned(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as root:
            paths = []
            for n in ("a.jpg", "b.MP4", "c.m4a", "d.txt"):
                p = os.path.join(src, n)
                with open(p, "wb") as f:
                    f.write(b"x" * 10)
                paths.append(p)
            st = guided.new_state()
            copied, problems, warnings = guided.import_files(st, root, paths)
            self.assertEqual((len(copied), problems, warnings), (4, [], []))
            self.assertTrue(os.path.isfile(os.path.join(root, "photos", "a.jpg")))
            self.assertTrue(os.path.isfile(os.path.join(root, "clips", "b.MP4")))
            self.assertTrue(os.path.isfile(os.path.join(root, "audio", "c.m4a")))
            self.assertTrue(os.path.isfile(os.path.join(root, "logs", "d.txt")))
            copied2, _, _ = guided.import_files(st, root, paths[:1])
            self.assertEqual(copied2, ["a_2.jpg"])
            self.assertTrue(os.path.isfile(paths[0]))                               # the original stays
            self.assertIn("5 files" if False else "photos", guided.report_text(st))
            _, problems, _ = guided.import_files(st, root, [os.path.join(src, "missing.jpg")])
            self.assertEqual(len(problems), 1)
            guided.BIG_FILE_MB, old = 0, guided.BIG_FILE_MB
            try:
                _, _, warnings = guided.import_files(st, root, paths[:1])
                self.assertEqual(len(warnings), 1)
            finally:
                guided.BIG_FILE_MB = old

    def test_report_lists_notes_open_items_and_events(self):
        st = guided.new_state()
        guided.set_status(st, "safety", "done")
        guided.set_note(st, "final", "gateway is in the left panel")
        guided.add_event(st, "Stop", "jam")
        text = guided.report_text(st)
        for words in ("record: yes", "left panel", "Phone log:", "[ ] VPN works"):
            self.assertIn(words, text)


class Saving(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "guided.json")
            st = guided.new_state()
            guided.set_status(st, "safety", "done", "ok")
            guided.set_item(st, "final", "vpn", True, "checked by phone")
            guided.add_event(st, "Stop", "x", now=1_700_000_000)
            st["customer"] = "Acme"
            self.assertTrue(guided.save(p, st))
            back = guided.load(p)
            self.assertEqual(guided.status_of(back, "safety"), "done")
            self.assertTrue(guided.item_state(back, "final", "vpn")["done"])
            self.assertEqual(back["events"][0]["what"], "Stop")
            self.assertEqual(back["customer"], "Acme")

    def test_damaged_and_newer_files_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "guided.json")
            with open(p, "w") as f:
                f.write("{not json")
            st = guided.load(p)
            self.assertEqual(st["steps"], {})
            with open(p, "w") as f:
                json.dump({"schema": 99, "steps": {"safety": {"status": "done", "note": ""}}}, f)
            st = guided.load(p)
            self.assertTrue(st.get("read_only"))
            self.assertFalse(guided.save(p, st))
            with open(p) as fh:
                self.assertEqual(json.load(fh)["schema"], 99)

    def test_junk_values_in_a_file_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "guided.json")
            with open(p, "w") as f:
                json.dump({"schema": 1, "steps": {"safety": {"status": "weird"}, "ghost": {"status": "done"}}, "items": {"final": {"vpn": "x"}}, "events": [1, {"at": "x"}]}, f)
            st = guided.load(p)
            self.assertEqual(st["steps"], {})
            self.assertEqual(st["events"], [])

    def test_the_shared_definition_matches_the_fixture(self):
        want = guided.export_definition()
        if os.environ.get("WRITE_FIXTURE"):
            with open(FIXTURE, "w", encoding="utf-8") as f:
                json.dump(want, f, indent=2, sort_keys=True)
        with open(FIXTURE, encoding="utf-8") as f:
            self.assertEqual(json.load(f), json.loads(json.dumps(want)))

    def test_public_repo_hygiene(self):
        import re
        text = json.dumps(guided.export_definition())
        self.assertFalse(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text))


class Screen(unittest.TestCase):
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
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root
        self.tmp.cleanup()

    def test_the_screen_asks_nothing_that_another_screen_holds(self):
        scr = self.app.screens["guided"]
        self.assertIn("guided", self.app.nav_buttons)
        self.assertEqual(list(scr.sections), ["evidence", "phone_log", "final"])
        self.assertTrue(scr.sections["evidence"]["open"])
        scr.attach(os.path.join(self.tmp.name, "guided.json"))
        scr.permission.set(True)
        scr._permission_changed()
        self.assertEqual(guided.status_of(guided.load(scr.path), "safety"), "done")
        self.assertIn("0 of 15 collected", scr.progress.cget("text"))

    def test_every_machine_has_its_own_visit(self):
        scr, com = self.app.screens["guided"], self.app.screens["commission"]
        self.app.workspace_file = os.path.join(self.tmp.name, "workspace.json")
        scr.attach(os.path.join(self.tmp.name, "guided.json"))
        scr.log_event("Stop")                                            # begun before the machine had a name: it moves along
        com.answer_vars["machine_name"].set("Press 1")
        com.job_id = "job-1"
        scr.fill_names()
        self.assertEqual((os.path.basename(scr.path), len(scr.state["events"]), scr.machine_var.get()), ("visit-job-1.json", 1, "Press 1"))
        folder = scr.visit_folder()
        scr.phone_start()
        com.new_job()
        com.answer_vars["machine_name"].set("Press 2")
        com.job_id = "job-2"
        scr.fill_names()
        self.assertIsNone(scr.phone, "the phone page belonged to Press 1")
        self.assertEqual((scr.state["events"], scr.state["folder"], scr.machine_var.get()), ([], "", "Press 2"))
        self.assertNotEqual(scr.visit_folder(), folder)
        com.new_job(save=False)
        com.job_id = "job-1"
        scr.fill_names()
        self.assertEqual((len(scr.state["events"]), scr.visit_folder()), (1, folder))

    def test_events_and_folders_and_items(self):
        scr = self.app.screens["guided"]
        scr.attach(os.path.join(self.tmp.name, "guided.json"))
        scr.log_event("Stop")
        self.assertEqual(scr.event_list.size(), 1)
        scr.customer_var.set("Acme")
        scr.machine_var.set("Press 1")
        self.app.workspace_file = os.path.join(self.tmp.name, "workspace.json")
        self.assertIsNone(scr.create_folders())
        self.assertTrue(os.path.isdir(os.path.join(self.tmp.name, "evidence", "Acme", "Press 1")))
        var, nvar = scr.item_vars[("final", "vpn")]
        var.set(True)
        scr._item_changed("final", "vpn")
        self.assertTrue(guided.item_state(scr.state, "final", "vpn")["done"])
        self.assertIn("Phone log:", scr.report())

    def test_add_files_copies_into_the_visit_folder(self):
        scr = self.app.screens["guided"]
        scr.attach(os.path.join(self.tmp.name, "guided.json"))
        self.app.workspace_file = os.path.join(self.tmp.name, "workspace.json")
        p = os.path.join(self.tmp.name, "hmi.png")
        with open(p, "wb") as f:
            f.write(b"png")
        copied = scr.add_files([p])
        self.assertEqual(copied, ["hmi.png"])
        self.assertIn("1 photos", scr.files_label.cget("text"))
        self.assertTrue(os.path.isdir(scr.state["folder"]))
        back = guided.load(os.path.join(self.tmp.name, "guided.json"))
        self.assertEqual(back["files"][0]["name"], "hmi.png")

    def test_details_are_hidden_until_asked(self):
        scr = self.app.screens["guided"]
        sec = scr.sections["evidence"]
        self.assertFalse(sec["detail_open"])
        scr.toggle_detail("evidence")
        self.assertTrue(sec["detail_open"])


if __name__ == "__main__":
    unittest.main()
