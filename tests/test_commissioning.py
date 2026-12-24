"""Engine tests: a simulated PLC with hidden tags and decoys, no hardware, no Tk."""
import json
import os
import random
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import commissioning as cm

T0 = 1793955600          # 2026-11-06T09:00:00Z


def words_of_float(value, order):
    """The two registers a PLC would hold for a float32 in the given byte order."""
    b = struct.pack(">f", value)
    idx = {"ABCD": (0, 1, 2, 3), "CDAB": (2, 3, 0, 1), "BADC": (1, 0, 3, 2), "DCBA": (3, 2, 1, 0)}[order]
    # inverse of commissioning._order: the stored bytes are such that reading them in `order` gives b
    stored = [0, 0, 0, 0]
    for out_pos, src in enumerate(idx):
        stored[src] = b[out_pos]
    return (stored[0] << 8) | stored[1], (stored[2] << 8) | stored[3]


class FakePLC:
    """An FX5U-like machine: noise everywhere, plus hidden tags at known addresses."""
    def __init__(self, seed=7):
        rnd = random.Random(seed)
        self.base = {a: rnd.randrange(0, 65536) for a in range(0, 2000)}
        for a in range(0, 2000, 7):          # lots of small plausible numbers, to tempt coincidences
            self.base[a] = rnd.randrange(0, 60)

    def memory(self, speed, mould, run, billets, temp):
        w = dict(self.base)
        w[100], w[101] = words_of_float(speed, "CDAB")          # float32, word-swapped
        raw = int(round(mould * 10))
        w[102] = raw & 0xFFFF                                    # int16 x0.1 (can be negative)
        w[50] = (w.get(50, 0) & ~(1 << 3)) | (run << 3)          # run = bit 3 of D50
        w[200] = billets                                         # uint16 counter
        w[300] = temp                                            # int16, scale 1
        return {"D": w}


SIG = {s["key"]: s for m in cm.MACHINES.values() for s in m["signals"]}
SIG["temp"] = {"drift": 0.001}


def moment(plc, at, phase, hmi_text, **state):
    hmi = {k: cm.hmi_reading(SIG.get(k, {}), v) for k, v in hmi_text.items()}
    return cm.Moment(T0 + at, hmi, plc.memory(**state), phase)


REGIONS = [cm.Region("D", "D", 0, 1999)]
ORDERS = cm.MAKES["mitsubishi"][2]


class Parse(unittest.TestCase):
    def test_hmi_value_and_tolerance(self):
        self.assertEqual(cm.parse_hmi_value("1.25")[0], 1.25)
        v, tol = cm.parse_hmi_value("1.25")
        self.assertAlmostEqual(tol, 0.005 + 0.005 * 1.25)
        self.assertEqual(cm.parse_hmi_value("41")[0], 41)
        self.assertEqual(cm.parse_hmi_value("1,8")[0], 1.8)               # decimal comma
        self.assertEqual(cm.parse_hmi_value("ON"), (1.0, 0.0))
        self.assertEqual(cm.parse_hmi_value("off"), (0.0, 0.0))
        for bad in ("", "abc", "nan", "inf"):
            with self.assertRaises(ValueError):
                cm.parse_hmi_value(bad)

    def test_float_interpretations(self):
        w0, w1 = words_of_float(1.25, "CDAB")
        got = {(d, o): v for d, o, _, v in cm.interpretations(w0, w1)}
        self.assertAlmostEqual(got[("float32", "CDAB")], 1.25)
        self.assertNotAlmostEqual(got[("float32", "ABCD")], 1.25)


class Find(unittest.TestCase):
    def setUp(self):
        self.plc = FakePLC()
        self.m1 = moment(self.plc, 0, "find", {"speed": "1.25", "mould": "3.2", "run": "ON", "billets": "41", "temp": "1520"},
                         speed=1.25, mould=3.2, run=1, billets=41, temp=1520)
        self.m2 = moment(self.plc, 600, "find", {"speed": "1.8", "mould": "-1.5", "run": "OFF", "billets": "42", "temp": "1590"},
                         speed=1.8, mould=-1.5, run=0, billets=42, temp=1590)

    def top(self, key, moments=None):
        return cm.find_numeric(moments or [self.m1, self.m2], key, REGIONS, ORDERS, kind=SIG.get(key, {}).get("kind", "number"))

    def test_each_hidden_tag_is_found_first_with_the_right_reading(self):
        c = self.top("speed")[0]
        self.assertEqual((c.addr, c.datatype, c.byte_order, c.scale), (100, "float32", "CDAB", 1))
        self.assertTrue(c.strong)
        c = self.top("mould")[0]
        self.assertEqual((c.addr, c.datatype, c.scale), (102, "int16", 0.1))     # negative value and scale both found
        c = self.top("temp")[0]
        self.assertEqual((c.addr, c.datatype, c.scale), (300, "int16", 1))
        c = self.top("billets")[0]
        self.assertEqual((c.addr, c.datatype, c.scale), (200, "uint16", 1))

    def test_two_readings_remove_the_coincidences_one_reading_leaves(self):
        one = self.top("billets", [self.m1])
        two = self.top("billets")
        self.assertGreater(len([c for c in one if c.strong]), 1, "a single value matches several addresses")
        self.assertEqual([c.addr for c in two if c.strong][:1], [200])
        self.assertLess(len([c for c in two if c.strong]), len([c for c in one if c.strong]) + 1)

    def test_a_missing_scale_is_detected(self):
        plc = FakePLC(3)
        a = moment(plc, 0, "find", {"billets": "41"}, speed=1, mould=0, run=1, billets=4100, temp=1)
        b = moment(plc, 600, "find", {"billets": "42"}, speed=1, mould=0, run=1, billets=4200, temp=1)
        c = cm.find_numeric([a, b], "billets", REGIONS, ORDERS, kind="counter")[0]
        self.assertEqual((c.addr, c.scale), (200, 0.01))

    def test_on_off_bit(self):
        found = cm.find_bits([self.m1, self.m2], "run", REGIONS)
        self.assertIn((50, 3), [(a, b) for _, a, b in found])
        # the HMI only ever showed ON: far too many bits qualify, so nothing is offered
        self.assertEqual(cm.find_bits([self.m1], "run", REGIONS), [])
        same = moment(self.plc, 100, "find", {"run": "ON"}, speed=1, mould=0, run=1, billets=1, temp=1)
        self.assertEqual(cm.find_bits([self.m1, same], "run", REGIONS), [])

    def test_decode_candidate_reads_a_later_memory(self):
        c = self.top("speed")[0]
        later = self.plc.memory(speed=0.9, mould=0, run=1, billets=50, temp=1500)
        self.assertAlmostEqual(cm.decode_candidate(later, c), 0.9, places=5)
        self.assertIsNone(cm.decode_candidate({"D": {}}, c))

    def test_nothing_matches_a_value_that_is_not_in_memory(self):
        a = moment(self.plc, 0, "find", {"x": "77777.5"}, speed=1, mould=0, run=1, billets=1, temp=1)
        b = moment(self.plc, 600, "find", {"x": "88888.5"}, speed=1, mould=0, run=1, billets=1, temp=1)
        self.assertEqual([c for c in cm.find_numeric([a, b], "x", REGIONS, ORDERS) if c.strong], [])

    def test_readings_too_close_together_are_flagged_as_unable_to_tell_candidates_apart(self):
        close = moment(self.plc, 600, "find", {"billets": "41"}, speed=1, mould=0, run=1, billets=41, temp=1)
        cands = cm.find_numeric([self.m1, close], "billets", REGIONS, ORDERS, kind="counter")
        self.assertFalse(cm.distinguishable([self.m1, close], "billets"))
        self.assertTrue(cands and all(not c.discriminating for c in cands))
        self.assertTrue(cm.distinguishable([self.m1, self.m2], "billets"))
        self.assertTrue(all(c.discriminating for c in self.top("billets")))

    def test_a_decoy_that_equals_the_value_in_only_one_reading_is_not_strong(self):
        # D75 and friends sit at a constant: 41 matches the first reading only, so they must lose to D200
        strong = [c for c in self.top("billets") if c.strong]
        self.assertEqual([(c.addr, c.datatype) for c in strong][:1], [(200, "uint16")])
        self.assertNotIn(75, [c.addr for c in strong])


class Gate(unittest.TestCase):
    def tag(self, evid, **kw):
        sig = cm.MACHINES["ccm"]["signals"][1]
        return cm.make_tag(sig, "D100", "float32", "CDAB", 1, evid, **kw)

    def ev(self, h, r, minutes, phase):
        return cm.evidence(h, r, T0 + minutes * 60, phase, "engineer")

    def test_find_readings_alone_never_confirm(self):
        t = self.tag([self.ev(1.25, 1.25, 0, "find"), self.ev(1.8, 1.8, 10, "find")])
        self.assertEqual(t["confidence"], "probable")

    def test_two_fresh_matching_readings_confirm(self):
        t = self.tag([self.ev(1.25, 1.25, 0, "find"), self.ev(1.8, 1.8, 10, "find"), self.ev(1.5, 1.5, 20, "verify"), self.ev(0.9, 0.9, 30, "verify")])
        self.assertEqual(t["confidence"], "confirmed")

    def test_same_hmi_value_twice_does_not_confirm_a_measurement(self):
        t = self.tag([self.ev(1.5, 1.5, 20, "verify"), self.ev(1.5, 1.5, 30, "verify")])
        self.assertEqual(t["confidence"], "probable")

    def test_readings_seconds_apart_do_not_confirm(self):
        t = self.tag([cm.evidence(1.5, 1.5, T0, "verify", "e"), cm.evidence(0.9, 0.9, T0 + 10, "verify", "e")])
        self.assertEqual(t["confidence"], "probable")

    def test_a_fresh_reading_that_disagrees_blocks_confirmation(self):
        t = self.tag([self.ev(1.5, 1.5, 20, "verify"), self.ev(0.9, 9.0, 30, "verify")])
        self.assertEqual(t["confidence"], "probable")

    def test_no_evidence_is_unverified(self):
        self.assertEqual(self.tag([])["confidence"], "unverified")

    def test_a_setpoint_may_stay_the_same(self):
        sp = dict(cm.MACHINES["stenter"]["signals"][4])            # width setpoint
        t = cm.make_tag(sp, "D500", "uint16", "", 1, [self.ev(2400, 2400, 0, "verify"), self.ev(2400, 2400, 10, "verify")])
        self.assertEqual(t["confidence"], "confirmed")


class Questionnaire(unittest.TestCase):
    def test_defaults_follow_the_make(self):
        d = cm.derive({"plc_make": "mitsubishi"})
        self.assertEqual((d["protocol"], d["port"], d["byte_orders"][0]), ("mc", 5006, "CDAB"))
        d = cm.derive({"plc_make": "siemens"})
        self.assertEqual((d["protocol"], d["port"], d["byte_orders"][0]), ("s7", 102, "ABCD"))
        d = cm.derive({"plc_make": "modbus", "plc_port": "1502"})
        self.assertEqual((d["protocol"], d["port"]), ("modbus_tcp", 1502))

    def test_a_known_byte_order_goes_first(self):
        self.assertEqual(cm.derive({"plc_make": "mitsubishi", "byte_order_known": "DCBA"})["byte_orders"][0], "DCBA")

    def test_required_answers_and_conditional_questions(self):
        d = cm.derive({"plc_make": "mitsubishi", "machine_type": "ccm"})
        self.assertIn("client", d["missing"]); self.assertIn("machine_id", d["missing"]); self.assertIn("plc_ip", d["missing"])
        self.assertEqual(cm.derive({"client": "x", "machine_id": "M1", "plc_make": "modbus_rtu"})["missing"], [])   # serial: no IP asked
        q = {q.key: q for q in cm.QUESTIONS}
        self.assertTrue(q["counters_reset"].visible({"machine_type": "ccm"}))
        self.assertFalse(q["counters_reset"].visible({"machine_type": "cbr"}))
        self.assertTrue(q["rack"].visible({"plc_make": "siemens"})); self.assertFalse(q["rack"].visible({"plc_make": "mitsubishi"}))

    def test_scan_plan(self):
        self.assertEqual([(r.name, r.step) for r in cm.scan_plan({"plc_make": "siemens", "db_numbers": "1, 2,10"})], [("DB1", 2), ("DB2", 2), ("DB10", 2)])
        mb = cm.scan_plan({"plc_make": "modbus"})
        self.assertEqual([(r.name, r.enabled) for r in mb], [("holding", True), ("input", True), ("coil", False)])
        self.assertEqual(cm.scan_plan({"plc_make": "opcua"}), [])


class Pack(unittest.TestCase):
    def test_pack_from_a_session_is_valid_and_summarised(self):
        plc = FakePLC()
        answers = {"client": "acme", "machine_id": "MC_CCM_001", "machine_name": "CCM strand 1", "machine_type": "ccm", "plc_make": "mitsubishi",
                   "plc_ip": "192.168.1.10", "prefix": "S1_", "counters_reset": "Billet_Count", "gateway_id": "GW_ACME_001_000001"}
        sig = cm.MACHINES["ccm"]["signals"][1]
        ev = [cm.evidence(1.25, 1.25, T0, "find", "engineer"), cm.evidence(1.5, 1.5, T0 + 1200, "verify", "engineer"), cm.evidence(0.9, 0.9, T0 + 1800, "verify", "engineer")]
        pack = cm.build_pack(answers, [cm.make_tag(sig, "D100", "float32", "CDAB", 1, ev)], "engineer")
        self.assertEqual(cm.validate_pack(pack), [])
        self.assertEqual(pack["machines"][0]["type"], "Continuous casting machine (CCM)")
        self.assertEqual(pack["machines"][0]["plc"]["prefix"], "S1_")
        self.assertEqual(pack["machines"][0]["batch"], {"resetTags": ["Billet_Count"]})
        self.assertEqual(cm.summary(pack), {"confirmed": 1, "probable": 0, "unverified": 0})
        json.dumps(pack)

    def test_validate_pack_catches_the_basics(self):
        self.assertTrue(cm.validate_pack({"schema": "x"}))
        good = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "golden-pack.json")))
        self.assertEqual(cm.validate_pack(good), [])
        for mut, text in [(lambda p: p["machines"][0]["tags"][0].update(datatype="int128"), "datatype"),
                          (lambda p: p["machines"][0]["tags"][0].update(name="bad name"), "name"),
                          (lambda p: p["machines"][0]["tags"][1].update(name="Casting_Speed"), "twice"),
                          (lambda p: p["machines"][0]["plc"].update(protocol="x"), "protocol"),
                          (lambda p: p["machines"][0]["tags"][0].update(scale=0), "scale")]:
            p = json.loads(json.dumps(good)); mut(p)
            self.assertTrue(any(text in e for e in cm.validate_pack(p)), text)

    def test_golden_pack_confidences_match_the_rule(self):
        """The same file is checked by the dashboard's tests: both sides must agree on every tag."""
        good = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "golden-pack.json")))
        for t in good["machines"][0]["tags"]:
            self.assertEqual(cm.judge(t), t["confidence"], t["name"])


if __name__ == "__main__":
    unittest.main()


FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


class GxImport(unittest.TestCase):
    def setUp(self):
        self.r = cm.parse_gx_labels(open(os.path.join(FIXTURES, "gxworks3-labels.tsv"), encoding="utf-8").read())
        self.by = {t["name"]: t for t in self.r["tags"]}

    def test_types_addresses_and_word_order(self):
        t = self.by["Cooling_Act_Flow"]
        self.assertEqual((t["area"], t["number"], t["datatype"], t["byte_order"], t["words"]), ("D", 668, "float32", "CDAB", 2))
        self.assertEqual(self.by["INT_data"]["datatype"], "int16")
        self.assertEqual(self.by["Batch_Counter"]["datatype"], "uint16")
        self.assertEqual((self.by["Big_Total"]["datatype"], self.by["Big_Total"]["words"]), ("int32", 2))
        self.assertEqual(self.by["Section_Width_SCADA"]["device_class"], "VAR_GLOBAL_RETAIN")

    def test_what_cannot_be_read_is_reported_not_guessed(self):
        why = dict(self.r["skipped"])
        self.assertIn("bit", why["Run_Bit"]); self.assertIn("text", why["Batch_Name"]); self.assertIn("64-bit", why["Wide_Value"])
        self.assertEqual(len(self.r["tags"]), 18)

    def test_role_and_unit_are_suggestions_from_the_name(self):
        roles = {n: t["role"] for n, t in self.by.items()}
        self.assertEqual(roles["Process_SP"], "setpoint"); self.assertEqual(roles["Cooling_Man_SP"], "setpoint")
        self.assertEqual(roles["Recipe_SP_SCADA"], "setpoint")
        self.assertEqual(roles["Act_Length"], "counter"); self.assertEqual(roles["Insertion_Count"], "counter")
        self.assertEqual(roles["Motor_Overload_Alarm"], "alarm")
        self.assertEqual(roles["Cooling_Act_Flow"], "measurement")
        self.assertEqual((self.by["Cooling_Inlet_Temp"]["unit"], self.by["Pump_Drive_Act_Freq"]["unit"], self.by["Pump_Drive_Current"]["unit"]), ("C", "Hz", "A"))
        self.assertEqual(self.by["Cooling_Act_Flow"]["unit"], "", "flow units differ between plants: left for a person")

    def test_comma_separated_header_and_odd_lines(self):
        r = cm.parse_gx_labels("Label Name,Data Type,Class,Device\nSpeed,FLOAT [Single Precision],VAR_GLOBAL,D10\n,,,\nbad name,Word [Signed],VAR_GLOBAL,D11\nShort,Word [Signed]\nX1,Word [Signed],VAR_GLOBAL,Q9\n")
        self.assertEqual([t["name"] for t in r["tags"]], ["Speed"])
        self.assertEqual(len(r["skipped"]), 3)

    def test_regions_cover_only_what_is_needed(self):
        regs = cm.import_regions(self.r["tags"])
        self.assertEqual([(g.start, g.end) for g in regs], [(612, 1071), (3350, 3374)])
        self.assertEqual(len(cm.import_regions([{"area": "D", "number": 10, "words": 2}, {"area": "D", "number": 30, "words": 1}])), 1)


class ScaleHint(unittest.TestCase):
    def test_a_power_of_ten_ratio_is_suggested(self):
        self.assertEqual(cm.suggest_scale([(3.2, 32), (-1.5, -15)]), 0.1)
        self.assertEqual(cm.suggest_scale([(41, 4100), (42, 4200)]), 0.01)
        self.assertEqual(cm.suggest_scale([(500, 5), (700, 7)]), 100)

    def test_no_suggestion_when_the_ratio_is_not_constant_or_not_a_power_of_ten(self):
        self.assertIsNone(cm.suggest_scale([(3.2, 32), (1.5, 20)]))
        self.assertIsNone(cm.suggest_scale([(3, 7), (6, 14)]))
        self.assertIsNone(cm.suggest_scale([]))
        self.assertIsNone(cm.suggest_scale([(0, 5)]))


class Transport(unittest.TestCase):
    def test_mitsubishi_defaults_to_udp_and_the_pack_says_so(self):
        d = cm.derive({"plc_make": "mitsubishi"})
        self.assertEqual((d["transport"], d["port"]), ("udp", 5006))
        self.assertEqual(cm.derive({"plc_make": "mitsubishi", "slmp_transport": "tcp"})["transport"], "tcp")
        self.assertEqual(cm.derive({"plc_make": "siemens"})["transport"], "tcp")
        a = {"client": "acme", "machine_id": "M1", "plc_ip": "10.0.0.5", "plc_make": "mitsubishi", "local_ip": "192.168.0.2"}
        pack = cm.build_pack(a, [], "")
        self.assertEqual(pack["machines"][0]["plc"]["transport"], "udp")
        self.assertNotIn("local_ip", pack["questionnaire"], "the laptop's own address is not part of the pack")
        self.assertNotIn("plc_ip", pack["questionnaire"])


class NamedPointPacks(unittest.TestCase):
    """OPC UA and BACnet packs for the on-prem edge agent: the agent needs plc.endpoint (OPC UA) and the device IP (BACnet)."""
    BASE = {"machine_id": "acme_m1", "machine_type": "general"}

    def test_bacnet_is_a_plc_make(self):
        q = next(q for q in cm.QUESTIONS if q.key == "plc_make")
        self.assertIn("bacnet", [k for k, _ in q.choices])
        self.assertEqual(cm.derive(dict(self.BASE, plc_make="bacnet", plc_ip="127.0.0.2"))["protocol"], "bacnet")

    def test_opcua_pack_carries_the_endpoint_built_from_ip_and_port(self):
        tags, _ = cm.named_point_tags("opcua", [{"name": "Speed", "node_id": "ns=2;s=Line.Speed"}])
        pack = cm.build_pack(dict(self.BASE, plc_make="opcua", plc_ip="127.0.0.1"), tags)
        self.assertEqual(pack["machines"][0]["plc"]["endpoint"], "opc.tcp://127.0.0.1:4840")
        self.assertEqual(cm.validate_pack(pack), [])

    def test_a_typed_endpoint_wins(self):
        tags, _ = cm.named_point_tags("opcua", [{"name": "Speed", "node_id": "ns=2;s=Line.Speed"}])
        a = dict(self.BASE, plc_make="opcua", plc_ip="127.0.0.1", opcua_endpoint="opc.tcp://127.0.0.1:4840/server/")
        self.assertEqual(cm.build_pack(a, tags)["machines"][0]["plc"]["endpoint"], "opc.tcp://127.0.0.1:4840/server/")

    def test_an_opcua_pack_without_endpoint_is_refused(self):
        tags, _ = cm.named_point_tags("opcua", [{"name": "Speed", "node_id": "ns=2;s=Line.Speed"}])
        pack = cm.build_pack(dict(self.BASE, plc_make="opcua"), tags)
        self.assertTrue(any("endpoint" in e for e in cm.validate_pack(pack)))

    def test_bacnet_tags_are_object_type_and_instance(self):
        tags, skipped = cm.named_point_tags("bacnet_ip", [
            {"name": "AHU temp", "object_type": "analogInput", "object_instance": "1", "multiplier": 0.1},
            {"name": "Fan", "object_type": "binaryValue", "object_instance": "3"},
            {"name": "Bad", "object_type": "analogInput", "object_instance": "x"}])
        self.assertEqual([t["address"] for t in tags], ["analogInput:1", "binaryValue:3"])
        self.assertEqual(tags[0]["name"], "AHU_temp")
        self.assertEqual(tags[0]["scale"], 0.1)
        self.assertEqual(tags[1]["datatype"], "bool")
        self.assertEqual(skipped[0][0], "Bad")
        pack = cm.build_pack(dict(self.BASE, plc_make="bacnet", plc_ip="127.0.0.2"), tags)
        self.assertEqual(pack["machines"][0]["plc"]["port"], 47808)
        self.assertEqual(cm.validate_pack(pack), [])

    def test_tags_from_a_connection_are_unverified(self):
        tags, _ = cm.named_point_tags("opcua", [{"name": "Speed", "node_id": "ns=2;s=Line.Speed"}])
        self.assertEqual(tags[0]["confidence"], "unverified")
        self.assertEqual(tags[0]["evidence"], [])

    def test_role_guess_from_the_name(self):
        roles = {n: cm.named_point_tags("opcua", [{"name": n, "node_id": "ns=2;s=X"}])[0][0]["role"]
                 for n in ("Run", "Runtime_Hours", "Part_Count", "Temp")}
        self.assertEqual(roles, {"Run": "state", "Runtime_Hours": "measurement", "Part_Count": "counter", "Temp": "measurement"})

    def test_only_named_point_connections(self):
        with self.assertRaises(ValueError):
            cm.named_point_tags("modbus_tcp", [])
