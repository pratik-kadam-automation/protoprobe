import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hmi_sniffer_gate as gate  # noqa: E402

FULL = {
    "plc_offline": "unplugged the PLC's Ethernet cable at the switch, 14:02",
    "machine_stopped": "line stopped and locked out, confirmed with the operator",
    "authorised_by": "site supervisor R. Mehta",
    "understands_fake_answers": "yes, read and understood",
}


class Missing(unittest.TestCase):
    def test_nothing_missing_when_every_item_has_text(self):
        self.assertEqual(gate.missing(FULL), [])
        self.assertTrue(gate.can_start(FULL))

    def test_empty_dict_is_missing_everything(self):
        self.assertEqual(set(gate.missing({})), set(gate.REQUIRED))
        self.assertFalse(gate.can_start({}))

    def test_a_blank_or_whitespace_answer_still_counts_as_missing(self):
        partial = dict(FULL, plc_offline="   ")
        self.assertIn("plc_offline", gate.missing(partial))

    def test_a_bare_true_is_not_accepted(self):
        partial = dict(FULL, machine_stopped=True)
        self.assertIn("machine_stopped", gate.missing(partial))

    def test_one_missing_item_leaves_the_rest_satisfied(self):
        partial = {k: v for k, v in FULL.items() if k != "authorised_by"}
        self.assertEqual(gate.missing(partial), ["authorised_by"])


class StartSession(unittest.TestCase):
    def test_raises_and_names_the_gap_with_its_reason(self):
        with self.assertRaises(ValueError) as cm:
            gate.start_session({})
        text = str(cm.exception)
        for key in gate.REQUIRED:
            self.assertIn(key, text)
        self.assertIn("by name", text)             # the authorised_by reason text made it into the message

    def test_a_complete_set_returns_a_session_with_a_deadline(self):
        session = gate.start_session(FULL, now=1000.0)
        self.assertEqual(session["started_at"], 1000.0)
        self.assertEqual(session["deadline"], 1000.0 + gate.MAX_SESSION_S)
        self.assertEqual(session["confirmations"], FULL)

    def test_now_can_be_a_clock_function(self):
        session = gate.start_session(FULL, now=lambda: 500.0)
        self.assertEqual(session["started_at"], 500.0)


class Expiry(unittest.TestCase):
    def test_not_expired_partway_through(self):
        session = gate.start_session(FULL, now=0.0)
        self.assertFalse(gate.expired(session, now=10.0))
        self.assertGreater(gate.remaining_s(session, now=10.0), 0)

    def test_expired_once_past_the_deadline(self):
        session = gate.start_session(FULL, now=0.0)
        self.assertTrue(gate.expired(session, now=gate.MAX_SESSION_S + 1))
        self.assertEqual(gate.remaining_s(session, now=gate.MAX_SESSION_S + 1), 0.0)

    def test_expired_exactly_at_the_deadline(self):
        session = gate.start_session(FULL, now=0.0)
        self.assertTrue(gate.expired(session, now=gate.MAX_SESSION_S))


if __name__ == "__main__":
    unittest.main()
