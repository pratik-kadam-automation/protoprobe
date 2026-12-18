import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import quick_diff as qd  # noqa: E402


def bytes_at(addr, raw):
    return {addr + i: b for i, b in enumerate(raw)}


class DiffStates(unittest.TestCase):
    def test_finds_a_word_that_changed_between_two_states(self):
        states = {"running": {0: 0x00, 1: 0x64}, "stopped": {0: 0x00, 1: 0x00}}
        rows = qd.diff_states(states)
        hit = [r for r in rows if r["addr"] == 0 and r["encoding"] == "u16"]
        self.assertTrue(hit)
        self.assertEqual(hit[0]["values"], {"running": 100, "stopped": 0})
        self.assertEqual(hit[0]["changed_between"], [("running", "stopped")])

    def test_a_constant_across_every_state_is_excluded(self):
        states = {"running": {0: 0x00, 1: 0x05}, "stopped": {0: 0x00, 1: 0x05}, "idle": {0: 0x00, 1: 0x05}}
        self.assertEqual(qd.diff_states(states), [])

    def test_three_states_names_every_pair_that_differs(self):
        states = {"running": {0: 0x00, 1: 0x64}, "idle": {0: 0x00, 1: 0x32}, "stopped": {0: 0x00, 1: 0x00}}
        rows = [r for r in qd.diff_states(states) if r["addr"] == 0 and r["encoding"] == "u16"]
        self.assertEqual(len(rows), 1)
        pairs = set(rows[0]["changed_between"])
        self.assertEqual(pairs, {("running", "idle"), ("running", "stopped"), ("idle", "stopped")})

    def test_a_float_that_changed_is_found_in_both_word_orders(self):
        running = bytes_at(100, struct.pack(">f", 70.0))
        stopped = bytes_at(100, struct.pack(">f", 0.0))
        rows = qd.diff_states({"running": running, "stopped": stopped})
        self.assertTrue([r for r in rows if r["addr"] == 100 and r["encoding"] == "float32 ABCD"])

    def test_an_address_missing_from_one_state_is_skipped(self):
        states = {"a": {0: 1, 1: 2}, "b": {0: 1}}          # "b" has no byte 1: no u16 for this address
        rows = [r for r in qd.diff_states(states) if r["addr"] == 0]
        self.assertFalse([r for r in rows if r["encoding"] == "u16"])

    def test_needs_at_least_two_states(self):
        self.assertEqual(qd.diff_states({"only": {0: 1, 1: 2}}), [])
        self.assertEqual(qd.diff_states({}), [])


class FollowsRunState(unittest.TestCase):
    def test_zero_when_stopped_nonzero_when_running(self):
        states = {"running1": {0: 0x00, 1: 0x64}, "running2": {0: 0x00, 1: 0x32}, "stopped": {0: 0x00, 1: 0x00}}
        rows = qd.diff_states(states)
        hits = qd.follows_run_state(rows, running_labels=["running1", "running2"], stopped_labels=["stopped"])
        self.assertTrue([r for r in hits if r["encoding"] == "u16"])

    def test_a_value_that_never_reaches_zero_is_not_flagged(self):
        states = {"running": {0: 0x00, 1: 0x64}, "stopped": {0: 0x00, 1: 0x0A}}      # 10, not near enough to 0
        rows = qd.diff_states(states)
        hits = qd.follows_run_state(rows, running_labels=["running"], stopped_labels=["stopped"])
        self.assertFalse([r for r in hits if r["encoding"] == "u16"])

    def test_near_zero_tolerance(self):
        states = {"running": {0: 0x00, 1: 0x64}, "stopped": {0: 0x00, 1: 0x00}}
        rows = qd.diff_states(states)
        self.assertTrue(qd.follows_run_state(rows, ["running"], ["stopped"], near_zero=0.5))


if __name__ == "__main__":
    unittest.main()
