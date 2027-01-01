"""The Home page's saved jobs: a job comes back with its answers, readings and proved tags; practice is never saved."""
import gc
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import commissioning as cm
import jobs


class Jobs(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.tk, self.pp = tk, pp
        self.dir = tempfile.TemporaryDirectory()
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.workspace_file = os.path.join(self.dir.name, "workspace.json")
        self.app._workspace_blocked = True
        self.s = self.app.screens["commission"]
        self.s.sync = True

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root
        self.dir.cleanup()

    def fill(self):
        for k, v in {"client": "acme", "machine_id": "MC_CCM_001", "machine_name": "Demo strand", "machine_type": "ccm", "plc_make": "mitsubishi", "plc_ip": "192.168.1.50",
                     "gateway_id": "GW_ACME_001_000001", "deployment_id": "DP_ACME_001", "prefix": "S1_", "counters_reset": "Billet_Count"}.items():
            self.s.answer_vars[k].set(v)

    def readings(self):
        """Readings from the simulated PLC, taken with practice mode off so the job is a real one."""
        self.fill()
        self.s._questions_done()
        self.s.practice = __import__("commissioning_screen").PracticePLC()
        for n in range(4):
            if n == 2:
                self.s.find_tags()
            for key, value in self.s.practice_next_values().items():
                if key in self.s.hmi_vars:
                    self.s.hmi_vars[key].set(value)
            self.s.record_reading()
            self.s.moments[-1].at = 1000 + n * cm.MIN_GAP_S

    def test_a_job_comes_back_after_new_machine(self):
        self.readings()
        before = self.s.build_tags()
        self.s.autosave()
        path = jobs.path_for(self.app.workspace_file)
        self.assertEqual([(j["machine"], j["proved"]) for j in jobs.load(path)], [("Demo strand", 5)])
        self.s.new_job()
        self.assertEqual(self.s.collect_answers()["machine_name"], "")
        self.assertEqual(self.s.moments, [])
        home = self.app.screens["dashboard"]
        self.app.show_screen("dashboard")
        self.assertEqual(len(home.tree.get_children()), 1)
        home.continue_last()
        self.assertEqual(self.s.collect_answers()["machine_name"], "Demo strand")
        self.assertEqual(len(self.s.moments), 4)
        self.assertEqual(self.s.build_tags(), before)
        self.s.autosave()
        self.assertEqual(len(jobs.load(path)), 1)

    def test_practice_and_an_empty_form_save_nothing(self):
        path = jobs.path_for(self.app.workspace_file)
        self.s.autosave()
        self.fill()
        self.s.practice_var.set(True)
        self.s.autosave()
        self.assertEqual(jobs.load(path), [])

    def test_a_damaged_file_is_set_aside_not_overwritten(self):
        path = jobs.path_for(self.app.workspace_file)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.fill()
        self.s.autosave()
        self.assertEqual(len(jobs.load(path)), 1)
        self.assertTrue(any("damaged" in n for n in os.listdir(self.dir.name)))


if __name__ == "__main__":
    unittest.main()
