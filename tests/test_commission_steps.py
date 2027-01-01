"""The five-step page: PLCs already known are offered on step 2, and step 3 opens even when something is still missing."""
import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import commissioning_screen as cs


class Steps(unittest.TestCase):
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
        self.screen = self.app.screens["commission"]

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def test_a_scanned_plc_fills_step_two(self):
        import find_plc
        scanner = self.app.screens["network"].scanner
        scanner.devices = [{"ip": "10.0.0.20", "suggestions": find_plc.suggest("10.0.0.20", [102])}]
        self.app.show_screen("commission")
        self.screen.go_step(2)
        self.app.update()
        a = self.screen.collect_answers()
        self.assertEqual((a["plc_make"], a["plc_ip"], a["rack"], a["slot"]), ("siemens", "10.0.0.20", "0", "1"))
        self.assertIn("network scan", self.screen.found_box.get())

    def test_connections_are_offered_and_nothing_is_chosen_when_there_are_two(self):
        for name, ip in (("press", "10.0.0.5"), ("oven", "10.0.0.6")):
            self.app.connections[name] = self.pp.Connection(name, "modbus_tcp", {"ip": ip, "port": "502", "unit_id": 3})
        self.app.show_screen("commission")
        self.screen.go_step(2)
        self.assertEqual(len(self.screen.found_box["values"]), 2)
        self.assertEqual(self.screen.collect_answers()["plc_ip"], "")
        self.screen.use_found(1)
        a = self.screen.collect_answers()
        self.assertEqual((a["plc_make"], a["plc_ip"], a["plc_port"], a["unit_id"]), ("modbus", "10.0.0.6", "502", "3"))

    def test_step_three_lists_the_tags_and_says_what_is_missing(self):
        self.app.show_screen("commission")
        self.screen.go_step(3)
        self.app.update()
        self.assertEqual(self.screen.current_step(), 3)
        self.assertTrue(self.screen.hmi_vars)
        self.assertIn("fill in", self.screen.r_info.cget("text"))
        self.assertEqual(str(self.screen.btn_read.cget("state")), "disabled")

    def test_tags_ticked_for_the_output_json_are_already_on_step_three(self):
        tags = [{"name": "holding_10", "register_type": "holding", "address": 10, "data_type": "float32_le", "output": "line speed"},
                {"name": "coil_2", "register_type": "coil", "address": 2, "data_type": "uint16", "output": "running"},
                {"name": "holding_40", "register_type": "holding", "address": 40, "data_type": "int16"}]
        conn = self.app.connections["press"] = self.pp.Connection("press", "modbus_tcp", {"ip": "10.0.0.5", "port": "502", "unit_id": 1})
        conn.tags.extend(tags)
        self.app.show_screen("commission")
        self.screen.go_step(2)                                    # one PLC known: its fields fill in
        self.screen.go_step(3)
        self.app.update()
        self.assertEqual([s["name"] for s in self.screen.signals], ["line_speed", "running"])
        self.assertTrue(self.screen.pick_vars["line_speed"].get().startswith("holding[10]"))
        built = {t["name"]: t for t in self.screen.build_tags()}
        self.assertEqual((built["line_speed"]["datatype"], built["line_speed"]["byte_order"]), ("float32", "CDAB"))
        self.assertEqual(built["running"]["address"], "coil[2]")
        self.assertEqual(built["line_speed"]["confidence"], "unverified")

    def test_proved_tags_reach_the_connection_and_a_backup_says_not_tested(self):
        import tempfile
        conn = self.app.connections["press"] = self.pp.Connection("press", "modbus_tcp", {"ip": "10.0.0.5", "port": "502", "unit_id": 1})
        conn.tags.append({"name": "speed", "register_type": "holding", "address": 10, "data_type": "int16", "output": "speed"})
        self.app.show_screen("commission")
        self.screen.go_step(2)
        self.screen.go_step(3)
        self.screen.go_step(5)
        self.app.update()
        self.assertEqual([t["name"] for t in conn.tags], ["speed"])
        panel = self.screen.deploy
        self.assertFalse(panel.mark_tested())                     # nothing is running
        folder = panel.backup(root=tempfile.mkdtemp())
        with open(os.path.join(folder, "README.txt"), encoding="utf-8") as f:
            self.assertIn("NOT TESTED", f.read())
        self.assertIn('"speed": "speed"', panel.json_text())

    def test_site_visit_takes_the_names_and_permission_from_commission_machine(self):
        self.app.show_screen("commission")
        self.screen.answer_vars["client"].set("site-a")
        self.screen.permission.set(True)
        self.screen._set_permission()
        guided = self.app.screens["guided"]
        self.app.show_screen("guided")
        guided.fill_names()
        self.assertEqual(guided.customer_var.get(), "site-a")
        self.assertEqual(guided.state["steps"]["safety"]["status"], "done")

    def test_step_four_says_how_much_data_and_the_two_tabs_are_gone(self):
        import help_content as hc
        self.screen.tags = [{"name": "Speed"}]
        self.screen.pack_dict = lambda: {"site": {}, "machines": [{"plc": {}, "tags": [{"name": "Speed"}]}]}
        self.screen.send_every.set("10")
        self.assertIn("MB in 30 days", self.screen.data_use_text())
        self.assertIn("nodered", hc.HIDDEN_TABS)
        self.assertIn("output", dict(hc.MENU_GROUPS)["Tools"])


if __name__ == "__main__":
    unittest.main()
