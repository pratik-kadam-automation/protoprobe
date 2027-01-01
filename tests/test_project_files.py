"""Project files: logic from a program listing, names, STEP 7 symbols, roles. Made-up files only."""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import gx_logic  # noqa: E402
import project_files as pf  # noqa: E402
import win_ocr  # noqa: E402


def program(*steps):
    rows = [["Step No.", "Line Statement", "Instruction", "I/O (Device)"]]
    for i, s in enumerate(steps):
        name, *args = s.split()
        rows.append([str(i), "", name, args[0] if args else ""])
        rows += [["", "", "", a] for a in args[1:]]
    return rows


def when(device, *steps):
    return [w["when"] for w in gx_logic.analyse(program(*steps))["writes"][device]]


class Logic(unittest.TestCase):
    def test_series_parallel_and_blocks(self):
        self.assertEqual(when("Y0", "LD X0", "OR M1", "ANI X1", "OUT Y0"), ["(X0 OR M1) AND NOT X1"])
        self.assertEqual(when("Y0", "LD X0", "LD X1", "OR X2", "ANB", "OUT Y0"), ["X0 AND (X1 OR X2)"])
        self.assertEqual(when("Y0", "LD X0", "AND X1", "LD X2", "AND X3", "ORB", "OUT Y0"), ["(X0 AND X1) OR (X2 AND X3)"])

    def test_branches_keep_their_own_condition(self):
        steps = ("LD X0", "MPS", "AND X1", "OUT Y1", "MRD", "AND X2", "OUT Y2", "MPP", "OUT Y3")
        self.assertEqual([when(y, *steps)[0] for y in ("Y1", "Y2", "Y3")], ["X0 AND X1", "X0 AND X2", "X0"])

    def test_compare_invert_and_master_control(self):
        self.assertEqual(when("M5", "LD= D0 K3", "OUT M5"), ["D0 = K3"])
        self.assertEqual(when("M5", "LD X0", "OR X1", "INV", "OUT M5"), ["NOT (X0 OR X1)"])
        self.assertEqual(when("Y0", "LD X9", "MC N0 M50", "LD X0", "OUT Y0", "MCR N0", "LD X1", "OUT Y0"), ["X9 AND X0", "X1"])

    def test_an_unknown_instruction_is_counted_not_guessed(self):
        got = gx_logic.analyse(program("LD X0", "ZZTOP D1 D2"))
        self.assertEqual((got["unknown"], got["writes"]), ({"ZZTOP": 1}, {}))


def dbf(rows):
    fields = (("_SKZ", 24), ("_OPIEC", 12), ("_DATATYP", 10), ("_COMMENT", 30))
    head = 32 + 32 * len(fields) + 1
    size = 1 + sum(w for _n, w in fields)
    out = struct.pack("<4sIHH", b"\x03\0\0\0", len(rows), head, size) + b"\0" * 20
    for name, width in fields:
        out += name.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([width]) + b"\0" * 15
    out += b"\r"
    for r in rows:
        out += b" " + b"".join(v.encode("cp1252").ljust(w) for v, (_n, w) in zip(r, fields))
    return out


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def put(self, name, data):
        path = os.path.join(self.dir.name, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def read_all(self):
        files, _cut = pf.find(self.dir.name)
        r = pf.Reader()
        for f in files:
            r.read(f)
        return files, r, r.finish()

    def test_program_and_names_come_together(self):
        self.put("IO.csv", "Address,PLC device comment\nY1,TowerLampGreen\nX1,StartPB\nD10,Part count\n")
        self.put("main.csv", "\n".join(",".join(f'"{c}"' for c in r) for r in program("LD X1", "OUT Y1", "LDP X2", "INC D10")))
        files, r, _s = self.read_all()
        self.assertEqual({f["kind"] for f in files}, {"names", "program"})
        lamp, count = r.signals["Y1"], r.signals["D10"]
        self.assertEqual((lamp["name"], lamp["role"], pf.when_text(lamp)), ("TowerLampGreen", "state", "X1"))
        self.assertEqual(count["role"], "production")
        self.assertIn("X1 (StartPB)", pf.detail(lamp, r.signals))
        self.assertIn("TowerLampGreen", pf.to_csv(r.sorted()))

    def test_step7_symbols_keep_signals_and_skip_blocks(self):
        self.put("P/YDBs/1/SYMLIST.DBF", dbf([("Mill run", "I      1.0", "BOOL", "contactor"), ("Calc", "FC    12", "FC", ""), ("Speed", "MD   20", "REAL", "")]))
        files, r, _s = self.read_all()
        self.assertEqual(files[0]["kind"], "symbols")
        self.assertEqual(set(r.signals), {"I1.0", "MD20"})
        self.assertEqual(r.signals["I1.0"]["name"], "Mill run")

    def test_keys_are_never_listed_and_damage_does_not_stop_the_rest(self):
        self.put("client.pem", "x")
        self.put("vpn.ovpn", "x")
        self.put("a.pdf", b"not a pdf")
        self.put("SYMLIST.DBF", b"\x03")
        files, r, _s = self.read_all()
        self.assertEqual({f["rel"] for f in files}, {"a.pdf", "SYMLIST.DBF"})
        self.assertTrue(all("could not be read" in n for n in r.notes.values()), r.notes)

    def test_a_drawing_page_is_tied_to_its_device(self):
        r = pf.Reader()
        r._name("I1.0", "Mill run", "", "", "sym")
        r.pages = [("d.pdf", 7, "E 1.0 contactor K12"), ("d.pdf", 8, "nothing here")]
        r.finish()
        self.assertEqual([p[:2] for p in r.signals["I1.0"]["pages"]], [("d.pdf", 7)])


class Ocr(unittest.TestCase):
    def test_only_text_lines_are_taken(self):
        self.assertEqual(win_ocr.parse(["PAGES 2", "1\t10\t20\tX1 Start", "2\t1\t2\t   ", "noise"]), [(1, "X1 Start")])


if __name__ == "__main__":
    unittest.main()
