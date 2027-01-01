"""Check sent data: made-up messages only, no network."""
import gc
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import send_check as sc  # noqa: E402

PACK = {"site": {"deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001"},
        "machines": [{"machine_id": "MC_1", "plc": {"prefix": ""}, "tags": [
            {"name": "kWh", "type": "instantaneous", "unit": "kWh"}, {"name": "Speed", "type": "instantaneous", "unit": "m/min", "min": 0, "max": 100},
            {"name": "Machine_Run", "type": "boolean"}, {"name": "Parts", "type": "cumulative"}]}]}


def msgs(n=20, **tags):
    """n messages, 30 s apart; each tag is a function of i."""
    return [sc.Message(None, "", {"deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001", "timestamp": 1_700_000_000 + 30 * i, "data": {k: f(i) for k, f in tags.items()}}) for i in range(n)]


GOOD = dict(Speed=lambda i: 50 + i % 3, Machine_Run=lambda i: i % 2, Parts=lambda i: i * 4)


def of(findings, tag):
    return [(f.level, f.text + " " + f.fix) for f in findings if f.tag == tag]


class Checks(unittest.TestCase):
    def setUp(self):
        self.want = sc.from_pack(PACK)

    def run_(self, messages, want="pack", **kw):
        return sc.check(messages, self.want if want == "pack" else want, now=1_700_010_000, **kw)

    def test_kwh_is_not_taken_for_kw(self):
        tag = {"type": "", "unit": "", "min": None, "max": None}
        found = self.run_(sc.parse('{"data": {"Total_kwh": 0}}'), {"ids": {}, "tags": {"Total_kW": tag, "Total_kWh": tag}})
        text = [f.text for f in found]
        self.assertIn('Sent as "Total_kwh", expected "Total_kWh". Only capitals, spaces or - _ differ.', text)
        self.assertEqual([f.tag for f in found if "never sent" in f.text], ["Total_kW"])

    def test_a_lone_error_word_is_wrong_and_a_recipe_is_not(self):
        for text, level in (("error", "wrong"), ("NaN", "wrong"), ("Recipe 7B", "ok")):
            found = self.run_(sc.parse(json.dumps({"data": {"X": text}})), None)
            self.assertEqual(found[0].level, level, text)

    def test_a_total_set_as_instantaneous_is_wrong(self):
        """The real case: kWh sent as inst, the receiver averaged it."""
        level, text = of(self.run_(msgs(kWh=lambda i: 1500 + i * 0.4, **GOOD)), "kWh")[0]
        self.assertEqual(level, "wrong")
        self.assertIn("averages", text)
        self.assertIn("cumulative", text)
        one = sc.parse('{"deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001", "data": {"kWh": 1500.2}}')
        self.assertEqual(of(self.run_(one), "kWh")[0][0], "wrong")                                  # the name alone is enough

    def test_it_says_check_when_it_can_be_right(self):
        want = {"ids": {}, "tags": {"Zone_Temp": {"type": "instantaneous"}}}
        level, text = of(self.run_(msgs(Zone_Temp=lambda i: 200 + i), want), "Zone_Temp")[0]
        self.assertEqual(level, "check")
        self.assertIn("heating up", text)
        few = of(self.run_(msgs(4, Zone_Temp=lambda i: 200 + i), want), "Zone_Temp")[0]
        self.assertEqual(few[0], "ok")
        self.assertIn("too few", few[1])

    def test_cumulative_and_delta(self):
        want = {"ids": {}, "tags": {"A": {"type": "cumulative"}, "B": {"type": "delta"}, "C": {"type": "delta"}, "D": {"type": "cumulative"}}}
        got = self.run_(msgs(30, A=lambda i: 50 + (i % 4) * 10, B=lambda i: 1000 + i, C=lambda i: -1 if i == 5 else i % 3, D=lambda i: (i % 20) * 5), want)
        self.assertIn("goes up and down", of(got, "A")[0][1])
        self.assertIn("running total", of(got, "B")[0][1])
        self.assertIn("never negative", of(got, "C")[0][1])
        self.assertEqual(of(got, "D")[0][0], "ok")                                                 # one reset to zero is normal

    def test_ids_must_be_exactly_equal(self):
        m = [sc.Message(None, "", {"deployment_id": "dp_acme_001", "gateway_id": "GW_ACME_001 ", "machine_id": "MC_2", "data": {"Speed": 1}})]
        got = self.run_(m)
        self.assertIn("only capitals", of(got, "deployment_id")[0][1])
        self.assertIn("a space", of(got, "gateway_id")[0][1])
        self.assertEqual(of(got, "machine_id")[0][0], "wrong")
        self.assertIn('expected "MC_1"', of(got, "machine_id")[0][1])
        self.assertEqual(of(self.run_(msgs(**GOOD)), "machine_id")[0][0], "check")                   # the standard format has none: not called wrong

    def test_names(self):
        got = self.run_(msgs(dkWh=lambda i: 0.4, speed=lambda i: 5, Extra=lambda i: 1, Machine_Run=lambda i: 1))
        self.assertIn('expected "kWh"', of(got, "dkWh")[0][1])
        self.assertIn('expected "Speed"', of(got, "speed")[0][1])
        self.assertIn("never sent", of(got, "Parts")[0][1])
        self.assertEqual(of(got, "Extra")[0][0], "check")

    def test_values(self):
        got = self.run_(msgs(Speed=lambda i: "error" if i == 3 else 50, Machine_Run=lambda i: 43011, Parts=lambda i: str(i), kWh=lambda i: None))
        self.assertIn("Text instead of a number", of(got, "Speed")[0][1])
        self.assertIn("0 or 1", of(got, "Machine_Run")[0][1])
        self.assertIn("sent as text", of(got, "Parts")[0][1])
        self.assertIn("Empty in 20 of 20", of(got, "kWh")[0][1])
        self.assertIn("Outside 0 to 100", of(self.run_(msgs(Speed=lambda i: 500)), "Speed")[0][1])

    def test_type_and_unit_inside_the_message(self):
        m = sc.parse('{"parameter": "Speed", "value": 5, "type": "cum", "unit": "m/s"}')
        text = " ".join(t for _l, t in of(self.run_(m), "Speed"))
        self.assertIn("Sent as cumulative, expected instantaneous", text)
        self.assertIn('"m/s" sent, "m/min" expected', text)
        self.assertEqual(sc.values_of(sc.parse('{"data": {"T": {"value": 3, "mode": "inst", "unit": "C"}}}')[0]), {"T": (3, "instantaneous", "C")})
        self.assertEqual([list(sc.values_of(m)) for m in sc.parse('{"gateway_id": "g", "data": [{"tag": "A", "value": 1}, {"tag": "B", "value": 2}]}')], [["A"], ["B"]])

    def test_time(self):
        now = 1_700_000_000
        live = [sc.Message(now + i, "", {"timestamp": now + i + 19800, "data": {"Speed": 5}}) for i in range(3)]
        text = of(sc.check(live, None, now=now + 5), "time")[0][1]
        self.assertIn("5 h 30 min ahead", text)
        self.assertIn("time zone", text)
        gap = msgs(**GOOD)
        gap[10:] = [m._replace(body={**m.body, "timestamp": m.body["timestamp"] + 4000}) for m in gap[10:]]
        self.assertIn("1 gaps", of(self.run_(gap), "time")[0][1])
        self.assertEqual(of(self.run_(msgs(**GOOD)), "time"), [])
        self.assertEqual(of(self.run_(list(reversed(msgs(**GOOD)))), "Parts")[0][0], "ok")             # an export with the newest first is put in order

    def test_against_the_plc(self):
        got = self.run_(msgs(**GOOD), plc={"Speed": 510, "Machine_Run": 1, "Parts": 90})
        self.assertIn("10 times different", of(got, "Speed")[0][1])
        self.assertEqual(of(got, "Parts")[0][0], "check")

    def test_good_data_is_only_fine(self):
        want = {"ids": self.want["ids"], "tags": {k: v for k, v in self.want["tags"].items() if k != "kWh"}}
        got = [f for f in self.run_(msgs(**GOOD), want) if f.tag != "machine_id"]
        self.assertEqual({f.level for f in got}, {"ok"}, got)
        self.assertIn("20 messages: 0 wrong", sc.summary(got, msgs(**GOOD), want))
        self.assertIn("Nothing to compare", sc.summary([], [], None))


class Reading(unittest.TestCase):
    def test_every_way_it_arrives(self):
        body = '{"data": {"A": 1}}'
        for text, n in ((body, 1), (f"[{body}, {body}]", 2), (f"{body}\n{body}\n", 2), ("POST /hook HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n\r\n" + body, 1), ("Content-Type: application/json\n\n" + body, 1),
                        (json.dumps({"topic": "a/b", "payload": body}), 1), (json.dumps({"payload": {"data": {"A": 1}}}), 1), (json.dumps({"headers": {}, "body": body}), 1)):
            got = sc.parse(text)
            self.assertEqual((len(got), sc.values_of(got[0])), (n, {"A": (1, "", "")}), text)

    def test_broken_json_names_the_line(self):
        for text, line in (('{\n "data": {\n  "A": 1,\n  "B": \n }\n}', 5), ('{"a": 1}\n{"a": \n{"a": 2}', 2), ("Host: x\n\n{\n 'a': 1}", 4), ("", 1), ("5", 1)):
            with self.assertRaises(sc.BadJson) as cm:
                sc.parse(text)
            self.assertEqual(cm.exception.line, line, text)

    def test_files_and_lists(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "log.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("time,kWh,State\n" + "".join(f"2026-01-01 10:{i:02d}:00,{100 + i},RUN\n" for i in range(15)))
        messages, text = sc.load(path)
        self.assertEqual((len(messages), sc.values_of(messages[0])["kWh"][0]), (15, 100.0))
        self.assertIn("cumulative", of(sc.check(messages), "kWh")[0][1])
        want = sc.from_list("Parameter Name;Calculation Type;Unit;Machine ID\nkWh;Cumulative;kWh;MC_1\nState;string;;MC_1\n")
        self.assertEqual((want["tags"]["kWh"]["type"], want["tags"]["State"]["type"], want["ids"]["machine_id"]), ("cumulative", "string", ["MC_1"]))
        self.assertEqual(of(sc.check(messages, want), "State")[0][0], "ok")
        with self.assertRaises(ValueError):
            sc.from_list("a,b\n1,2")
        with open(os.path.join(folder, "p.json"), "w", encoding="utf-8") as f:
            json.dump(PACK, f)
        self.assertEqual(sc.load_expected(f.name)["tags"]["Speed"]["max"], 100)


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self._saved_root = tk._default_root
        tk._default_root = None
        self.addCleanup(setattr, tk, "_default_root", self._saved_root)                # other tests in the same process still use theirs
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.s = self.app.screens["send_check"]
        self.app.show_screen("send_check")

    def tearDown(self):
        self.app.destroy()
        gc.collect()

    def wait(self):
        end = time.time() + 8
        self.app.update()
        while time.time() < end and self.s.busy:
            self.app.update()
            time.sleep(0.02)
        self.assertFalse(self.s.busy)

    def rows(self):
        return [self.s.table.item(i, "values") for i in self.s.table.get_children()]

    def test_paste_check_click_and_copy(self):
        s = self.s
        s.set_expected(sc.from_pack(PACK), "demo")
        s.text.insert("1.0", '{\n "deployment_id": "DP_ACME_001",\n "data": {"kWh": 1500.5}\n}')
        s.check()
        self.wait()
        self.assertEqual(s.last[0].body["data"], {"kWh": 1500.5})              # what the AI connector may ask about
        row = next(i for i, r in enumerate(self.rows()) if r[1] == "kWh")
        self.assertEqual(self.rows()[row][0], "Wrong")
        s.table.selection_set(str(row))
        self.app.update()
        self.assertIn("averages", s.fix.cget("text"))
        self.assertTrue(s.text.tag_ranges("here"))
        s.copy()
        self.assertIn("WRONG", self.app.clipboard_get())
        s.text.delete("1.0", "end")
        s.text.insert("1.0", '{\n "a": \n}')
        self.app.update()
        self.assertIsNone(s.last)
        s.check()
        self.assertEqual(str(s.text.tag_ranges("bad")[0]), "3.0")
        self.assertIn("Line 3", s.status.cget("text"))
        self.assertEqual(self.rows(), [])

    def test_messages_from_the_mqtt_viewer(self):
        import lab_mqtt_view
        win = self.s.listen()
        win.messages = [(str(i), time.time(), "plant/a", json.dumps({"data": {"Energy_kWh": 10 + i}}).encode(), 0, False) for i in range(12)] + [("x", 1.0, "plant/b", b"\xff\x00", 0, False)]
        button = [w for f in win.win.winfo_children() for w in f.winfo_children() if w.winfo_class() == "TButton" and w.cget("text") == "Check these messages"]
        button[0].invoke()
        self.wait()
        self.assertIn("12 messages", self.s.status.cget("text"))
        self.assertIn("1 without JSON", self.s.status.cget("text"))
        self.assertEqual(self.rows()[0][1], "Energy_kWh")
        win.close()
        plain = lab_mqtt_view.MqttViewer(self.app)
        self.assertFalse([w for f in plain.win.winfo_children() for w in f.winfo_children() if w.winfo_class() == "TButton" and w.cget("text") == "Check these messages"])
        plain.close()

    def test_no_job_yet_and_a_bad_file(self):
        self.s.use_job()
        self.assertTrue(self.s.status.cget("text") or self.s.expected)
        path = os.path.join(tempfile.mkdtemp(), "x.json")
        with open(path, "w") as f:
            f.write("{")
        self.s.open(path)
        self.wait()
        self.assertIn("x.json", self.s.status.cget("text"))
        self.s.open_expected(path)
        self.assertIn("x.json", self.s.status.cget("text"))


if __name__ == "__main__":
    unittest.main()
