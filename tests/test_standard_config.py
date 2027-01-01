"""The CONFIG and SOURCES text made from a commissioning pack for the standard gateway flow. No Tk."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import standard_config as sc

PACK = {"site": {"gateway_id": "GW_X", "deployment_id": "DP_X"},
        "machines": [{"machine_id": "MC-1", "name": "Press", "plc": {"protocol": "modbus_tcp", "ip": "x.x.x.x", "port": 502, "unit_id": 3, "prefix": "P_"},
                      "tags": [{"name": "Speed", "address": "holding[100]", "datatype": "float32", "byte_order": "CDAB", "type": "instantaneous", "scale": 1},
                               {"name": "Run", "address": "holding[50].3", "datatype": "bool", "type": "boolean"},
                               {"name": "Count", "address": "input[7]", "datatype": "uint16", "type": "delta", "scale": 1}]}]}


class Standard(unittest.TestCase):
    def test_modbus_holding_registers_go_into_config_and_the_rest_to_sources(self):
        mapped, left = sc.modbus_points(PACK)
        self.assertEqual(mapped, [{"machine": "MC_1", "name": "Speed", "reg": 101, "type": "f32", "swap": True},
                                  {"machine": "MC_1", "name": "Run", "reg": 51, "bit": 3}])
        self.assertEqual([t["name"] for t in left], ["Count"])
        self.assertIn("topic MC_1.Count", sc.sources_text(PACK))
        self.assertEqual(list(sc.message(PACK)["data"]), ["P_Speed", "P_Run", "P_Count"])

    def test_the_config_text_is_valid_javascript_and_keeps_mqtt_off(self):
        text = sc.export_text(PACK, 15)
        self.assertIn("mqtt_on: false", text)
        self.assertIn("send_every_s: 15", text)
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        path = os.path.join(tempfile.mkdtemp(), "config.js")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertEqual(subprocess.run([node, "--check", path], capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
