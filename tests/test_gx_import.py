"""GX Works3 exports in tag_import.py: UTF-16 CSV files, the global label list, the program listing, X / Y devices. All data is synthetic."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import tag_import as ti  # noqa: E402


def q(cells):
    return "\t".join('"%s"' % c for c in cells)


HEAD = ["Class", "Label Name", "Data Type", "Constant", "Initial Value", "Assign (Device/Label)", "Address", "Comment", "Comment 2",
        "Japanese", "English"]


def label_row(name, device, english):
    return q(["VAR_GLOBAL", name, "BOOL", "", "", device, "", "", "", "", english])


def write16(text, name="x.csv"):
    path = os.path.join(tempfile.mkdtemp(), name)
    with open(path, "wb") as fh:
        fh.write(b"\xff\xfe" + text.replace("\n", "\r\n").encode("utf-16-le"))
    return path


LABELS = "\n".join(["\"Demo machine, v1\"", q(HEAD),
                    label_row("PumpAReady", "X0", "X0=Pump_A_Ready"),
                    label_row("PumpAAlarm", "X1", "X1=Pump_A_Alarm"),
                    label_row("LampGreen", "Y10", "Y10=Run_Lamp_Green"),
                    label_row("BadInput", "X8", "X8=not_octal"),
                    label_row("CycleCount", "D100", "D100=Cycle_Count")]) + "\n"

PROGRAM = "\n".join([q(["Demo machine"]), q(["Module Type Information:", "FX5CPU FX5U"]),
                     q(["Step No.", "Line Statement", "Instruction", "I/O (Device)", "Blank", "P/I Statement", "Note"]),
                     q(["0", "AUTO CYCLE TIME", "LD", "X1", "", "", ""]),
                     q(["2", "", "MOV", "K14", "", "", ""]),
                     q(["", "", "", "D550", "", "", ""]),
                     q(["5", "", "OUT", "M10", "", "", ""]),
                     q(["7", "", "LD", "SM400", "", "", ""]),
                     q(["9", "PRODUCTION COMPLETE ALARM", "OUT", "C0", "", "", ""]),
                     q(["12", "", "MOV", "D550", "", "", ""]),
                     q(["14", "", "LD", "EM_Stop", "", "", ""]),
                     q(["16", "", "END", "", "", "", ""])]) + "\n"


class Decode(unittest.TestCase):
    def test_utf16_with_and_without_a_mark(self):
        self.assertEqual(ti.decode_text("﻿ab c".encode("utf-16-le")[0:0] + b"\xff\xfe" + "ab c".encode("utf-16-le")), "ab c")
        self.assertEqual(ti.decode_text("ab\tc\r\nd".encode("utf-16-le")), "ab\tc\r\nd")
        self.assertEqual(ti.decode_text(b"\xef\xbb\xbfName;Address"), "Name;Address")
        self.assertEqual(ti.decode_text("café".encode("utf-8")), "café")

    def test_a_title_with_a_comma_does_not_change_the_separator(self):
        rows = ti.text_rows(LABELS)
        self.assertEqual(len(rows[1]), len(HEAD))


class Labels(unittest.TestCase):
    def setUp(self):
        res = ti.load(write16(LABELS))
        self.assertIsNone(res["error"])
        self.by = {(c["address"] or c["name"]): c for c in res["candidates"]}

    def test_every_row_with_an_assigned_device_is_found(self):
        self.assertEqual(sorted(self.by), ["D100", "X0", "X1", "X8", "Y10"])

    def test_name_and_comment_come_from_the_label_and_english_columns(self):
        c = self.by["X0"]
        self.assertEqual(c["name"], "PumpAReady")
        self.assertEqual(c["comment"], "Pump_A_Ready")  # the "X0=" prefix is dropped
        self.assertEqual(c["type"], "BOOL")

    def test_x_and_y_are_added_as_bits_with_the_number_as_written(self):
        for a in ("X0", "X1", "Y10", "X8"):                       # X8 exists on a Q series; an octal connection refuses it when it reads
            tag = self.by[a]["tag"]
            self.assertEqual((tag["device_code"], tag["device_number"], tag["data_type"]), (a[0], a[1:], "bit"))
            self.assertTrue(ti.fits("mc_protocol_3e", self.by[a]))

    def test_timers_and_counters_need_value_or_contact(self):
        kind = lambda address, text="": (ti.parse_address(address, "n", text, hint="mc_protocol_3e")[1] or {}).get("device_code")
        self.assertEqual([kind("T5", "Bool"), kind("C5", "Int"), kind("TN5"), kind("CS5"), kind("T5")], ["TS", "CN", "TN", "CS", None])

    def test_a_data_register_is_added_as_a_tag(self):
        c = self.by["D100"]
        self.assertTrue(ti.fits("mc_protocol_3e", c))
        self.assertEqual((c["tag"]["device_code"], c["tag"]["device_number"]), ("D", 100))

    def test_alarm_words_are_ranked(self):
        self.assertEqual(self.by["X1"]["role"], "state")


class Program(unittest.TestCase):
    def setUp(self):
        res = ti.load(write16(PROGRAM, "prog.csv"))
        self.assertIsNone(res["error"])
        self.by = {(c["address"] or c["name"]): c for c in res["candidates"]}

    def test_devices_are_listed_once_and_constants_are_skipped(self):
        self.assertEqual(sorted(a for a in self.by if a[0] in "XYMDCT"), ["C0", "D550", "M10", "X1"])
        self.assertNotIn("K14", self.by)
        self.assertNotIn("SM400", self.by)

    def test_the_rung_title_and_the_use_are_in_the_comment(self):
        c = self.by["D550"]
        self.assertIn("used 2 time(s)", c["comment"])
        self.assertIn("AUTO CYCLE TIME", c["comment"])
        self.assertIn("written", c["comment"])
        self.assertIn("only read", self.by["X1"]["comment"])
        self.assertIn("PRODUCTION COMPLETE ALARM", self.by["C0"]["comment"])

    def test_a_data_register_fits_and_a_counter_does_not(self):
        self.assertTrue(ti.fits("mc_protocol_3e", self.by["D550"]))
        self.assertFalse(ti.fits("mc_protocol_3e", self.by["C0"]))
        self.assertIn("CN0", self.by["C0"]["why_not"])

    def test_a_label_name_is_listed_with_the_reason(self):
        c = self.by["EM_Stop"]
        self.assertIsNone(c["tag"])
        self.assertIn("label list", c["why_not"])
        self.assertEqual(c["address"], "")  # a label has no device address: do not show its name in the Address column

    def test_labels_only_file_says_there_is_no_address(self):
        text = ti.explain("mc_protocol_3e", [self.by["EM_Stop"]])
        self.assertIn("no device address", text)


if __name__ == "__main__":
    unittest.main()
