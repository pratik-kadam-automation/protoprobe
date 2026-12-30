"""lab_flow: preload and export, with a tiny stand-in for the standard flow (its real nodes are not in this repository)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import lab_flow as lf

STANDARD = [
    {"id": "t1", "type": "tab", "label": "1 CONFIG"},
    {"id": "tx", "type": "tab", "label": "EXAMPLES (copy from here)"},
    {"id": "ex", "type": "debug", "z": "tx", "wires": []},
    {"id": "nrs_cfg", "type": "function", "z": "t1", "name": "CONFIG", "func": "var site = {};\nvar machines = {};\n" + lf.MARKER + "\nreturn null;", "wires": [[]]},
    {"id": "nrs_calc", "type": "function", "z": "t1", "name": "CALC", "func": "return msg;", "wires": [["nrs_mq_out", "nrs_c0"]]},
    {"id": "nrs_gate", "type": "function", "z": "t1", "name": "GATE", "func": "return msg;", "wires": [[]]},
    {"id": "nrs_c0", "type": "change", "z": "t1", "wires": [[]]},
    {"id": "g", "type": "edge get node", "z": "t1", "wires": [[]]},
    {"id": "nrs_mq_out", "type": "mqtt out", "z": "t1", "broker": "", "wires": []},
    {"id": "nrs_mq_vpn", "type": "mqtt out", "z": "t1", "broker": "", "wires": []},
]


class LabFlow(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.flows = os.path.join(self.dir.name, "nodered", "lab-flows.json")

    def copy(self):
        return lf.pc_copy(STANDARD, "C:\\lab\\log", 1502, 1883)

    def test_the_pc_copy_stays_on_this_laptop(self):
        by_id = {n["id"]: n for n in self.copy()}
        self.assertFalse({"tx", "ex", "g", "nrs_c0"} & set(by_id))
        self.assertEqual(by_id["nrs_calc"]["wires"], [["nrs_mq_out"]])
        self.assertEqual(by_id["nrs_mq_vpn"]["type"], "debug")
        self.assertEqual(by_id[by_id["nrs_mq_out"]["broker"]]["broker"], "127.0.0.1")
        func = by_id["nrs_cfg"]["func"]
        self.assertLess(func.index("Demo PLC"), func.index(lf.PC_BLOCK))
        self.assertLess(func.index(lf.PC_BLOCK), func.index(lf.MARKER))
        self.assertIn("C:/lab/log", func)

    def test_empty_means_nothing_of_yours_and_a_replaced_flow_is_kept(self):
        self.assertTrue(lf.is_empty(self.flows))
        self.assertEqual(lf.write_flow(self.flows, [{"id": "a", "type": "tab"}]), "")
        self.assertTrue(lf.is_empty(self.flows))
        lf.write_flow(self.flows, self.copy())
        self.assertFalse(lf.is_empty(self.flows))
        kept = lf.write_flow(self.flows, self.copy())
        self.assertEqual(lf.read_flow(kept), self.copy())
        with open(self.flows, "w") as f:
            f.write("{damaged")
        self.assertFalse(lf.is_empty(self.flows))

    def test_export_takes_config_and_calc_only(self):
        flow = self.copy()
        by_id = {n["id"]: n for n in flow}
        by_id["nrs_cfg"]["func"] = by_id["nrs_cfg"]["func"].replace("Demo PLC", "Line 1").replace("192.0.2.10", "10.0.0.5")
        by_id["nrs_calc"]["func"] = "// mine\nreturn msg;"
        by_id["nrs_gate"]["func"] = "return null;"
        flow.append({"id": "new1", "type": "debug", "name": "my debug", "z": "t1", "wires": []})
        lf.write_flow(self.flows, flow)
        out, warnings = lf.export_gateway(self.flows, STANDARD)
        out_by = {n["id"]: n for n in out}
        self.assertEqual([n["id"] for n in out], [n["id"] for n in STANDARD])
        self.assertIn("Line 1", out_by["nrs_cfg"]["func"])
        self.assertNotIn(lf.PC_BLOCK, out_by["nrs_cfg"]["func"])
        self.assertNotIn("127.0.0.1", json.dumps(out))
        self.assertEqual(out_by["nrs_calc"]["func"], "// mine\nreturn msg;")
        self.assertEqual(out_by["nrs_gate"]["func"], "return msg;")
        said = " | ".join(warnings)
        self.assertIn("deployment_id is still DP_DEMO_001", said)
        self.assertIn("GATE", said)
        self.assertIn("my debug", said)
        self.assertNotIn("PLC address", said)

    def test_the_demo_values_are_warned_about(self):
        lf.write_flow(self.flows, self.copy())
        self.assertIn("PLC address", " | ".join(lf.export_gateway(self.flows, STANDARD)[1]))

    def test_mistakes_are_said(self):
        with self.assertRaises(lf.FlowError):
            lf.export_gateway(self.flows, STANDARD)
        lf.write_flow(self.flows, [{"id": "a", "type": "tab"}])
        with self.assertRaises(lf.FlowError):
            lf.export_gateway(self.flows, STANDARD)
        with self.assertRaises(lf.FlowError):
            lf.read_standard(self.flows)


if __name__ == "__main__":
    unittest.main()
