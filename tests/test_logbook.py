"""The logbook against the signals: reading times as people write them, finding the signal that tells the same story, never claiming more than the data shows. Made-up data only."""
import os
import random
import sys
import tempfile
import time
import types
import unittest
import zipfile

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import log_data as ld  # noqa: E402
import logbook as lb  # noqa: E402

DAY = lb.day_of("05/01/2026")


def signal(name, f, hours=24, step=10):
    s = ld.Signal(name)
    for i in range(int(hours * 3600 / step)):
        v = f(i * step)
        (s.missing.append(DAY + i * step) if v is None else (s.t.append(DAY + i * step), s.v.append(float(v))))
    return s.finish()


def read(text, day=DAY):
    return lb.read(lb.split(text), day)


def hm(t):
    return time.strftime("%d %H:%M", time.localtime(t)) if t else None


RUNS = [(1, 3), (4, 6.5), (7, 9), (11, 15), (16, 20)]                       # hours
BOOK = "on,off,units\n" + "".join(f"{int(a)}:{int(a % 1 * 60):02d},{int(b)}:{int(b % 1 * 60):02d},{round((b - a) * 100)}\n" for a, b in RUNS)


def running(t, late=0):
    return any(a * 3600 + late <= t < b * 3600 + late for a, b in RUNS)


def energy(t):
    return sum(max(0, min(t / 3600, b) - a) for a, b in RUNS) * 100


class Reading(unittest.TestCase):
    def test_times_as_people_write_them(self):
        for text, want in (("2:50", 2 * 3600 + 3000), ("02.50", 2 * 3600 + 3000), ("2:50 pm", 14 * 3600 + 3000), ("12:05 AM", 300), ("12:05 p.m.", 12 * 3600 + 300), ("23:59:30", 86370)):
            self.assertEqual(lb.clock_of(text)[0], want, text)
        for text in ("", "abc", "25:00", "2:70", "13:00 pm", "1670", "0:30 am", None):
            self.assertIsNone(lb.clock_of(text), text)

    def test_a_12_hour_book_without_am_pm_runs_on_past_noon_and_midnight(self):
        e, note = read("Heat,On Time,Off Time,Units\n1,2:50,9:45,13590\n2,9:45,12:50,14173\n3,12:50,3:25,9530\n4,3:25,6:50,14154\n5,6:50,1:00,10643\n")
        self.assertEqual([(hm(x.start), hm(x.end)) for x in e], [("05 02:50", "05 09:45"), ("05 09:45", "05 12:50"), ("05 12:50", "05 15:25"), ("05 15:25", "05 18:50"), ("05 18:50", "06 01:00")])
        self.assertEqual(e[1].numbers, {"Heat": 2, "Units": 14173})
        self.assertIn("morning", note)
        e, note = read("on,off\n2:50 pm,9:45\n9:45,12:50\n")
        self.assertEqual([hm(x.end) for x in e], ["05 21:45", "06 00:50"])
        self.assertNotIn("morning", note)

    def test_a_24_hour_book_with_and_without_dates(self):
        e, note = read("22:10 - 23:40\n23:50 - 1:15\n")
        self.assertEqual([(hm(x.start), hm(x.end)) for x in e], [("05 22:10", "05 23:40"), ("05 23:50", "06 01:15")])
        self.assertNotIn("morning", note)
        e, _ = read("date;start;stop;reason\n07/01/26;8:00;9:30;no material\n09/01/26;14:00;14:20;tool\n")
        self.assertEqual([(hm(x.start), x.text) for x in e], [("07 08:00", "no material"), ("09 14:00", "tool")])
        e, _ = read("2026-01-05 10:00:00, 2026-01-05 10:30:00\n2026-01-05 11:00:00\n")
        self.assertEqual([(hm(x.start), hm(x.end)) for x in e], [("05 10:00", "05 10:30"), ("05 11:00", None)])

    def test_the_same_date_on_every_row_runs_past_midnight_and_a_new_date_starts_again(self):
        e, _ = read("date,on,off\n05/01/2026,7:10,10:35\n05/01/2026,10:35,1:55\n05/01/2026,1:55,11:25\n05/01/2026,11:25,7:10\n06/01/2026,7:00,9:45\n")
        self.assertEqual([(hm(x.start), hm(x.end)) for x in e], [("05 07:10", "05 10:35"), ("05 10:35", "05 13:55"), ("05 13:55", "05 23:25"), ("05 23:25", "06 07:10"), ("06 07:00", "06 09:45")])
        e, note = read("on,off\n7:00,9:00\n8:30,9:30\n")                                # 8:30 is before 9:00: on a 12 hour clock that is the evening, and it is said
        self.assertIn("1 rows start more than 11 hours after", note)

    def test_a_book_of_several_machines_is_read_one_machine_at_a_time(self):
        rows = lb.split("Machine,On,Off\nM1,8:00,9:00\nM2,8:10,9:40\nM1,9:30,10:00\n")
        self.assertEqual(lb.machines(rows)[1], ["M1", "M2"])
        self.assertEqual([hm(x.start) for x in lb.read(rows, DAY, "M1")[0]], ["05 08:00", "05 09:30"])
        self.assertEqual(len(lb.read(rows, DAY, "M2")[0]), 1)
        self.assertEqual(lb.machines(lb.split("on,off\n8:00,9:00\n"))[1], [])

    def test_bad_rows_are_counted_never_guessed(self):
        e, note = read("on,off\n8:00,9:00\npower cut,\n10:00,11:00\n")
        self.assertEqual((len(e), "1 rows without a time" in note), (2, True))
        self.assertEqual(read("hello")[0], [])
        self.assertEqual(read("")[0], [])

    def test_excel_times(self):
        path = os.path.join(tempfile.mkdtemp(), "book.xlsx")
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        cells = [["<is><t>date</t></is>", "<is><t>on</t></is>", "<is><t>off</t></is>"], [46027, 0.375, 0.5], [46027, 0.5625, 0.625]]
        body = "".join("<row>" + "".join(f'<c r="{"ABC"[i]}{n}" t="inlineStr">{c}</c>' if isinstance(c, str) else f'<c r="{"ABC"[i]}{n}"><v>{c}</v></c>' for i, c in enumerate(row)) + "</row>"
                       for n, row in enumerate(cells, 1))
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>')
        e, _ = lb.read(lb.rows_of(path), 0)
        self.assertEqual([(hm(x.start), hm(x.end)) for x in e], [("05 09:00", "05 12:00"), ("05 13:30", "05 15:00")])


class Comparing(unittest.TestCase):
    def setUp(self):
        rnd = random.Random(4)
        self.noise = signal("noise", lambda t: rnd.random())
        self.on = signal("run", lambda t: running(t, 120))
        self.off = signal("idle", lambda t: not running(t))
        self.kw = signal("kW", lambda t: 400 + 50 * rnd.random() if running(t) else 20 + 15 * rnd.random())
        self.kwh = signal("kWh", lambda t: 5000 + int(energy(t)))
        self.slow = signal("temp", lambda t: 20 + t / 86400)
        self.entries = read(BOOK)[0]

    def test_the_signals_that_tell_the_same_story_come_first(self):
        found = lb.compare([self.noise, self.on, self.off, self.kw, self.kwh, self.slow], self.entries)
        runs = {m.signal: m for m in found if m.kind == "run"}
        self.assertEqual(set(runs), {"run", "idle", "kW", "kWh"})
        self.assertGreater(runs["run"].score, 0.97)
        self.assertEqual((runs["run"].rule, runs["idle"].rule), ("is 1", "is 0"))
        self.assertTrue(35 < float(runs["kW"].rule.split()[-1]) < 400 and "above" in runs["kW"].rule)
        amount = next(m for m in found if m.kind == "amount")
        self.assertEqual(amount.signal, "kWh")
        self.assertIn("rise x 1,", amount.note)
        self.assertNotIn("noise", [m.signal for m in found])

    def test_start_times_and_how_far_the_logbook_clock_is_off(self):
        m = lb.compare_starts(self.on, self.entries)
        self.assertEqual(m.score, 1)
        self.assertIn("5 of 5 starts found, 0 extra; logbook is 2 min 00 s early", m.note)

    def test_a_difference_is_named_with_its_time(self):
        cut = signal("run", lambda t: running(t) and not 12 * 3600 <= t < 13 * 3600)
        m = lb.compare_running(cut, self.entries)
        self.assertEqual((m.bad[0][0], m.bad[0][1], m.bad[0][2]), (DAY + 12 * 3600, DAY + 13 * 3600, "logbook: running, signal: stopped"))

    def test_back_to_back_entries_say_that_running_cannot_be_compared(self):
        e, _ = read("on,off\n1:00,3:00\n3:00,6:00\n6:00,8:00\n8:00,13:00\n")
        self.assertIsNone(lb.compare_running(self.on, e))
        self.assertIn("no stop", lb.limits_of(e, []))
        self.assertIn("chance", lb.limits_of(e[:2], []))

    def test_a_gap_counts_for_neither_side(self):
        holes = signal("run", lambda t: None if 12 * 3600 <= t < 13 * 3600 else running(t))
        m = lb.compare_running(holes, self.entries)
        self.assertEqual((m.score, m.bad), (1, []))
        self.assertTrue(3580 < lb.blind(holes, DAY + 11 * 3600, DAY + 15 * 3600) < 3620)

    def test_numbers_that_hardly_change_prove_nothing(self):
        e, _ = read("on,off,weight\n" + "".join(f"{int(a)}:00,{int(b)}:00,{1600 + n}\n" for n, (a, b) in enumerate(((1, 3), (4, 6), (7, 9), (11, 13), (16, 18)))))
        count = signal("count", lambda t: sum(t >= h * 3600 for h in (2, 5, 8, 12, 17)))
        self.assertEqual(lb.compare_amounts(count, e), [])

    def test_days_without_a_page_are_left_out_and_said(self):
        run = signal("run", lambda t: running(t % 86400), hours=96)
        rows = [f"{d:02d}/01/2026," + line.rsplit(",", 1)[0] for d in (5, 8) for line in BOOK.splitlines()[1:]]
        e, _ = read("date,on,off\n" + "\n".join(rows))
        self.assertEqual(len(lb.silences(e)), 1)
        m = lb.compare_starts(run, e)
        self.assertEqual((m.score, m.bad), (1, []))                                  # the ten starts of the two days without a page are not "extra"
        self.assertEqual(lb.compare_running(run, e).score, 1)
        self.assertIn("silent", lb.limits_of(e, []))

    def test_the_wrong_day_is_said(self):
        e, _ = read(BOOK, DAY + 10 * 86400)
        self.assertIn("different times", lb.why_nothing([self.on], e))
        self.assertEqual(lb.why_nothing([self.on], self.entries), "")

    def test_oee_from_what_was_chosen_and_not_known_for_the_rest(self):
        a, b = DAY, DAY + 24 * 3600 - 10
        count, bad = signal("count", lambda t: int(energy(t))), signal("bad", lambda t: int(energy(t) / 10))
        m = lb.compare_running(self.on, self.entries)
        got = lb.oee(a, b, m.parts, count, bad, 30)
        self.assertAlmostEqual(got["Availability"][0], 14.5 / 24, places=2)
        self.assertAlmostEqual(got["Performance"][0], 1450 * 30 / (14.5 * 3600), places=2)
        self.assertAlmostEqual(got["Quality"][0], 0.9, places=2)
        self.assertAlmostEqual(got["OEE"][0], got["Availability"][0] * got["Performance"][0] * got["Quality"][0])
        got = lb.oee(a, b, m.parts, count)
        self.assertEqual([got[k][0] for k in ("Performance", "Quality", "OEE")], [None] * 3)
        self.assertEqual(lb.oee(a, b)["Availability"][0], None)


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"no display: {exc}")
        import log_lab_screen
        cls.root.geometry("1200x700")
        cls.app = types.SimpleNamespace(connections={})
        cls.s = log_lab_screen.LogLabScreen(cls.root, cls.app)
        cls.s.pack(fill="both", expand=True)
        for f in (signal("run", running), signal("count", lambda t: int(energy(t)))):
            cls.s.signals[f.name] = f
        cls.s.fill()
        cls.s.auto()
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_type_compare_use_save(self):
        s = self.s
        s.with_book.set(True)
        s.toggle_book()
        self.assertEqual(s.book_day.get(), "05/01/2026")
        s.book_text.delete("1.0", "end")
        s.book_text.insert("1.0", BOOK)
        s.compare_book()
        end = time.time() + 20
        while s._comparing and time.time() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(len(s.chart.bands), 5)
        top = next(n for n, m in enumerate(s.matches) if (m.kind, m.signal) == ("run", "run"))
        s.match_list.selection_set(str(top))
        self.root.update()
        self.assertTrue(s.chart.truth)
        s.use_match()
        s.oee_pick["Count"].set("count")
        s.cycle.set("30")
        s.show_oee()
        text = s.oee_note.cget("text")
        self.assertIn("Availability:  60.4 %", text)
        self.assertIn("OEE:  not known", text)
        path = os.path.join(tempfile.mkdtemp(), "x.csv")
        s.save_book(path)
        with open(path, encoding="utf-8-sig") as f:
            saved = f.read()
        self.assertTrue("60.4" in saved and "not known" in saved and "run" in saved)
        s.with_book.set(False)
        s.toggle_book()
        self.assertEqual((s.chart.bands, s.chart.truth), ([], []))

    def test_start_and_stop_now_at_the_machine(self):
        s = self.s
        s.with_book.set(True)
        s.toggle_book()
        s.book_text.delete("1.0", "end")
        s.book_text.insert("1.0", "on, off\n")
        for n, hour in enumerate((1, 3, 4)):
            s.write_now(DAY + hour * 3600)
        self.assertEqual([(hm(e.start), hm(e.end)) for e in s.entries], [("05 01:00", "05 03:00"), ("05 04:00", None)])
        self.assertEqual(s.now_btn.cget("text"), "Stop now")
        s.write_now(DAY + 5 * 3600)
        s.with_book.set(False)
        s.toggle_book()


if __name__ == "__main__":
    unittest.main()
