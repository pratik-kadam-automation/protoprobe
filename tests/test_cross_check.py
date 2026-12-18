import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cross_check as cc  # noqa: E402


class ComparePair(unittest.TestCase):
    def test_values_that_agree(self):
        row = cc.compare_pair({"a": (70.0, None), "b": (70.4, None)}, "a", "b", tolerance=0.02)
        self.assertTrue(row["ok"])
        self.assertEqual(row["reason"], "")

    def test_values_that_disagree(self):
        row = cc.compare_pair({"a": (70.0, None), "b": (90.0, None)}, "a", "b", tolerance=0.02)
        self.assertFalse(row["ok"])
        self.assertIn("differ by", row["reason"])

    def test_near_zero_floor_avoids_false_alarms(self):
        row = cc.compare_pair({"a": (0.01, None), "b": (0.03, None)}, "a", "b", tolerance=0.02)
        self.assertTrue(row["ok"])                        # diff 0.02 is within the flat 0.05 floor

    def test_a_read_error_cannot_be_compared(self):
        row = cc.compare_pair({"a": (70.0, None), "b": (None, "timeout")}, "a", "b")
        self.assertIsNone(row["ok"])
        self.assertIn("timeout", row["reason"])

    def test_a_missing_name_counts_as_not_read(self):
        row = cc.compare_pair({"a": (70.0, None)}, "a", "missing")
        self.assertIsNone(row["ok"])
        self.assertIn("not read", row["reason"])

    def test_non_numeric_value(self):
        row = cc.compare_pair({"a": ("fault", None), "b": (70.0, None)}, "a", "b")
        self.assertIsNone(row["ok"])
        self.assertEqual(row["reason"], "not a number")

    def test_default_label_names_both_tags(self):
        row = cc.compare_pair({"a": (1, None), "b": (1, None)}, "a", "b")
        self.assertEqual(row["label"], "a vs b")

    def test_custom_label(self):
        row = cc.compare_pair({"a": (1, None), "b": (1, None)}, "a", "b", label="Strand 1 vs Strand 2")
        self.assertEqual(row["label"], "Strand 1 vs Strand 2")


class ComparePairs(unittest.TestCase):
    def test_several_pairs_in_order(self):
        results = {"a": (70.0, None), "b": (70.0, None), "c": (1.0, None), "d": (5.0, None)}
        rows = cc.compare_pairs(results, [("a", "b"), ("c", "d", "set vs actual")])
        self.assertEqual([r["label"] for r in rows], ["a vs b", "set vs actual"])
        self.assertTrue(rows[0]["ok"])
        self.assertFalse(rows[1]["ok"])

    def test_disagreements_excludes_read_errors(self):
        results = {"a": (70.0, None), "b": (90.0, None), "c": (None, "timeout"), "d": (5.0, None)}
        rows = cc.compare_pairs(results, [("a", "b"), ("c", "d")])
        flagged = cc.disagreements(rows)
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]["label"], "a vs b")


if __name__ == "__main__":
    unittest.main()
