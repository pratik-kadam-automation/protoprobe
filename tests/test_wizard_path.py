"""The Workflow screen: steps are ticked only from real app state; the JSON buttons give the test JSON and the M300 report template."""
import gc
import json
import os
import sys
import tkinter
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import protoprobe as pp  # noqa: E402
import wizard_path as workflow  # noqa: E402

BASE = {"has_connection": False, "reads_ok": False, "tags": 0, "polling": False, "values_flowing": False, "mapped": 0, "roles_set": False, "flow_ready": False}


class Steps(unittest.TestCase):
    def test_nothing_done_points_at_step_one(self):
        rows, first = workflow.steps_status(dict(BASE))
        self.assertEqual(first, 0)
        self.assertFalse(any(r[4] for r in rows))

    def test_steps_tick_from_state_and_the_last_is_never_ticked(self):
        s = dict(BASE, has_connection=True, reads_ok=True, tags=3, values_flowing=True, mapped=2, roles_set=True, flow_ready=True)
        rows, first = workflow.steps_status(s)
        self.assertIsNone(first)
        self.assertEqual([r[4] for r in rows], [True] * 5 + [False])

    def test_first_open_step_is_the_first_missing_one(self):
        _, first = workflow.steps_status(dict(BASE, has_connection=True, reads_ok=True, tags=2, values_flowing=True))
        self.assertEqual(first, 2)


class Screen(unittest.TestCase):
    def test_gateway_template_is_copied_with_names_only(self):
        old = getattr(tkinter, "_default_root", None)
        app = pp.App()
        try:
            c = pp.Connection("plc", "modbus_tcp", {}, "Modbus_TCP")
            c.tags = [{"name": "t1", "output": "Sim_Speed"}]
            app.connections["plc"] = c
            screen = app.screens["workflow"]
            payload, _ = screen.copy_json("gateway")
            self.assertEqual(sorted(payload), ["data", "deployment_id", "gateway_id"])
            self.assertEqual(json.loads(screen.clipboard_get())["data"], {"Sim_Speed": "Sim_Speed"})
            payload, _ = screen.copy_json("values")
            self.assertIn("timestamp", payload)
        finally:
            app.destroy()
            tkinter._default_root = old
            gc.collect()


if __name__ == "__main__":
    unittest.main()
