"""Log lab: reading logs, gaps, the closest reading, drawing without losing a spike, zoom, points, marks, scatter, live. Made-up logs only."""
import csv
import gc
import json
import os
import sys
import tempfile
import time
import types
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import log_data as ld  # noqa: E402

T0 = ld.moment("2026-01-05 10:00:00")


def write(text, name="log.csv"):
    path = os.path.join(tempfile.mkdtemp(), name)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return path


def stamp(s):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(T0 + s))


def signal(values, step=10, name="a"):
    s = ld.Signal(name)
    for i, v in enumerate(values):
        (s.missing.append(T0 + i * step) if v is None else (s.t.append(T0 + i * step), s.v.append(v)))
    return s.finish()


class Reading(unittest.TestCase):
    def load(self, *paths):
        out = {}
        self.notes = [ld.load(p, out) for p in paths]
        return out

    def test_time_forms(self):
        for text in ("2026-01-05 10:00:00", "05-01-2026 10:00:00", "05/01/2026 10:00", "Jan 05, 2026, 10:00:00 AM", "05/01/2026, 10:00:00 AM", int(T0), str(int(T0 * 1000))):
            self.assertEqual(ld.moment(text), T0, text)
        for text in ("", "abc", "12", 1829345051000000, "2026-01-05", True, None):
            self.assertIsNone(ld.moment(text), text)

    def test_csv_groups_missing_cells_and_words(self):
        s = self.load(write("machine,time,tk,kW,run\n" + "".join(f"{m},{stamp(i * 10)},{i},{'' if i == 2 else i + 5},{'true' if i else 'false'}\n" for i in range(5) for m in ("M1", "M2"))))
        self.assertEqual(sorted(s), ["M1 kW", "M1 run", "M2 kW", "M2 run"])                # tk is a clock, not a signal
        self.assertEqual(s["M1 kW"].v, [5, 6, 8, 9])
        self.assertEqual(s["M1 kW"].gaps, {2})
        self.assertEqual(s["M1 run"].v[:2], [0, 1])

    def test_csv_without_a_heading_and_with_semicolons(self):
        s = self.load(write("".join(f"{stamp(i)};{i};7.5\n" for i in range(4))))
        self.assertEqual(s["column 2"].v, [0, 1, 2, 3])

    def test_gateway_json_uses_timestamp_and_never_ttl(self):
        rows = [{"ttl": int(T0) + 9_000_000, "gateway_id": "g", "data": {"kW": i, "state": "x"}, "timestamp": time.strftime("%b %d, %Y, %I:%M:%S %p", time.localtime(T0 + i))} for i in range(3)]
        s = self.load(write(json.dumps(rows), "a.json"))
        self.assertEqual((list(s), s["kW"].t[0]), (["kW"], T0))
        s = self.load(write("\n".join(json.dumps({"ts": int(T0) + i, "kW": i}) for i in range(3)), "a.jsonl"))
        self.assertEqual(s["kW"].v, [0, 1, 2])

    def test_the_same_day_twice_is_not_doubled_and_days_join_in_order(self):
        one = write("time,a\n" + "".join(f"{stamp(i * 10)},{i}\n" for i in range(5)))
        two = write("time,a\n" + "".join(f"{stamp(-50 + i * 10)},{9}\n" for i in range(5)))
        s = self.load(one, one, two)["a"]
        self.assertEqual(len(s.t), 10)
        self.assertEqual(s.t, sorted(s.t))

    def test_not_a_log_is_said(self):
        for text, name in (("a,b\n1,2\n", "x.csv"), ('[{"id": "1", "type": "tab"}]', "flow.json"), ("", "e.csv"), ("{bad", "b.json")):
            with self.assertRaises(ValueError, msg=name):
                ld.load(write(text, name), {})


class Signals(unittest.TestCase):
    def test_nearest_knows_a_gap(self):
        s = signal([1, 2, 3] + [None] * 20 + [4, 5])
        self.assertEqual(s.nearest(T0 + 11), 1)
        self.assertIsNone(s.nearest(T0 + 120))
        self.assertIsNone(s.nearest(T0 - 500))

    def test_a_spike_is_never_lost_and_a_gap_is_never_bridged(self):
        values = [10.0] * 20000
        values[12345] = 999.0
        values[15000:15100] = [None] * 100
        s = signal(values, 1)
        lines = ld.columns(s, s.t[0], s.t[-1], 300)
        self.assertEqual(len(lines), 2)
        self.assertEqual(max(v for l in lines for _t, v in l), 999.0)
        self.assertLess(sum(map(len, lines)), 1400)
        self.assertEqual(len(ld.columns(s, s.t[100], s.t[120], 300)[0]), 23)              # zoomed in: every reading

    def test_auto_draw_skips_flat_and_copies(self):
        wave = [(i % 20) * 1.0 for i in range(400)]
        s = {"flat": signal([5] * 400), "wave": signal(wave), "copy": signal([2 * v for v in wave]), "count": signal(list(range(400)))}
        got = ld.best(s)
        self.assertNotIn("flat", got)
        self.assertEqual(len({"wave", "copy"} & set(got)), 1)
        self.assertIn(got[0], ("wave", "copy"))

    def test_pairs_need_the_same_moment(self):
        a, b = signal([1, 2, 3, 4]), signal([10, None, None, 40])
        self.assertEqual([(x, y) for _t, x, y in ld.pairs(a, b, T0, T0 + 100)][0], (1, 10))
        far = ld.Signal("far")
        far.t, far.v = [T0 + 9999], [1.0]
        self.assertEqual(ld.pairs(a, far.finish(), T0, T0 + 100), [])

    def test_live_keeps_gaps(self):
        s = ld.Signal("x")
        for i, v in enumerate([1, 2, None, 3, 4]):
            s.add_live(T0 + i, v)
        s.add_live(T0 + 100, 5)
        self.assertEqual((s.v, s.gaps), ([1, 2, 3, 4, 5], {2, 4}))

    def test_batch_starts_from_a_counter_a_step_and_a_switch(self):
        kwh = signal([x for _ in range(4) for x in range(0, 100, 5)])
        self.assertEqual(ld.starts(kwh), ([T0 + 10 * i for i in (20, 40, 60)], "starts again from zero"))
        self.assertEqual(ld.starts(signal([0] * 30 + [1] * 30 + [2] * 30)), ([T0 + 300, T0 + 600], "steps up"))
        self.assertEqual(ld.starts(signal([0, 0, 1, 1, 0, 1, 0])), ([T0 + 20, T0 + 50], "switches on"))
        for values in ([5] * 50, [1, 9, 2, 8, 3, 7] * 10, [1, 2]):
            self.assertEqual(ld.starts(signal(values)), ([], ""))

    def test_batches_end_before_the_next_and_the_odd_one_is_found(self):
        runs = [range(0, 200, 5)] * 3 + [[0] * 20 + list(range(0, 100, 5))] + [range(0, 200, 5)] * 3
        s = signal([x + 1 for r in runs for x in r])
        parts = ld.spans(s, [T0 + 400 * k for k in range(7)])
        self.assertEqual([p[2] for p in parts], [True] * 6 + [False])
        self.assertEqual(ld.typical(s, parts)[1], 3)
        self.assertEqual(ld.at(s, parts[0][1] - 1, parts[0]), 196)                            # not the 1 of the next batch
        self.assertEqual(max(t for line in ld.columns(s, *parts[0][:2], 300, parts[0]) for t, _v in line), T0 + 390)
        self.assertEqual(ld.typical(s, parts[:3]), ([], None))                                # too few to call one odd
        same = signal([x for _ in range(6) for x in range(0, 200, 5)])
        self.assertIsNone(ld.typical(same, ld.spans(same, [T0 + 400 * k for k in range(6)]))[1])

    def test_crossings_never_count_a_gap(self):
        s = signal([1, 9, 9, 1, 9, None, 1, 1, 9, 9])
        self.assertEqual(ld.crossings(s, 5), [(T0 + 10, T0 + 30, 9, "back"), (T0 + 40, T0 + 40, 9, "gap"), (T0 + 80, T0 + 90, 9, "end")])
        self.assertEqual([c[3] for c in ld.crossings(s, 5, above=False)], ["back", "back", "back"])
        self.assertEqual(ld.crossings(s, 9), [])                                              # on the limit is not beyond it

    def test_words(self):
        self.assertEqual([ld.length(x) for x in (12, 200, 7500, 90000)], ["12 s", "3 min 20 s", "2 h 05 min", "1 d 1 h"])
        marks, step = ld.ticks(T0, T0 + 3600)
        self.assertEqual((step, marks[0]), (600, T0))


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.app.geometry("1200x720")
        self.app.show_screen("log_lab")
        self.s = self.app.screens["log_lab"]
        self.pump(lambda: self.s.chart.winfo_width() > 300)

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        import tkinter
        tkinter._default_root = self._saved_root

    def pump(self, until, seconds=8):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until())

    def open(self):
        self.path = write("time,kW,temp\n" + "".join(f"{stamp(i * 10)},{i % 30},{100 + i % 7}\n" for i in range(600)))
        self.s.open([self.path])
        self.pump(lambda: not self.s._busy)
        self.app.update()

    def event(self, x, y=100, delta=0):
        return types.SimpleNamespace(x=x, y=y, delta=delta, x_root=0, y_root=0)

    def test_open_hover_zoom_back_points_and_marks(self):
        self.open()
        c = self.s.chart
        self.assertEqual({x.name for x in c.signals}, {"kW", "temp"})
        whole = (c.start, c.end)
        x = c.x_of(T0 + 3000)
        c._hover(self.event(x))
        texts = [c.itemcget(i, "text") for i in c.find_withtag("hover") if c.type(i) == "text"]
        self.assertEqual(len(texts), 3)                                       # the time and one value per lane
        self.assertIn(ld.show(c.reading(T0 + 3000)["kW"]), texts)
        c._wheel(self.event(x, delta=120))
        self.assertLess(c.end - c.start, whole[1] - whole[0])
        self.assertAlmostEqual(c.t_of(x), T0 + 3000, delta=1)                # the moment under the mouse stays there
        c._press(self.event(c.x_of(T0 + 2900)))
        c._move(self.event(c.x_of(T0 + 3100)))
        c._release(self.event(c.x_of(T0 + 3100)))
        self.assertAlmostEqual(c.end - c.start, 200, delta=3)
        c.back()
        c.back()
        self.assertEqual((c.start, c.end), whole)
        for t in (T0 + 1000, T0 + 1200):
            c._press(self.event(c.x_of(t)))
            c._release(self.event(c.x_of(t)))
        self.assertEqual(len(c.points), 2)
        self.assertIn("3 min 20 s", self.s.info.cget("text"))
        c.mark(T0 + 1000, "tap")
        self.assertEqual(str(self.s.save_menu.entrycget("Marks...", "state")), "normal")
        if sys.platform.startswith("win"):
            shot = os.path.join(tempfile.mkdtemp(), "c.png")
            self.s.save_picture(shot)
            with open(shot, "rb") as f:
                head = f.read(24)
            self.assertEqual((head[:8], int.from_bytes(head[16:20], "big")), (b"\x89PNG\r\n\x1a\n", max(c.winfo_width(), self.s.info.winfo_width())))
            self.assertEqual(int.from_bytes(head[20:24], "big"), c.winfo_height() + self.s.info.winfo_height())
        out = os.path.join(tempfile.mkdtemp(), "m.csv")
        self.s.save_marks(out)
        with open(out, encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][:2], [stamp(1000), "tap"])
        self.assertEqual(len(rows[1]), 4)

    def test_scatter_choice_shows_on_the_chart(self):
        self.open()
        s = self.s
        s.with_scatter.set(True)
        s.toggle_scatter()
        self.pump(lambda: s.scatter.winfo_width() > 100 and s.scatter.data and s.scatter.shown)
        self.assertEqual(len(s.scatter.data), 600)
        s.scatter._press(self.event(1, 1))
        s.scatter._release(self.event(s.scatter.winfo_width(), s.scatter.winfo_height()))
        self.assertEqual(len(s.chart.chosen), 600)
        p = s.scatter.shown[10]
        s.scatter._press(self.event(p[0], p[1]))
        s.scatter._release(self.event(p[0], p[1]))
        self.assertLessEqual(s.chart.end - s.chart.start, 601)

    def test_batches_and_limits_panels(self):
        self.open()                                                            # kW: 0 to 29 again and again, a batch of 300 s
        self.s.with_scatter.set(True)
        self.s.toggle_scatter()
        self.s.with_batches.set(True)
        self.s.toggle_batches()
        self.assertFalse(self.s.with_scatter.get())
        self.s.batch_signal.set("kW")
        self.s.batch_start.set("kW")
        self.s.draw_batches()
        self.app.update()
        o = self.s.overlay
        self.assertEqual(len(o.parts), 19)
        self.assertIn("None is far", self.s.batch_note.cget("text"))
        box, size, low, high = o._scale
        o._hover(self.event(box[0] + 100 / size * (box[2] - box[0]), box[3] - 10 / (high - low) * (box[3] - box[1])))
        self.assertIn("10", " ".join(o.itemcget(i, "text") for i in o.find_withtag("hover") if o.type(i) == "text"))
        o.on_go(*o.parts[2][:2])
        self.assertLess(self.s.chart.end - self.s.chart.start, 500)
        self.s.chart.mark(T0 + 1000)
        self.s.chart.mark(T0 + 2000)
        self.s.batch_start.set("my marks")
        self.s.draw_batches()
        self.assertEqual(len(o.parts), 2)
        self.s.with_limits.set(True)
        self.s.toggle_limits()
        self.assertFalse(self.s.with_batches.get())
        self.s.limit_signal.set("kW")
        self.s.limit_value.set("abc")
        self.s.set_limit()
        self.assertEqual((self.s.limit_note.cget("text"), self.s.chart.bounds), ("Type a number.", {}))
        self.s.limit_value.set("19.5")
        self.s.set_limit()
        self.assertEqual(len(self.s.limit_list.get_children()), 20)
        self.assertEqual(self.s.limit_list.item("0", "values")[1], "1 min 40 s")
        self.s.limit_list.selection_set("3")
        self.app.update()
        self.assertTrue(self.s.chart.start < T0 + 1100 < self.s.chart.end)
        self.s.remove_limit()
        self.assertEqual((self.s.chart.bounds, self.s.chart.over), ({}, {}))
        self.s.limit_value.set("500")
        self.s.set_limit()
        self.assertEqual(self.s.limit_note.cget("text"), "Never above 500.")
        self.s.clear()
        self.assertEqual(self.s.chart.bounds, {})

    def test_live_values_arrive_and_a_bad_file_is_said(self):
        s = self.s
        s.from_plc.set(True)
        s.live_changed()
        for i in range(5):
            s.feed("press", ["Speed", "Count"], {"Speed": i}, T0 + i)
        self.pump(lambda: bool(s.chart.signals))
        self.assertEqual([x.name for x in s.chart.signals], ["press Speed"])     # Count never gave a value: no line for it
        s.open([write("a,b\n1,2\n")])
        self.pump(lambda: not s._busy)
        self.assertFalse(s.live)
        self.assertIn("not read", s.status.cget("text"))

    def test_node_red_and_plc_values_on_one_chart(self):
        import json
        import lab_broker
        import lab_mqtt_view
        import socket
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        broker, s = lab_broker.LabBroker(port), self.s
        broker.start()
        self.addCleanup(broker.stop)
        s.broker_port = port
        s.from_plc.set(True)
        s.from_nodered.set(True)
        s.live_changed()
        self.pump(lambda: "waiting for the first message" in s.status.cget("text"))
        import paho.mqtt.client as mqtt
        api = getattr(mqtt, "CallbackAPIVersion", None)
        sender = mqtt.Client(api.VERSION2, client_id="t") if api else mqtt.Client(client_id="t")
        sender.connect("127.0.0.1", port)
        sender.loop_start()
        self.addCleanup(sender.loop_stop)
        s.feed("plc", ["Speed"], {"Speed": 10})
        sender.publish("protoprobe-lab/DP_DEMO_001/data", json.dumps({"deployment_id": "DP_DEMO_001", "gateway_id": "G", "data": {"L1_Speed": 12.5, "L1_run": True}}))
        sender.publish("protoprobe-lab/test", json.dumps({"other": 1}))
        sender.publish("protoprobe-lab/DP_DEMO_001/data", "not json")
        self.pump(lambda: "Node-RED L1_run" in s.signals)
        self.assertEqual({n: x.v for n, x in s.signals.items()}, {"plc Speed": [10.0], "Node-RED L1_Speed": [12.5], "Node-RED L1_run": [1.0]})
        self.pump(lambda: "1 messages" in s.status.cget("text"))
        s.listener.events.put(("message", 1.0, "protoprobe-lab/x/data", b'{"data": {"old": 1}}', 0, True))
        s._hear()
        self.assertNotIn("Node-RED old", s.signals)
        s.from_nodered.set(False)
        s.live_changed()
        self.assertEqual((s.live, s.listener), (True, None))
        s.stop_live()
        self.assertFalse(s.live)
        self.assertIn("plc Speed", s.signals)

    def test_no_broker_is_said(self):
        s = self.s
        s.broker_port = 1                                       # nothing listens there
        s.from_nodered.set(True)
        s.live_changed()
        self.pump(lambda: "Test lab" in s.status.cget("text"))
        self.assertIn("no MQTT broker", s.status.cget("text"))
        s.stop_live()


if __name__ == "__main__":
    unittest.main()
