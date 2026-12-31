"""Live values and Scan results: columns and buttons fit, one search box, Siemens parts only for Siemens, buttons grey when they cannot work."""
import gc
import os
import sys
import tkinter as tk
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import protoprobe as pp  # noqa: E402


def row(name, latest, changed):
    return {"conn_name": "c", "job_label": "job", "type_label": "D", "name": name, "changed": changed, "raw_value": latest, "latest": latest,
            "tag": {"name": name, "device_code": "D", "device_number": 1, "data_type": "int16"}}


class Layout(unittest.TestCase):
    def setUp(self):
        self._saved_root, tk._default_root = tk._default_root, None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.geometry("1100x700")
        self.conn = self.app.connections["c"] = pp.Connection("c", "mc_protocol_3e", {"ip": "192.168.1.50", "port": 5010, "transport": "tcp"})
        self.conn.tags = [{"name": "speed", "device_code": "D", "device_number": 1, "data_type": "int16"}]

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        tk._default_root = self._saved_root

    def show(self, key):
        self.app.show_screen(key)
        self.app.screens[key].refresh()
        self.app.update()
        return self.app.screens[key]

    def fits(self, tree, *widgets):
        self.assertLessEqual(sum(tree.column(c, "width") for c in tree["displaycolumns"]), tree.winfo_width())
        for w in widgets:
            self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), self.app.winfo_rootx() + 1100, w)
            self.assertLessEqual(w.winfo_rooty() + w.winfo_height(), self.app.winfo_rooty() + 700, w)

    def test_live_values(self):
        s = self.show("live_values")
        self.fits(s.live_tree, s.btn_start, s.btn_stop, s.btn_json, s.btn_include, s.cmp_note)
        self.assertEqual((str(s.btn_start["state"]), str(s.btn_stop["state"]), str(s.btn_include["state"])), ("normal", "disabled", "disabled"))
        self.assertFalse(s.json_box.winfo_manager())
        self.conn.health = {"polls": 1, "errors": 1, "bad": {"speed": "the PLC refused it " * 8}}
        s.live_tree.selection_set("c::speed")
        self.app.update()
        self.assertIn("refused", s.detail.cget("text"))
        s.include_selected("line speed")
        self.app.update()
        self.assertTrue(s.json_box.winfo_ismapped())
        self.assertIn("output", s.live_tree["displaycolumns"])
        self.fits(s.live_tree, s.btn_json, s.out_warn)
        self.assertGreater(s.live_tree.winfo_height(), 60, "the table is still there with the JSON open")

    def test_scan_results(self):
        s = self.show("scan_results")
        self.assertFalse(s.btn_add_address.winfo_manager(), "no Siemens connection")
        self.assertEqual({str(b["state"]) for b in s.add_buttons + [s.btn_export, s.btn_clear, s.btn_stop]}, {"disabled"})
        self.assertEqual(str(s.btn_start["state"]), "normal")
        self.app.scan_results.extend([row("D1", 425, True), row("D2", 7, False)])
        s.refresh()
        s.tree.selection_set(s.tree.get_children()[0])
        self.app.update()
        self.assertEqual({str(b["state"]) for b in s.add_buttons + [s.btn_clear]}, {"normal"})
        self.fits(s.tree, s.btn_start, s.btn_stop, s.btn_clear, s.count_label)

        def found(text):
            s.addr_var.set(text)
            return [s.tree.set(i, "address") for i in s.tree.get_children()]
        self.assertEqual(found("d2"), ["D2"])
        self.assertEqual(found("yes"), ["D1"])
        s.find_as.current(1)
        self.assertEqual(found("425,2"), ["D1"])
        self.assertIn("match", s.tree["displaycolumns"])
        self.assertEqual(len(found("4x")), 2, "not a number yet: nothing is hidden")
        self.assertIn("Type a number", s.find_note.cget("text"))

    def test_siemens_can_add_a_typed_address(self):
        self.app.connections["s7"] = pp.Connection("s7", "s7comm", {"ip": "192.168.1.50", "rack": 0, "slot": 1})
        s = self.show("scan_results")
        self.assertTrue(s.btn_add_address.winfo_manager())
        self.assertEqual(str(s.btn_add_address["state"]), "disabled")
        s.addr_var.set("MW10")
        self.assertEqual(str(s.btn_add_address["state"]), "normal")
        self.fits(s.tree, s.btn_add_address)

    def test_start_scan_uses_the_chosen_connection(self):
        self.app.connections["d"] = pp.Connection("d", "modbus_tcp", {"ip": "192.168.1.70", "port": 502, "unit_id": 1})
        s = self.show("scan_results")
        opened = []
        connections = self.app.screens["connections"]
        connections.open_scan_dialog = lambda: opened.append(connections.conn_tree.selection())
        s.scan_conn.set("d")
        s.start_scan()
        self.assertEqual(opened, [("d",)])


if __name__ == "__main__":
    unittest.main()
