"""The copy-and-paste output JSON built from ticked tags (output_json.py) and its tick controls on Live values."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import output_json as oj  # noqa: E402


def conn(tags, values):
    return types.SimpleNamespace(tags=tags, latest_values=values)


IDS = {"deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001_000001", "machine_id": "MC_ACME_001"}


class Build(unittest.TestCase):
    def test_only_ticked_tags_appear_under_their_chosen_name(self):
        c = conn([{"name": "tag1", "output": "machine status"}, {"name": "tag2"}], {"tag1": 1, "tag2": 9})
        payload, warnings = oj.build_output(IDS, {"plc": c}, "values", now=1700000000)
        self.assertEqual(payload, {**IDS, "timestamp": 1700000000, "data": {"machine status": 1}})
        self.assertEqual(warnings, [])
        self.assertEqual(list(payload)[:3], ["deployment_id", "gateway_id", "machine_id"])

    def test_names_only_mode_is_a_template(self):
        c = conn([{"name": "tag1", "output": "machine status"}], {})
        payload, _ = oj.build_output(IDS, {"plc": c}, "names", now=1)
        self.assertEqual(payload["data"], {"machine status": "machine status"})

    def test_gateway_template_has_only_ids_and_data(self):
        c = conn([{"name": "tag1", "output": "Sim_Speed"}], {})
        payload, warnings = oj.build_output(IDS, {"plc": c}, "gateway", now=1)
        self.assertEqual(list(payload), ["deployment_id", "gateway_id", "data"])
        self.assertEqual(payload["data"], {"Sim_Speed": "Sim_Speed"})
        self.assertEqual(warnings, [])

    def test_warnings_say_what_is_missing(self):
        c = conn([{"name": "a", "output": "x"}, {"name": "b", "output": "x"}], {"a": 1})
        payload, warnings = oj.build_output({}, {"plc": c}, "values", now=1)
        text = " ".join(warnings)
        self.assertIn("more than one tag", text)
        self.assertIn("No value yet", text)
        self.assertIn("deployment_id is empty", text)
        _, none = oj.build_output(IDS, {"plc": conn([{"name": "a"}], {})}, "values", now=1)
        self.assertTrue(any("No tag is ticked" in w for w in none))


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
        self.conn = pp.Connection("plc", "modbus_tcp", {"ip": "192.0.2.1", "port": 502, "unit_id": 1})
        self.conn.tags = [{"name": "tag1", "address": 1, "data_type": "uint16"}, {"name": "tag2", "address": 2, "data_type": "uint16"}]
        self.conn.latest_values = {"tag1": 1, "tag2": 7}
        self.app.connections["plc"] = self.conn
        self.live = self.app.screens["live_values"]
        self.live.refresh()

    def tearDown(self):
        self.app.destroy()
        self.tk._default_root = self._saved_root

    def test_tick_name_and_json_text(self):
        self.live.live_tree.selection_set("plc::tag1")
        self.live.include_selected(name="machine status")
        self.assertEqual(self.conn.tags[0]["output"], "machine status")
        self.assertIn("machine status", self.live.live_tree.item("plc::tag1")["values"][0])
        self.assertTrue(self.live.live_tree.selection())           # selection survives the refresh
        self.live.out_ids["machine_id"].set("MC_ACME_001")
        text = self.live.out_text.get("1.0", "end")
        self.assertIn('"machine status": 1', text)
        self.assertIn('"machine_id": "MC_ACME_001"', text)
        self.assertNotIn("tag2", text)
        self.live.out_mode.set("names"); self.live.render_output()
        self.assertIn('"machine status": "machine status"', self.live.out_text.get("1.0", "end"))
        self.live.remove_selected()
        self.assertNotIn("output", self.conn.tags[0])

    def _scan_row(self, name, tag):
        return {"conn_name": "plc", "job_label": "j", "name": name, "type_label": "word", "changed": True, "raw_value": 1, "latest": 1,
                "tag": tag, "changed_count": 2, "snapshots": 3}

    def test_scan_results_add_and_include(self):
        from tkinter import messagebox
        orig = messagebox.showinfo
        messagebox.showinfo = lambda *a, **k: None
        try:
            scan = self.app.screens["scan_results"]
            self.app.scan_results[:] = [self._scan_row("D100", {"name": "D100", "address": 100, "data_type": "int16"})]
            scan.refresh()
            scan.tree.selection_set(scan.tree.get_children()[0])
            scan.add_selected(output=True, output_name="production count")
            tag = next(t for t in self.conn.tags if t["name"] == "D100")
            self.assertEqual(tag["output"], "production count")
            # the same row again: the existing tag is kept and only gets the (new) name
            scan.tree.selection_set(scan.tree.get_children()[0])
            scan.add_selected(output=True, output_name="parts")
            self.assertEqual([t["name"] for t in self.conn.tags].count("D100"), 1)
            self.assertEqual(tag["output"], "parts")
            # plain Add leaves the output name alone
            scan.tree.selection_set(scan.tree.get_children()[0])
            scan.add_selected()
            self.assertEqual(tag["output"], "parts")
        finally:
            messagebox.showinfo = orig

    def test_output_screen_json_has_the_commissioning_ids_and_the_ticked_names(self):
        import json
        com = self.app.screens["commission"]
        com.answer_vars["gateway_id"].set("GW_ACME_001_000001")
        com.answer_vars["deployment_id"].set("DP_ACME_001")
        com.answer_vars["machine_id"].set("MC_ACME_001")
        self.conn.tags[0]["output"] = "machine status"
        out = self.app.screens["output"]
        out.use_commissioning_layout()
        payload, error = out.build_payload()
        self.assertIsNone(error)
        self.assertEqual({k: payload[k] for k in ("deployment_id", "gateway_id", "machine_id")},
                         {"deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001_000001", "machine_id": "MC_ACME_001"})
        self.assertEqual(payload["data"], {"machine status": 1})
        self.assertIn("timestamp", payload)
        shown = json.loads(out.log_detail.get("1.0", "end").split("\n\n(")[0])
        self.assertEqual(shown["machine_id"], "MC_ACME_001")
        # the Live values panel falls back to the same answers when its own boxes are empty
        self.live.render_output()
        self.assertIn('"machine_id": "MC_ACME_001"', self.live.out_text.get("1.0", "end"))
        # without ticks the old behaviour stays: every value, tag names as keys
        del self.conn.tags[0]["output"]
        self.assertEqual(out.build_payload()[0]["data"], {"tag1": 1, "tag2": 7})


if __name__ == "__main__":
    unittest.main()
