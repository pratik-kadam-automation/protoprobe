"""The real-PLC test copy of the standard flow, the values fed to it, and the per-machine backup folder. No Tk, no network."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import lab_flow
import real_feed
import site_backup
import standard_config

PACK = {"site": {"client": "site a", "gateway_id": "GW_X", "deployment_id": "DP_X"},
        "machines": [{"machine_id": "MC_1", "name": "Press", "plc": {"protocol": "modbus_tcp", "ip": "10.0.0.5", "port": 502, "prefix": ""},
                      "tags": [{"name": "Speed", "address": "holding[1]", "datatype": "int16", "type": "instantaneous", "confidence": "confirmed"},
                               {"name": "Run", "address": "coil[2]", "datatype": "bool", "type": "boolean", "confidence": "unverified"}]}]}
STANDARD = [{"id": "nrs_cfg", "type": "function", "z": "t", "func": "x\n" + lab_flow.MARKER + "\ny", "wires": [[]]},
            {"id": "nrs_calc", "type": "function", "z": "core", "func": "c", "wires": [[]]},
            {"id": "nrs_mq_out", "type": "mqtt out", "z": "core", "broker": "aws", "wires": []}]


class RealTest(unittest.TestCase):
    def test_the_real_copy_keeps_the_plc_address_and_sends_only_to_this_laptop(self):
        flow = {n["id"]: n for n in lab_flow.real_copy(STANDARD, "log", 1884, standard_config.config_text(PACK), real_feed.PREFIX)}
        text = flow["nrs_cfg"]["func"]
        self.assertIn('"ip": "10.0.0.5"', text)
        self.assertNotIn("127.0.0.1", text)
        self.assertEqual(flow["nrs_mq_out"]["broker"], "lab_mqtt")
        self.assertEqual(flow["lab_feed_fn"]["wires"], [["nrs_calc"]])
        self.assertEqual(flow["lab_feed_in"]["topic"], real_feed.PREFIX + "#")

    def test_only_tags_the_flow_cannot_read_are_fed_and_missing_values_are_not_made_up(self):
        self.assertEqual(real_feed.messages(PACK, {"Speed": 5, "Run": True}), [("protoprobe-feed/MC_1.Run", "1")])
        self.assertEqual(real_feed.messages(PACK, {}), [])

    def test_backup_folder_says_not_tested_unless_a_test_ran_and_never_overwrites(self):
        root = tempfile.mkdtemp()
        one = site_backup.save(root, PACK, now=0)
        two = site_backup.save(root, PACK, tested={"how": "real PLC", "when": "today"}, extra={"flow.json": "[]"}, now=0)
        self.assertNotEqual(one, two)
        with open(os.path.join(one, "README.txt"), encoding="utf-8") as f:
            self.assertIn("NOT TESTED", f.read())
        self.assertEqual(sorted(os.listdir(two)), ["README.txt", "config.js", "flow.json", "gateway-message.json", "pack.json"])


if __name__ == "__main__":
    unittest.main()
