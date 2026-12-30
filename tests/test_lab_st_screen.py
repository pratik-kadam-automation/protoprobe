"""The Test lab screen's scenario picker and Structured Text window. Needs a display (skips without one); loopback only, on a free port."""
import gc
import os
import sys
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import lab  # noqa: E402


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
        self.scr = self.app.screens["lab"]
        self.scr.sim_port.set("0")

    def tearDown(self):
        self.scr.close_st()
        self.scr.stop_all()
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def set_text(self, source):
        self.scr.st_text.delete("1.0", "end")
        self.scr.st_text.insert("1.0", source)

    def test_scenario_is_applied_on_start_and_while_running(self):
        self.scr.scenario.set(lab.SCENARIOS["furnace"][0])
        self.scr.choose_scenario()
        self.assertIsNone(self.scr.toggle_sim())
        self.assertEqual(self.scr.sim.scenario, "furnace")
        self.assertIn("SIMULATION: Furnace heat cycles", self.scr.sim_label.cget("text"))
        self.scr.scenario.set(lab.SCENARIOS["offline"][0])
        self.scr.choose_scenario()
        self.assertEqual(self.scr.sim.scenario, "offline")
        self.assertIn("no answer", self.scr.scenario_note.cget("text"))

    def test_run_shows_variables_and_stop_holds_them(self):
        self.scr.open_st()
        self.set_text("VAR n AT %MW0 : INT; hidden : BOOL; END_VAR n := n + 1;")
        self.assertIsNone(self.scr.run_st())                      # starts the simulated PLC by itself
        self.assertTrue(self.scr.sim.running())
        runner = self.scr.sim.program
        deadline = time.time() + 5
        while runner.scans < 2 and time.time() < deadline:
            time.sleep(0.05)
        self.scr.refresh_st()
        self.assertIn("running (SIMULATION)", self.scr.st_status.cget("text"))
        rows = [self.scr.st_table.item(i, "values") for i in self.scr.st_table.get_children()]
        self.assertEqual([r[0] for r in rows], ["n", "hidden"])
        self.scr.stop_st()
        self.assertFalse(runner.running())
        self.assertIn("held", self.scr.st_status.cget("text"))

    def test_mistake_is_said_and_nothing_starts(self):
        self.scr.open_st()
        self.set_text("x := 1;")
        self.assertIn("not declared", self.scr.run_st())
        self.assertIn("Not started", self.scr.st_status.cget("text"))
        self.assertIsNone(self.scr.sim)

    def test_text_survives_closing_the_window(self):
        self.scr.open_st()
        self.set_text("VAR a : INT; END_VAR")
        self.scr.close_st()
        self.scr.open_st()
        self.assertEqual(self.scr.st_text.get("1.0", "end-1c"), "VAR a : INT; END_VAR")

    def test_connection_follows_the_running_program(self):
        self.scr.open_st()
        self.set_text("VAR Level AT %MW7 : REAL := 2.5; END_VAR")
        self.assertIsNone(self.scr.run_st())
        conn = self.app.connections[self.scr.add_sim_connection()]
        self.assertEqual([(t["name"], t["address"], t["data_type"]) for t in conn.tags], [("Sim_Level", 7, "float32_le")])


if __name__ == "__main__":
    unittest.main()
