"""Mitsubishi X, Y, M, timers and counters in the commissioning pack: ticked on a connection, read on step 3, written as the on-prem agent reads them."""
import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import commissioning as cm
import jobs
import lab_sims
from plc_reader import DriverReader

TICKED = [{"device_code": "X", "device_number": "20", "data_type": "bit", "output": "sensor"},
          {"device_code": "X", "device_number": "21", "data_type": "bit", "output": "door"},
          {"device_code": "M", "device_number": 0, "data_type": "bit", "output": "running"},
          {"device_code": "TS", "device_number": 0, "data_type": "bit", "output": "timer_done"},
          {"device_code": "CN", "device_number": 0, "data_type": "uint16", "output": "part_count"},
          {"device_code": "D", "device_number": 4, "data_type": "float32_le", "output": "flow"}]
ADDRESSES = {"sensor": "X20", "door": "X21", "running": "M0", "timer_done": "TS0", "part_count": "CN0", "flow": "D4"}


class Pack(unittest.TestCase):
    def test_ticked_tags(self):
        tags, skipped = cm.ticked_tags("mc", TICKED, "octal")
        self.assertEqual(skipped, [])
        by = {t["name"]: t for t in tags}
        self.assertEqual([(by[n]["area"], by[n]["number"], by[n]["datatype"]) for n in ("sensor", "door", "running", "part_count")],
                         [("X", 16, "bool"), ("X", 17, "bool"), ("M", 0, "bool"), ("CN", 0, "uint16")])
        self.assertEqual(cm.ticked_tags("mc", TICKED, "hex")[0][0]["number"], 32)

    def test_not_guessed(self):
        tags, skipped = cm.ticked_tags("mc", TICKED)
        self.assertEqual([n for n, _w in skipped], ["sensor", "door"])
        self.assertIn("octal or hex", skipped[0][1])
        self.assertEqual(len(tags), 4)
        bad = [{"device_code": "X", "device_number": "8", "data_type": "bit", "output": "a"}, {"device_code": "M", "device_number": 1, "data_type": "int16", "output": "b"},
               {"device_code": "TS", "device_number": 1, "data_type": "int16", "output": "c"}, {"device_code": "D", "device_number": 1, "data_type": "bit", "output": "d"}]
        self.assertEqual(cm.ticked_tags("mc", bad, "octal")[0], [])

    def test_only_the_points_asked_for_are_read(self):
        far = [{"device_code": "X", "device_number": n, "data_type": "bit", "output": "x" + n} for n in ("0", "1", "100")]
        regions = cm.import_regions(cm.ticked_tags("mc", far, "hex")[0])
        self.assertEqual([(r.start, r.end, r.bit_area, r.xy) for r in regions], [(0, 1, True, "hex"), (256, 256, True, "hex")])
        siemens = cm.import_regions([{"area": "M", "number": 10, "words": 1, "step": 2, "datatype": "int16"}, {"area": "M", "number": 40, "words": 1, "step": 2, "datatype": "int16"}])
        self.assertEqual([(r.start, r.end, r.bit_area) for r in siemens], [(10, 40, False)])

    def test_the_way_back_to_a_connection(self):
        pack_tags = [{"name": n, "address": a, "datatype": {"part_count": "uint16", "flow": "float32"}.get(n, "bool"),
                      "byte_order": "CDAB" if n == "flow" else ""} for n, a in ADDRESSES.items()]
        out, left = cm.connection_tags("mc", pack_tags)
        self.assertEqual(left, [])
        self.assertEqual([(t["device_code"], t["device_number"], t["data_type"]) for t in out],
                         [(t["device_code"], t["device_number"], t["data_type"]) for t in TICKED])

    def test_bits_of_a_siemens_word(self):
        db, flags = cm.Region("DB1", "DB", 0, 98, step=2, db=1), cm.Region("M", "M", 0, 98, step=2)
        self.assertEqual([cm.format_address("s7", db, 10, "bool", b) for b in (0, 7, 8, 12, 15)],
                         ["DB1.DBX11.0", "DB1.DBX11.7", "DB1.DBX10.0", "DB1.DBX10.4", "DB1.DBX10.7"])
        self.assertEqual(cm.format_address("s7", flags, 10, "bool", 3), "M11.3")

    def test_swapped_bytes_are_said_in_the_pack(self):
        signal = {"name": "a", "label": "a", "role": "measurement", "type": "instantaneous", "unit": "", "min": 0, "max": 1}
        self.assertEqual(cm.make_tag(signal, "D1", "int16", "BA", 1, [])["byte_order"], "BA")
        self.assertNotIn("byte_order", cm.make_tag(signal, "D1", "int16", "AB", 1, []))


class Screen(unittest.TestCase):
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
        self.addCleanup(self.close)
        self.screen = self.app.screens["commission"]
        self.sim = lab_sims.McStandIn(port=0)
        self.sim.start()
        self.addCleanup(self.sim.stop)

    def close(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def test_from_the_connection_to_the_pack(self):
        conn = self.app.connections["press"] = self.pp.Connection("press", "mc_protocol_3e", {"ip": "127.0.0.1", "port": self.sim.port, "transport": "tcp", "xy_numbers": "octal"})
        conn.tags.extend({"name": t["output"], **t} for t in TICKED)
        self.app.show_screen("commission")
        self.screen.go_step(2)
        self.assertEqual(self.screen.collect_answers()["xy_numbers"], "octal")
        self.screen.go_step(3)
        self.app.update()
        self.assertEqual([s["name"] for s in self.screen.signals], list(ADDRESSES))
        self.assertTrue(self.screen.pick_vars["sensor"].get().startswith("X20 "))
        self.assertEqual({t["name"]: t["address"] for t in self.screen.build_tags()}, ADDRESSES)
        self.screen.answer_vars["xy_numbers"].set("")                                     # changed after the tags were taken: the pack still fits its addresses
        self.screen.answers = self.screen.collect_answers()
        pack = self.screen.pack_dict()
        self.assertEqual(pack["machines"][0]["plc"]["xy_numbers"], "octal")
        self.assertNotIn("xy_numbers", pack["questionnaire"])
        reader = self.screen._make_reader()
        running = self.sim.current()[4]
        memory = {r.name: reader.read_region(r) for r in self.screen.regions}
        self.assertEqual((memory["X"], memory["M"], memory["TS"]), ({16: int(running), 17: 0}, {0: int(running)}, {0: int(running)}))
        self.assertEqual(set(memory["CN"]), {0})
        regions, _m, chosen = jobs.unpack_readings(jobs.pack_readings(self.screen.regions, [], self.screen.chosen))      # a saved job
        self.assertEqual(cm.format_address("mc", chosen["sensor"][0], 16, "bool"), "X20")

    def test_another_plc_does_not_keep_the_numbering(self):
        for name, ip, xy in (("a", "10.0.0.5", "octal"), ("b", "10.0.0.6", "not set")):
            self.app.connections[name] = self.pp.Connection(name, "mc_protocol_3e", {"ip": ip, "port": 5006, "transport": "tcp", "xy_numbers": xy})
        self.app.show_screen("commission")
        self.screen.go_step(2)
        self.screen.use_found(0)
        self.assertEqual(self.screen.collect_answers()["xy_numbers"], "octal")
        self.screen.use_found(1)
        self.assertEqual(self.screen.collect_answers()["xy_numbers"], "")


if __name__ == "__main__":
    unittest.main()
