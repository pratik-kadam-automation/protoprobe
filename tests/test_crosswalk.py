import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import crosswalk  # noqa: E402


SAMPLE_GRAPH = {
    "generator": "pid-to-kg", "generated_at": "2026-12-23T00:00:00Z",
    "plant": {"id": "acme", "name": "acme"},
    "nodes": [
        {"id": "FIT-0502", "type": "Instrument", "label": "FIT-0502", "tag": "FIT-0502",
         "attributes": {"loop_key": "F-502", "location": "plc"}},
        {"id": "PT-0100", "type": "Instrument", "label": "PT-0100", "tag": "PT-0100",
         "attributes": {"loop_key": "P-100", "location": "dcs"}},
        {"id": "P05.V3", "type": "Component", "label": "V3"},                   # not an Instrument: skipped
        {"id": "XI-0001", "type": "Instrument", "label": "local"},              # no tag: skipped
    ],
    "edges": [],
}


class LoadPidInstruments(unittest.TestCase):
    def test_only_tagged_instruments_come_through(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(SAMPLE_GRAPH, f)
            path = f.name
        try:
            got = crosswalk.load_pid_instruments(path)
        finally:
            os.unlink(path)
        self.assertEqual([i["pid_tag"] for i in got], ["FIT-0502", "PT-0100"])
        self.assertEqual(got[0]["loop_key"], "F-502")
        self.assertEqual(got[0]["location"], "plc")


class NewCrosswalk(unittest.TestCase):
    def test_rows_start_unresolved(self):
        rows = crosswalk.new_crosswalk([{"pid_tag": "FIT-0502", "loop_key": "F-502", "location": "plc"}])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["pid_tag"], "FIT-0502")
        self.assertEqual(row["match_method"], "unresolved")
        self.assertIsNone(row["historian_tag"])
        self.assertEqual(row["confidence"], 0.0)


class WordsToByteSnapshot(unittest.TestCase):
    def test_siemens_words_are_already_byte_addressed(self):
        # a word of 666 (0x029A) at byte address 10, step 2 (S7 build_range_tags steps n by 2)
        snap = crosswalk.words_to_byte_snapshot("s7comm", {10: 0x029A})
        self.assertEqual(snap, {10: 0x02, 11: 0x9A})

    def test_mc_words_are_register_indexed_not_byte_addressed(self):
        # register 5 (word index) -> byte pair (10, 11), distinct from register 6 -> (12, 13)
        snap = crosswalk.words_to_byte_snapshot("mc_protocol_3e", {5: 0x029A, 6: 1})
        self.assertEqual(snap, {10: 0x02, 11: 0x9A, 12: 0x00, 13: 0x01})


class ResolveCandidates(unittest.TestCase):
    def test_finds_the_known_value(self):
        snap = crosswalk.words_to_byte_snapshot("s7comm", {10: 423})     # u16/10 == 42.3
        got = crosswalk.resolve_candidates(snap, 42.3)
        self.assertTrue(any(c["addr"] == 10 and c["encoding"] == "u16/10" for c in got))


class ConfirmMatch(unittest.TestCase):
    def test_exact_match_gets_full_confidence(self):
        row = crosswalk.new_row("FIT-0502", "F-502", "plc")
        candidate = {"addr": 10, "encoding": "u16/10", "value": 42.3, "diff": 0.0}
        crosswalk.confirm_match(row, candidate, "GW_ACME.AI_07", "pratik")
        self.assertEqual(row["match_method"], "engineer_confirmed")
        self.assertEqual(row["historian_tag"], "GW_ACME.AI_07")
        self.assertEqual(row["source_register"], "10 (u16/10)")
        self.assertEqual(row["confidence"], 1.0)
        self.assertIn("pratik", row["evidence"])

    def test_a_looser_match_gets_lower_confidence(self):
        row = crosswalk.new_row("FIT-0502")
        candidate = {"addr": 10, "encoding": "u16/10", "value": 42.3, "diff": 0.3}
        crosswalk.confirm_match(row, candidate, "GW_ACME.AI_07", "pratik")
        self.assertLess(row["confidence"], 1.0)
        self.assertGreater(row["confidence"], 0.0)


class VerifyPair(unittest.TestCase):
    def test_agreement_raises_confidence_on_both_rows(self):
        row_a = crosswalk.new_row("FIT-0502")
        row_b = crosswalk.new_row("FIT-0502-redundant")
        row_a["confidence"] = row_b["confidence"] = 0.5
        row_a["evidence"] = row_b["evidence"] = "engineer confirmed"
        result = {"ok": True, "label": "a vs b"}
        crosswalk.verify_pair(row_a, row_b, result)
        self.assertEqual(row_a["confidence"], 0.95)
        self.assertEqual(row_b["confidence"], 0.95)
        self.assertIn("cross-checked", row_a["evidence"])

    def test_disagreement_does_not_touch_confidence(self):
        row_a = crosswalk.new_row("FIT-0502")
        row_a["confidence"] = 0.8
        result = {"ok": False, "label": "a vs b"}
        crosswalk.verify_pair(row_a, crosswalk.new_row("other"), result)
        self.assertEqual(row_a["confidence"], 0.8)


class MissingLinks(unittest.TestCase):
    def test_only_unresolved_control_system_rows_are_flagged(self):
        resolved = crosswalk.new_row("FIT-0502", location="plc")
        resolved["match_method"] = "engineer_confirmed"
        unresolved_plc = crosswalk.new_row("PT-0100", location="plc")
        unresolved_field = crosswalk.new_row("TI-0200", location="field")      # not a control-system location
        rows = [resolved, unresolved_plc, unresolved_field]
        self.assertEqual(crosswalk.missing_links(rows), [unresolved_plc])


class SaveLoad(unittest.TestCase):
    def test_round_trips(self):
        rows = crosswalk.new_crosswalk([{"pid_tag": "FIT-0502", "loop_key": "F-502", "location": "plc"}])
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            path = f.name
        try:
            crosswalk.save_crosswalk(path, rows)
            got = crosswalk.load_crosswalk(path)
        finally:
            os.unlink(path)
        self.assertEqual(got, rows)


if __name__ == "__main__":
    unittest.main()


class PhysicalAddresses(unittest.TestCase):
    """Review finding on PR #65: MC / Modbus candidates were saved as the synthetic byte offset (2n), not register n."""

    def test_modbus_match_is_saved_as_the_real_register(self):
        snap = crosswalk.words_to_byte_snapshot("modbus_tcp", {5: 423})
        got = [c for c in crosswalk.resolve_candidates(snap, 42.3, protocol="modbus_tcp") if c["encoding"] == "u16/10"]
        self.assertEqual(got[0]["register"], 5)
        row = crosswalk.new_row("FIT-0502")
        crosswalk.confirm_match(row, got[0], "GW_ACME.AI_07", "eng", protocol="modbus_tcp", area="holding")
        self.assertEqual(row["source_register"], "holding 5 (u16/10)")

    def test_mc_match_names_the_device(self):
        snap = crosswalk.words_to_byte_snapshot("mc_protocol_3e", {100: 423})
        c = [c for c in crosswalk.resolve_candidates(snap, 42.3, protocol="mc_protocol_3e") if c["encoding"] == "u16/10"][0]
        self.assertEqual(crosswalk.source_label(c, "mc_protocol_3e", "D"), "D100 (u16/10)")

    def test_s7_keeps_the_byte_address(self):
        snap = crosswalk.words_to_byte_snapshot("s7comm", {10: 423})
        c = [c for c in crosswalk.resolve_candidates(snap, 42.3, protocol="s7comm") if c["encoding"] == "u16/10"][0]
        self.assertEqual(crosswalk.source_label(c, "s7comm", "DB1"), "DB1.10 (u16/10)")

    def test_word_protocols_drop_half_register_candidates(self):
        snap = crosswalk.words_to_byte_snapshot("modbus_tcp", {5: 0x00AB, 6: 0xCD00})
        got = crosswalk.resolve_candidates(snap, 0xABCD, tolerance=0, protocol="modbus_tcp")
        self.assertFalse(any(c["addr"] % 2 for c in got))

    def test_modbus_default_area_is_one_the_driver_accepts(self):
        self.assertIn(crosswalk.DEFAULT_AREA["modbus_tcp"], crosswalk.MODBUS_AREAS)


class PairProblem(unittest.TestCase):
    """Review finding on PR #65: the same tag picked twice compared a reading with itself and marked the pair verified."""

    def test_same_tag_twice_is_refused(self):
        self.assertIsNotNone(crosswalk.pair_problem("AI_07", "AI_07"))
        self.assertIsNotNone(crosswalk.pair_problem("AI_07", ""))
        self.assertIsNone(crosswalk.pair_problem("AI_07", "AI_08"))

    def test_rows_on_the_same_historian_tag_do_not_raise_confidence(self):
        a, b = crosswalk.new_row("FIT-1"), crosswalk.new_row("FIT-2")
        a["historian_tag"] = b["historian_tag"] = "GW_ACME.AI_07"
        a["confidence"] = b["confidence"] = 0.5
        out = crosswalk.verify_pair(a, b, {"ok": True, "label": "x"})
        self.assertIsNone(out["ok"])
        self.assertEqual(a["confidence"], 0.5)


class ReviewFollowUps(unittest.TestCase):
    """Second review on PR #66."""

    def test_coils_are_not_offered_for_a_register_search(self):
        self.assertNotIn("coil", crosswalk.MODBUS_AREAS)

    def test_verify_pair_returns_the_guarded_result_for_the_dialog(self):
        a, b = crosswalk.new_row("FIT-1"), crosswalk.new_row("FIT-2")
        a["historian_tag"] = b["historian_tag"] = "GW_ACME.AI_07"
        shown = crosswalk.verify_pair(a, b, {"ok": True, "label": "x"})
        self.assertIsNone(shown["ok"])
        self.assertIn("same tag", shown["reason"])
