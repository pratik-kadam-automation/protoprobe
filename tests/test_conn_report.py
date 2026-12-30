import csv
import glob
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import conn_report as cr


class Report(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(cr.stop)

    def rows(self):
        out = []
        for path in glob.glob(os.path.join(self.dir.name, "reports", "*.csv")):
            with open(path, encoding="utf-8-sig", newline="") as f:
                out += list(csv.DictReader(f))
        return out

    def test_nothing_is_written_until_started(self):
        cr.stop()
        self.assertFalse(cr.record("OK", "read", "plc_1"))

    def test_success_and_failure_are_kept_without_secrets_or_repeats(self):
        cr.start(os.path.join(self.dir.name, "workspace.json"))
        iface = {"ip": "192.0.2.5", "port": 502, "password": "p", "username": "u", "private_key": "k"}
        tags = [{"name": "speed", "address": 1, "data_type": "int16"}, {"name": "temp", "address": 2}]
        for _ in range(3):
            cr.read_result("plc_1", "modbus_tcp", iface, tags, {"speed": (40, None), "temp": (None, "exception 2")})
        cr.record("FAIL", "polling", "plc_1", "modbus_tcp", iface, "=cmd\nsecond line")
        rows = self.rows()
        self.assertEqual([r["result"] for r in rows], ["PARTLY", "FAIL"])
        self.assertIn("speed [1 int16] = 40", rows[0]["detail"])
        self.assertIn("FAILED: exception 2", rows[0]["detail"])
        self.assertEqual(rows[0]["settings"], "ip=192.0.2.5, port=502")
        self.assertEqual(rows[1]["detail"], "'=cmd | second line")

    def test_only_new_lines_are_sent_and_a_failure_keeps_them(self):
        cr.start(os.path.join(self.dir.name, "workspace.json"))
        cr.record("OK", "read", "a")
        sent = []

        def refuse(*a):
            raise ValueError("no VPN")

        def take(address, app, version, text):
            sent.append(text)
        with self.assertRaises(ValueError):
            cr.send_new("host:3000", "ProtoProbe", "1", refuse)
        self.assertEqual(cr.send_new("host:3000", "ProtoProbe", "1", take), 1)
        self.assertEqual(cr.send_new("host:3000", "ProtoProbe", "1", take), 0)
        cr.record("FAIL", "read", "b")
        self.assertEqual(cr.send_new("host:3000", "ProtoProbe", "1", take), 1)
        self.assertIn(",read,b,", sent[1])
        self.assertNotIn(",read,a,", sent[1])

    def test_a_folder_that_cannot_be_written_does_not_raise(self):
        blocker = os.path.join(self.dir.name, "reports")
        open(blocker, "w").close()
        cr.start(os.path.join(self.dir.name, "workspace.json"))
        self.assertFalse(cr.record("OK", "read", "x"))


if __name__ == "__main__":
    unittest.main()
