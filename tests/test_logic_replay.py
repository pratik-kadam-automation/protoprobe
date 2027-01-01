"""A flow's logic over an old log, and the result against a logbook. Made-up flow, log and book. Node.js runs the logic (skipped where it is not installed)."""
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import console  # noqa: E402
import help_content  # noqa: E402
import log_data as ld  # noqa: E402
import logbook as lb  # noqa: E402
import logic_replay as lr  # noqa: E402

NODE = shutil.which("node")
T0 = time.mktime((2026, 3, 2, 0, 0, 0, 0, 0, -1))
CONFIG = "flow.set('cfg', {start_kw: 500, topic: 'x'}); return null;"
CALC = """
var c = flow.get('cfg'), tags = flow.get('tags') || {}, tk = flow.get('tick') || 0;
if (msg.topic !== '__tick__') { tags[msg.topic] = {v: Number(msg.payload), tk: tk}; flow.set('tags', tags); return null; }
flow.set('tick', ++tk);
function get(n) { var t = tags[n]; return t && tk - t.tk <= 10 ? t.v : null; }
var a = get('L1_M1_kW'); if (a === null) return null;
var b = get('L1_M2_kW'); if (b === null) return null;
var S = flow.get('S') || {run: 0, n: 0}; flow.set('S', S);
var run = a + b >= c.start_kw ? 1 : 0;
if (S.run && !run) S.n++;
S.run = run;
if (tk % 30) return null;
return [{topic: c.topic, _n: S.n, payload: {gateway_id: 'g', data: {L1_kW: a + b + tk / 30 % 3, L1_Run: run, L1_Bn: S.n, L1_Hour: new Date().getHours()}}}, null];
"""
GATE = "if (msg.topic === '__ctl__') { flow.set('on', msg.payload === 'on'); return null; } if (!flow.get('on')) return null; var S = flow.get('S'); S.n -= msg._n; delete msg._n; return msg;"


def flow(calc=CALC, config=CONFIG):
    return [{"id": "t", "type": "tab"}, {"id": "i", "type": "inject", "z": "t", "repeat": "1", "topic": "", "props": [{"p": "payload"}, {"p": "topic", "v": "__tick__"}], "wires": [["calc"]]},
            {"id": "cfg", "type": "function", "z": "t", "name": "CONFIG (edit me)", "func": config, "wires": [[]]}, {"id": "calc", "type": "function", "z": "t", "name": "CALC", "func": calc, "wires": [["gate", "dbg"], []]},
            {"id": "gate", "type": "function", "z": "t", "name": "GATE", "func": GATE, "wires": [["mq"]]}, {"id": "mq", "type": "mqtt out", "z": "t", "wires": []}]


def batches(n=6, skip=()):
    """[(start, end)]: on for 40 minutes every hour."""
    return [(T0 + 600 + 3600 * i, T0 + 3000 + 3600 * i) for i in range(n) if i not in skip]


def log(n=6):
    out = {}
    for name, share in (("L1 kw_m1", 400), ("L1 kw_m2", 300)):
        s = out[name] = ld.Signal(name)
        for t in range(int(T0), int(T0 + 3600 * n + 600), 10):
            s.t.append(float(t))
            s.v.append(share if any(a <= t < b for a, b in batches(n)) else 0)
        s.finish()
    return out


def entries(pairs):
    return [lb.Entry(a + 60, b - 60, {}, "") for a, b in pairs]


class Parts(unittest.TestCase):
    def test_nodes_are_found_by_their_wires(self):
        got = lr.parts_of(flow())
        self.assertEqual((got["config"], got["calc"], got["tick"]), (["cfg"], [{"id": "calc", "gate": ["gate"]}], 1.0))
        for bad in ({}, [], [1], flow()[:1], [n for n in flow() if n["id"] != "cfg"]):
            with self.assertRaises(lr.ReplayError):
                lr.parts_of(bad)

    def test_points_are_matched_only_by_the_same_words(self):
        got = lr.match_points(["L1_M1_kW", "L1.Speed", "L1_Temp", "L1.Count"], ["L1 kw_m1", "L1 kw_m2", "L1 Speed", "L2 Temp", "L1 Count_in"])
        self.assertEqual(got, ({"L1_M1_kW": "L1 kw_m1", "L1.Speed": "L1 Speed", "L1.Count": "L1 Count_in"}, ["L1_Temp"]))
        self.assertEqual(lr.match_points(["A"], ["b"], {"A": "b"}), ({"A": "b"}, []))
        with self.assertRaises(lr.ReplayError):
            lr.match_points(["A"], ["b"], {"A": "c"})

    def test_what_an_output_says_about_batches(self):
        def sig(values):
            s = ld.Signal("x")
            s.t, s.v = [30.0 * i for i in range(len(values))], values
            return s.finish()
        self.assertEqual(lr.events_of(sig([1, 1, 0, 1, 1, 1, 0, 0, 1, 1])), ("run", [(90.0, 180.0), (240.0, None)]))         # on at the beginning: start not known
        pulse = [0] * 100
        pulse[40], pulse[70] = 1, 2
        self.assertEqual(lr.events_of(sig(pulse)), ("done", [(None, 1200.0), (None, 2100.0), (None, 2100.0)]))
        self.assertEqual(lr.events_of(sig([5] * 50 + [6] * 50))[0], "run")
        self.assertEqual(lr.events_of(sig([5] * 50 + [6] * 50 + [7] * 50))[0], "done")
        self.assertEqual(lr.events_of(sig([i % 7 for i in range(100)]))[0], "")

    def replay(self, runs):
        s = ld.Signal("Run")
        s.t = [T0 + 30.0 * i for i in range(740)]
        s.v = [1 if any(a <= t < b for a, b in runs) else 0 for t in s.t]
        return lr.Replay({"Run": s.finish()}, {}, [s], s.t[0], s.t[-1], 0, [])

    def test_found_missed_extra_and_not_covered(self):
        rep = self.replay(batches(6, skip=(2,)))
        got = lr.compare(rep, entries(batches(8, skip=(4,))))[0]                                                               # two entries lie after the end of the log
        self.assertEqual((len(got.rows), sum(r[1] is None for r in got.rows), len(got.extra), got.outside), (5, 1, 1, 2))
        text = "\n".join(str(r) for r in lr.table_rows(got))
        self.assertIn("MISSED", text)
        self.assertIn("EXTRA", text)
        self.assertIn("4 of 5 found, 1 missed, 1 extra", lr.summary(got))
        self.assertEqual(lr.compare(rep, entries(batches(8))[6:]), [])


@unittest.skipUnless(NODE, "Node.js is not installed")
class Run(unittest.TestCase):
    def test_the_logic_follows_the_time_of_the_log(self):
        rep = lr.run(flow(), log(), NODE)
        self.assertEqual(rep.points, {"L1_M1_kW": "L1 kw_m1", "L1_M2_kW": "L1 kw_m2"})
        self.assertEqual(lr.events_of(rep.signals["L1_Bn"])[0], "done")
        self.assertEqual(sum(rep.signals["L1_Bn"].v), 6)                                                                      # GATE clears the count once it is sent
        hour = rep.signals["L1_Hour"]
        self.assertEqual((hour.v[0], hour.v[-1]), (0, 6))                                                                     # new Date() is the log's time, not now
        best = lr.compare(rep, entries(batches()))[0]
        self.assertIn("6 of 6 found, 0 missed, 0 extra", lr.summary(best))

    def test_a_gap_in_the_log_is_no_reading(self):
        signals = log(2)
        for s in signals.values():
            cut = [i for i, t in enumerate(s.t) if not T0 + 3600 <= t < T0 + 5400]
            s.t, s.v = [s.t[i] for i in cut], [s.v[i] for i in cut]
            s.finish()
        kw = lr.run(flow(), signals, NODE).signals["L1_kW"]
        self.assertFalse([t for t in kw.t if T0 + 3700 < t < T0 + 5400])

    def test_what_goes_wrong_is_said_in_words(self):
        for nodes, words in ((flow("return x +;"), 'node "CALC"'), (flow("setTimeout(function () {}, 5); return null;"), "setTimeout"), (flow("require('fs'); return null;"), "require"),
                             (flow(CALC.replace("L1_M2", "L1_M9")), "L1_M9_kW="), (flow("flow.get('tags'); return null;"), "reads nothing")):
            with self.assertRaises(lr.ReplayError) as cm:
                lr.run(nodes, log(1), NODE)
            self.assertIn(words, str(cm.exception))
        with self.assertRaises(lr.ReplayError) as cm:
            lr.run(flow("while (true) {}"), log(1), NODE, stopped=lambda: True)
        self.assertEqual(str(cm.exception), "stopped")
        with self.assertRaises(lr.ReplayError):
            lr.run(flow(), log(1), "")

    def test_it_cannot_touch_files(self):
        escape = "var p = this.constructor.constructor('return process')(); p.getBuiltinModule('fs').readFileSync(%s); return null;" % json.dumps(os.path.abspath(__file__))
        with self.assertRaises(lr.ReplayError):
            lr.run(flow(escape), log(1), NODE)

    def test_the_commands(self):
        folder = tempfile.mkdtemp()
        flow_file, log_file, book_file = (os.path.join(folder, n) for n in ("my flow.json", "day 1.csv", "book.csv"))
        with open(flow_file, "w") as f:
            json.dump(flow(), f)
        with open(log_file, "w") as f:
            f.write("line,time,kw_m1,kw_m2\n")
            a, b = log().values()
            f.writelines(f"L1,{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))},{x},{y}\n" for t, x, y in zip(a.t, a.v, b.v))
        with open(book_file, "w") as f:
            f.write("line,on,off\n" + "".join(f"{m},{time.strftime('%H:%M', time.localtime(s))},{time.strftime('%H:%M', time.localtime(e))}\n" for m in ("L1", "L2") for s, e in batches()))
        host = console.Host("1", dict, None, None, None, None, None, None, None, lambda *a: ("no written answer", ""), lambda: list(help_content.SCREENS))
        host.node = lambda: NODE

        def run(line):
            out = []
            return console.run(line, host, out.append), "\n".join(out)
        self.assertIn("First run the logic", run("compare with logbook")[1])
        for said in ("replay", "test on log", "run the flow on old logs", "test my logic against gateway log"):
            self.assertEqual(run(said)[0], "choose:replay", said)
        act, text = run(f'replay "{flow_file}" "{log_file}"')
        self.assertEqual(act, "replayed", text)
        self.assertIn("6 batches counted", text)
        self.assertEqual(run("compare with the logbook")[0], "choose:logbook")
        text = run(f'logbook "{book_file}"')[1]
        self.assertIn("Logbook of L1", text)
        self.assertIn("6 of 6 found", text)
        self.assertIn("Which one?", run(f'logbook "{book_file}" L9')[1])
        with open(flow_file, "w") as f:
            json.dump(flow(config=CONFIG.replace("500", "5000")), f)                          # a limit that is never reached
        text = run("replay again")[1]                                                            # the same signal as before, also when it shows nothing now
        self.assertIn("no batch of the logbook found any more", text)
        self.assertIn("Before: L1_", text)
        with open(flow_file, "w") as f:
            json.dump(flow(), f)
        act, text = run("run it again")
        self.assertEqual(act, "replayed")
        self.assertIn("6 of 6 found", text)
        for question in ("how to compare with logbook", "what is replay", "how do I test on log"):
            self.assertNotIn(run(question)[0], ("choose:replay", "choose:logbook"), question)


class Screen(unittest.TestCase):
    def test_the_result_goes_to_the_log_lab(self):
        import tkinter as tk
        import protoprobe as pp
        saved = tk._default_root
        tk._default_root = None
        self.addCleanup(setattr, tk, "_default_root", saved)                # other tests in the same process still use theirs
        try:
            app = pp.App()
        except tk.TclError as exc:
            tk._default_root = saved
            self.skipTest(f"no display: {exc}")
        try:
            lab, c = app.screens["log_lab"], app.screens["console"]
            self.assertTrue(callable(c.host.node))
            c.host.replayed = types.SimpleNamespace(signals=log(1))
            c.busy = True
            c._q.put(("done", "replayed"))
            c._pump()
            self.assertIn("Replay L1 kw_m1", lab.signals)
            self.assertEqual(c.next, "open:log_lab")
            lab.add_replay({})
            self.assertEqual(lab.signals, {})
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
