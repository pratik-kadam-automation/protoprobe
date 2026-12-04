"""Inline tag search and value compare (no pop-ups): the address parser, the value matcher and the two screens that use them."""
import gc
import os
import sys
import tkinter
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import protoprobe as pp  # noqa: E402
import s7_address  # noqa: E402
import value_compare  # noqa: E402


class Parser(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(s7_address.parse("I0.1"), ("I", "bit", 1, 0, 1))
        self.assertEqual(s7_address.parse(" %q0.5 "), ("Q", "bit", 1, 0, 5))
        self.assertEqual(s7_address.parse("MW10"), ("M", "word", 1, 10, 0))
        self.assertEqual(s7_address.parse("DB3.DBW60"), ("DB", "word", 3, 60, 0))
        self.assertEqual(s7_address.parse("DW60"), ("DB", "word", 1, 60, 0))
        self.assertEqual(s7_address.parse("DB1.DBX4.2"), ("DB", "bit", 1, 4, 2))

    def test_refusals_say_what_to_type(self):
        for bad in ("D100", "I0", "MW10.1", "DB1.DBX4", "", "X5"):
            with self.assertRaises(ValueError) as cm:
                s7_address.parse(bad)
            self.assertTrue(str(cm.exception))


class Matcher(unittest.TestCase):
    def test_match_and_scale(self):
        self.assertEqual(value_compare.match(42.7, 42.5, 0.5), "matches")
        self.assertIn("/10", value_compare.match(425, 42.5, 0.5))
        self.assertEqual(value_compare.match(900, 42.5, 0.5), "")
        self.assertEqual(value_compare.match(True, 1, 0.5), "")           # a bool is not a number to compare
        self.assertEqual(value_compare.match("abc", 1, 0.5), "")

    def test_tracker_counts_different_values_only(self):
        t = value_compare.Tracker()
        t.check({"a": 10, "b": 10.2}, 10, 0.5)
        r = t.check({"a": 10, "b": 12}, 10, 0.5)                          # same typed number again: no extra credit
        self.assertEqual(r["a"][1], 1)
        r = t.check({"a": 20, "b": 21}, 20, 0.5)
        self.assertEqual(r["a"][1], 2)
        self.assertNotIn("b", r)


class Screens(unittest.TestCase):
    def setUp(self):
        self._root = getattr(tkinter, "_default_root", None)
        self.app = pp.App()
        self.conn = pp.Connection("plc1", "s7comm", {"ip": "10.0.0.5", "rack": 0, "slot": 1})
        self.app.connections["plc1"] = self.conn

    def tearDown(self):
        self.app.destroy()
        tkinter._default_root = self._root
        gc.collect()

    def test_live_values_compare_inline(self):
        self.conn.tags = [{"name": "A", "data_type": "int16", "area": "M", "start_byte": 0}, {"name": "B", "data_type": "int16", "area": "M", "start_byte": 2},
                          {"name": "C", "data_type": "int16", "area": "M", "start_byte": 4}]
        self.conn.latest_values = {"A": 425, "B": 42.4, "C": 7}
        scr = self.app.screens["live_values"]
        scr.refresh()
        scr.cmp_value.set("42.5")
        scr.find_value()
        rows = {i: scr.live_tree.item(i, "values")[6] for i in scr.live_tree.get_children()}
        self.assertIn("matches", rows["plc1::A"])
        self.assertIn("matches", rows["plc1::B"])
        self.assertEqual(rows["plc1::C"], "")
        self.conn.latest_values = {"A": 800, "B": 100.1, "C": 7}
        scr.cmp_value.set("100")
        scr.find_value()
        rows = {i: scr.live_tree.item(i, "values")[6] for i in scr.live_tree.get_children()}
        self.assertIn("seen 2x", rows["plc1::B"])
        self.assertEqual(rows["plc1::A"], "")

    def test_live_values_bad_number_says_so_without_a_crash(self):
        scr = self.app.screens["live_values"]
        scr.cmp_value.set("abc")
        with mock.patch.object(pp.messagebox, "showinfo") as info:
            scr.find_value()
        self.assertTrue(info.called)

    def test_scan_results_add_typed_address(self):
        scr = self.app.screens["scan_results"]
        scr.addr_var.set("DW60")
        with mock.patch.object(pp.messagebox, "showinfo") as info, mock.patch.object(self.app, "restart_poller"):
            name = scr.add_typed_address()
        self.assertEqual(name, "DB1.DBW60")
        self.assertEqual(self.conn.tags[0]["name"], "DB1.DBW60")
        self.assertEqual(self.conn.tags[0]["db_number"], 1)
        with mock.patch.object(pp.messagebox, "showinfo") as info:
            self.assertIsNone(scr.add_typed_address())                    # a second time: already there
        self.assertIn("already", info.call_args[0][1])

    def test_scan_results_typed_address_needs_a_siemens_connection(self):
        self.app.connections.clear()
        self.app.connections["m"] = pp.Connection("m", "modbus_tcp", {"ip": "10.0.0.6", "port": 502})
        scr = self.app.screens["scan_results"]
        scr.addr_var.set("I0.1")
        with mock.patch.object(pp.messagebox, "showinfo") as info:
            self.assertIsNone(scr.add_typed_address())
        self.assertIn("Siemens", info.call_args[0][1])


if __name__ == "__main__":
    unittest.main()
