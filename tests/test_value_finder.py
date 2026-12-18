import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import value_finder as vf  # noqa: E402


def bytes_at(addr, raw):
    """{addr: b0, addr+1: b1, ...} from a bytes-like object, for building a test snapshot."""
    return {addr + i: b for i, b in enumerate(raw)}


class Encodings(unittest.TestCase):
    def test_single_byte_only(self):
        got = vf.encodings({5: 200}, 5)
        self.assertEqual(got["u8"], 200)
        self.assertEqual(got["s8"], 200 - 256)
        self.assertNotIn("u16", got)

    def test_word_and_scaled(self):
        got = vf.encodings({0: 0x02, 1: 0x9A}, 0)          # 0x029A = 666
        self.assertEqual(got["u16"], 666)
        self.assertEqual(got["u16/10"], 66.6)
        self.assertEqual(got["u16/100"], 6.66)

    def test_signed_word(self):
        got = vf.encodings({0: 0xFF, 1: 0xFF}, 0)           # -1
        self.assertEqual(got["s16"], -1)

    def test_float32_both_word_orders(self):
        raw = struct.pack(">f", 70.5)                       # big-endian float, ABCD order
        snap = bytes_at(10, raw)
        got = vf.encodings(snap, 10)
        self.assertAlmostEqual(got["float32 ABCD"], 70.5, places=3)
        swapped = raw[2:4] + raw[0:2]                        # what CDAB would look like on the wire
        got_swapped = vf.encodings(bytes_at(10, swapped), 10)
        self.assertAlmostEqual(got_swapped["float32 CDAB"], 70.5, places=3)

    def test_missing_bytes_skip_wider_encodings(self):
        got = vf.encodings({0: 1}, 0)
        self.assertIn("u8", got)
        self.assertNotIn("u16", got)
        self.assertNotIn("u32 ABCD", got)


class FindKnownValue(unittest.TestCase):
    def test_finds_a_float_reading_at_the_right_address(self):
        snap = bytes_at(100, struct.pack(">f", 7.0))
        snap.update(bytes_at(0, struct.pack(">f", 999.0)))  # a decoy elsewhere
        matches = vf.find_known_value(snap, 7.0, tolerance=0.02)
        self.assertTrue(matches)
        self.assertEqual(matches[0]["addr"], 100)
        self.assertEqual(matches[0]["encoding"], "float32 ABCD")

    def test_respects_tolerance(self):
        snap = {0: 0x00, 1: 0x46}                            # u16 = 70
        self.assertTrue(vf.find_known_value(snap, 70.0, tolerance=0.02))
        self.assertFalse(vf.find_known_value(snap, 71.5, tolerance=0.001))

    def test_scaled_word_matches_a_one_decimal_hmi_reading(self):
        snap = {0: 0x02, 1: 0xBC}                            # u16 = 700 -> /10 = 70.0
        matches = vf.find_known_value(snap, 70.0, tolerance=0.01)
        self.assertIn("u16/10", [m["encoding"] for m in matches])


class FindKnownPair(unittest.TestCase):
    def test_pairs_two_known_values_within_radius(self):
        snap = {}
        snap.update(bytes_at(264, struct.pack(">f", 70.0)))   # setpoint
        snap.update(bytes_at(276, struct.pack(">f", 0.1)))    # a nearby companion constant
        got = vf.find_known_pair(snap, 70.0, 0.1, tolerance=0.02, radius=12)
        self.assertTrue(got)
        self.assertEqual(got[0]["addr1"], 264)
        self.assertEqual(got[0]["addr2"], 276)
        self.assertEqual(got[0]["distance"], 12)

    def test_too_far_apart_is_not_paired(self):
        snap = {}
        snap.update(bytes_at(0, struct.pack(">f", 70.0)))
        snap.update(bytes_at(100, struct.pack(">f", 0.1)))
        self.assertEqual(vf.find_known_pair(snap, 70.0, 0.1, radius=12), [])


class ScanVarying(unittest.TestCase):
    def test_finds_a_changing_word_within_range(self):
        samples = [{0: 0x00, 1: v} for v in (10, 20, 15)]
        got = vf.scan_varying(samples, plausible_range=(0, 100))
        hit = [r for r in got if r["addr"] == 0 and r["encoding"] == "u16"]
        self.assertTrue(hit)
        self.assertEqual(hit[0]["values"], [10, 20, 15])

    def test_out_of_range_is_excluded(self):
        samples = [{0: 0xFF, 1: v} for v in (10, 20, 15)]      # u16 >> 100 because of the high byte
        got = vf.scan_varying(samples, plausible_range=(0, 100))
        self.assertFalse([r for r in got if r["addr"] == 0 and r["encoding"] == "u16"])

    def test_constant_is_excluded(self):
        samples = [{0: 0x00, 1: 5} for _ in range(3)]
        self.assertEqual(vf.scan_varying(samples), [])

    def test_no_samples(self):
        self.assertEqual(vf.scan_varying([]), [])


if __name__ == "__main__":
    unittest.main()
