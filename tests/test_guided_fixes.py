"""v0.5.3: a connection is picked for you, Scan results keep your selection, the importer says what it found and uses the connection to read
an address like M10. All data is synthetic."""
import gc
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import tag_import as ti  # noqa: E402


class Hint(unittest.TestCase):
    def test_a_bare_m_address_follows_the_connection(self):
        self.assertEqual(ti.parse_address("M10", "n")[0], "s7comm")
        self.assertIsNone(ti.parse_address("M10", "n")[1])                      # no connection known: cannot say how wide
        proto, tag, why = ti.parse_address("M10", "n", "", hint="mc_protocol_3e")
        self.assertEqual((proto, tag["device_code"], tag["device_number"], why), ("mc_protocol_3e", "M", 10, None))
        self.assertEqual(ti.parse_address("M10", "n", "", hint="s7comm")[0], "s7comm")
        self.assertIsNone(ti.parse_address("M10", "n", "", hint="s7comm")[1])   # still ambiguous for Siemens: needs MB / MW / a bit

    def test_siemens_addresses_are_unchanged_by_a_mitsubishi_hint(self):
        self.assertEqual(ti.parse_address("%MW10", "n", "", hint="mc_protocol_3e")[0], "s7comm")
        self.assertEqual(ti.parse_address("%M10.0", "n", "", hint="mc_protocol_3e")[0], "s7comm")

    def test_the_hint_reaches_a_table_and_a_program_listing(self):
        rows = [["Name", "Address", "Comment"], ["Cycle flag", "M10", "x"], ["Count", "D100", "y"]]
        got = {c["address"]: c for c in ti.from_table(rows, hint="mc_protocol_3e")}
        self.assertIsNotNone(got["M10"]["tag"])
        prog = [["Step No.", "Line Statement", "Instruction", "I/O (Device)"], ["0", "RUN", "LD", "M10"], ["2", "", "OUT", "M11"]]
        self.assertTrue(all(c["tag"] for c in ti.from_program_listing(prog, hint="mc_protocol_3e")))
        self.assertFalse(any(c["tag"] for c in ti.from_program_listing(prog)))


class Explain(unittest.TestCase):
    MITSU = [ti._candidate("a", "X0", "BOOL", "", "t"), ti._candidate("b", "Y10", "BOOL", "", "t"), ti._candidate("c", "D100", "Int", "", "t")]
    SIEMENS = [ti._candidate("a", "%I0.0", "Bool", "", "t"), ti._candidate("b", "%MW10", "Int", "", "t")]

    class C:
        def __init__(self, protocol):
            self.protocol = protocol

    def test_wrong_family_says_what_was_detected_and_what_to_do(self):
        text = ti.explain("s7comm", self.MITSU)
        self.assertIn("Detected", text)
        self.assertIn("X, Y and D", text)
        self.assertIn("Mitsubishi", text)
        self.assertIn("Siemens S7", text)
        self.assertIn("wrong PLC type", text)
        self.assertIn("Add a Mitsubishi connection", text)

    def test_it_names_an_existing_connection_of_the_right_family(self):
        text = ti.explain("s7comm", self.MITSU, {"press": self.C("mc_protocol_3e"), "s7": self.C("s7comm")})
        self.assertIn('"press"', text)
        self.assertNotIn("Add a Mitsubishi connection", text)

    def test_a_match_says_how_many_can_be_added(self):
        text = ti.explain("mc_protocol_3e", self.MITSU)
        self.assertNotIn("wrong PLC type", text)
        self.assertIn("3 of 3 rows can be added", text)
        text = ti.explain("mc_protocol_3e", self.MITSU + [ti._candidate("t", "T5", "", "", "t")])
        self.assertIn("3 of 4 rows can be added", text)       # T5 alone does not say value or contact
        self.assertIn("TN5 or TS5", text)
        self.assertIn("2 of 2 rows can be added", ti.explain("s7comm", self.SIEMENS))

    def test_nothing_found_says_what_it_looks_for(self):
        self.assertIn("No address found", ti.explain("s7comm", []))
        self.assertIn("%MW10", ti.explain("s7comm", []))

    def test_modbus_rtu_counts_as_modbus(self):
        cands = [ti._candidate("a", "40005", "", "", "t")]
        self.assertIn("1 of 1 rows can be added", ti.explain("modbus_rtu", cands))


class Screens(unittest.TestCase):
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
        from tkinter import messagebox
        self.mb, self._orig = messagebox, (messagebox.showinfo, messagebox.askyesno)
        self.shown = []
        messagebox.showinfo = lambda *a, **k: self.shown.append(a)
        messagebox.askyesno = lambda *a, **k: self.answer
        self.answer = True

    def tearDown(self):
        self.mb.showinfo, self.mb.askyesno = self._orig
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def _conns(self):
        for n in ("first", "second"):
            self.app.connections[n] = self.pp.Connection(n, "s7comm", {"ip": "192.0.2.1", "rack": 0, "slot": 1})
        screen = self.app.screens["connections"]
        screen.refresh()
        return screen

    def test_the_first_connection_is_picked_and_a_choice_is_kept(self):
        screen = self._conns()
        self.assertEqual(screen.conn_tree.selection(), ())
        self.assertEqual(screen._conn_selection(), ("first",))
        self.assertEqual(screen.conn_tree.selection(), ("first",))      # shown selected
        screen.conn_tree.selection_set("second")
        screen.refresh()
        self.assertEqual(screen._conn_selection(), ("second",))

    def test_no_connection_at_all_says_to_add_one(self):
        screen = self.app.screens["connections"]
        self.assertEqual(screen._conn_selection(), ())
        win = screen.open_import_dialog("nofile.csv")
        self.assertIsNone(win)
        self.assertIn("Add a connection first", self.shown[-1][1])

    def test_import_needs_no_click_when_a_connection_exists(self):
        import tempfile
        screen = self._conns()
        path = os.path.join(tempfile.mkdtemp(), "t.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("Name;Address;Comment\nMachine_Running;%Q0.5;running\n")
        win = screen.open_import_dialog(path)
        self.assertIsNotNone(win)
        self.assertIn("first", win.title())
        win.destroy()

    def test_remove_asks_first_and_never_picks_for_you(self):
        screen = self._conns()
        screen.remove_connection()                                   # nothing clicked: nothing removed
        self.assertEqual(set(self.app.connections), {"first", "second"})
        screen.conn_tree.selection_set("second")
        self.answer = False
        screen.remove_connection()                                   # "No": kept
        self.assertIn("second", self.app.connections)
        self.answer = True
        screen.remove_connection()
        self.assertEqual(set(self.app.connections), {"first"})

    def _row(self, name, changed=False):
        return {"conn_name": "first", "job_label": "D 0-9", "name": name, "tag": {"name": name, "device_code": "D", "device_number": 0,
                "data_type": "int16", "multiplier": 1.0, "offset": 0.0, "mqtt_key": name}, "changed": changed, "latest": 1,
                "float32_guess": None, "float32_pair_with": None, "raw_value": 1, "type_label": "D", "candidates_32bit": {},
                "bit_area": False, "values": [1, 1, 1], "bits_series": {}, "bits_on": [], "bits_changed": []}

    def test_scan_results_keep_the_selection_when_new_rows_arrive(self):
        self._conns()
        screen = self.app.screens["scan_results"]
        self.app.scan_results[:] = [self._row("D1"), self._row("D2"), self._row("D3")]
        screen.refresh()
        ids = screen.tree.get_children()
        pick = [i for i in ids if "::D2::" in i][0]
        screen.tree.selection_set(pick)
        # a changed row arrives: it sorts to the top, so every row moves, as happens while a scan runs
        self.app.scan_results.append(self._row("D9", changed=True))
        screen.refresh()
        sel = screen.tree.selection()
        self.assertEqual(len(sel), 1)
        self.assertIn("::D2::", sel[0])
        screen.add_selected()
        self.assertEqual([t["name"] for t in self.app.connections["first"].tags], ["D2"])
        self.assertFalse(any(m[0] == "Select rows" for m in self.shown))   # the old bug: "Select one or more results first"


if __name__ == "__main__":
    unittest.main()
