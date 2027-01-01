"""Ask / commands, Report a problem and the PLC guide. Fakes and made-up data only: no network, no real machine."""
import csv
import gc
import os
import struct
import sys
import tempfile
import time
import types
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import ask  # noqa: E402
import capture  # noqa: E402
import console  # noqa: E402
import help_content  # noqa: E402
import plc_guide  # noqa: E402
import problem_report  # noqa: E402


def conn(name="Press line", tags=("Count", "Run")):
    return types.SimpleNamespace(name=name, protocol="modbus_tcp", interface={"ip": "192.168.1.50", "port": 502}, plc_type=None, enabled=True, thread=None, status="idle",
                                 latest_values={}, tags=[{"name": t, "data_type": "int16"} for t in tags])


def host(folder="", **over):
    c = conn()
    base = dict(version="1.0", connections=lambda: {c.name: c}, read=lambda c, tags: ({t["name"]: 5 for t in tags}, None), check=lambda c: "answered", ping=lambda ip: ip == "192.168.1.50",
                plcread=lambda args, say: say("plcread " + " ".join(args)), events=lambda: ["a", "b", "c"], address=lambda c: "192.168.1.50:502", folder=lambda: folder, answer=ask.answer,
                screens=lambda: list(help_content.SCREENS))
    base.update(over)
    return console.Host(**base)


def run(line, h=None, **kw):
    out = []
    act = console.run(line, h or host(), out.append, **kw)
    return act, "\n".join(out)


class Commands(unittest.TestCase):
    def test_every_command_in_help_is_known(self):
        text = run("help")[1]
        for use, _what in console.HELP:
            self.assertIn(use, text)

    def test_status_list_tags_ping_check_events(self):
        self.assertIn("connections: 1", run("status")[1])
        self.assertIn("Press line", run("list")[1])
        self.assertIn("Count", run('tags "press line"')[1])
        self.assertIn("answers", run("ping 192.168.1.50")[1])
        self.assertIn("no answer", run("ping 192.168.1.70")[1])
        self.assertIn("answered", run('check "Press line"')[1])
        self.assertEqual(run("events 2")[1], "b\nc")

    def test_read_shows_values_and_a_missing_one_as_no_value(self):
        h = host(read=lambda c, tags: ({"Count": 7, "Run": None}, "Run: refused"))
        text = run('read "Press line"', h)[1]
        self.assertIn("7", text)
        self.assertIn("no value", text)
        self.assertIn("refused", text)
        self.assertNotIn("Run", run('read "Press line" count')[1])

    def test_mistakes_are_words_not_errors(self):
        self.assertIn("No connection called", run("read nothing")[1])
        self.assertIn("Use: log NAME", run("log x")[1])
        self.assertIn("No tag called", run('read "Press line" zzz')[1])
        self.assertEqual(run("   "), (None, ""))
        self.assertIn("quotation", run('read "Press')[1].lower())

    def test_actions_for_the_screen(self):
        self.assertEqual(run("clear")[0], "clear")
        self.assertEqual(run("report")[0], "report")
        self.assertEqual(run("open live values")[0], "open:live_values")
        self.assertIn("Screens:", run("open nowhere")[1])
        for typed, key in (("open Test lab", "lab"), ("open publish", "output"), ("open modbus", "modbus_test"), ("open conections", "connections"), ("connections", "connections"), ("live values", "live_values")):
            self.assertEqual(run(typed)[0], "open:" + key, typed)
        for typed in ("open mqtt", "open mqtt connections", "pratic mqtt", "mqtt"):           # from a real report: was a list of internal names, or Node-RED
            act, said = run(typed)
            self.assertIsNone(act, typed)
            self.assertTrue(said.startswith("MQTT"), (typed, said[:50]))

    def test_nothing_reaches_windows(self):
        for line in ("dir", "cmd /c dir", "powershell Get-Date", "write Count 5"):
            self.assertIsNone(run(line)[0])
        with open(os.path.join(HERE, "..", "console.py"), encoding="utf-8") as f:
            src = f.read()
        for word in ("subprocess", "os.system", "eval(", "exec("):
            self.assertNotIn(word, src)

    def test_log_writes_empty_cells_and_never_overwrites(self):
        folder, now = tempfile.mkdtemp(), [1000.0]
        reads = iter([({"Count": 1, "Run": 1}, None), ({}, "timeout"), ({"Count": 3, "Run": 0}, None)])
        path = os.path.join(folder, "x.csv")
        rows, failed = console.log_to_file(host(read=lambda c, t: next(reads)), conn(), 6, 2, path, lambda t: None, lambda: False, clock=lambda: now[0],
                                           sleep=lambda s: now.__setitem__(0, now[0] + max(s, 0.01)))
        self.assertEqual((rows, failed), (3, 1))
        with open(path, encoding="utf-8", newline="") as f:
            got = list(csv.reader(f))
        self.assertEqual(got[0], ["time", "Count", "Run"])
        self.assertEqual([r[1:] for r in got[1:]], [["1", "1"], ["", ""], ["3", "0"]])
        self.assertIn("exists already", run('log "Press line" 10 2 x.csv', host(folder))[1])
        self.assertIn("at least 2", run('log "Press line" 10 0.1 y.csv', host(folder))[1])


class Ask(unittest.TestCase):
    def test_questions_find_the_right_answer(self):
        """The first five were typed by an engineer and answered wrongly by the first version."""
        for question, title in (("hot to connect plc", "Connect a PLC"), ("i never worked on siemens tell me why its not getting connected where is put and get?", "PUT/GET"),
                                ("help me for siemens how i can do it?", "Siemens does not connect"), ("where i will find that optimized block?", "Optimized block"),
                                ("where are the drawings read", "Read drawings"), ("how do I connect an FX5U", "Mitsubishi FX5U"), ("s7-1200 port?", "Siemens S7-1200"),
                                ("plc not answering", "No answer"), ("connection refused", "No answer"), ("number is too big", "Wrong or strange"), ("i dont know ip of plc", "I don't know the PLC's IP"),
                                ("mitsubish q series not connected", "Mitsubishi does not connect"), ("how do I log to csv", "Look at old logs"), ("can i write value to plc", "Write a value"),
                                ("how to use node red", "Send to the gateway"), ("vpn not working", "Dashboard or VPN")):
            self.assertTrue(ask.answer(question)[0].startswith(title), (question, ask.answer(question)[0][:60]))

    def test_any_maker_charts_and_formulas(self):
        for question, title in (("how to connect schneider plc", "Schneider"), ("keyence plc", "Keyence"), ("beckhoff connection", "Beckhoff"), ("omron nx connect", "Omron NX"), ("which chart for temperature", "Which chart"),
                                ("suggest a chart for furnace power", "Which chart"), ("scaling formula", "Scaling formula"), ("how to scale 4-20ma", "Scaling formula"), ("oee formula", "OEE"), ("kwh formula", "Power and energy"),
                                ("3 sigma formula", "Limits"), ("counter reset formula", "Counter formula"), ("combine two words", "32-bit")):
            self.assertTrue(ask.answer(question)[0].startswith(title), (question, ask.answer(question)[0][:60]))

    def test_sums(self):
        text = ask.answer("scale 0-27648 to 0-10 bar value 13824")[0]
        self.assertIn("Result: raw 13824 = 5 bar", text)
        text = ask.answer("4-20 mA to 0-100 C, value 12")[0]
        self.assertIn("Multiplier: 6.25", text)
        self.assertIn("Offset: -25", text)
        self.assertIn("raw 12 = 50 C", text)
        self.assertIn("= 50 ", ask.answer("4 to 20 mA to 0 to 100 %")[0] + " ")
        self.assertEqual(ask.answer("1.732*415*20*0.8/1000")[0], "= 11.50048")
        self.assertEqual(ask.answer("calc 5/0")[0], "Division by zero.")
        for text in ("192.168.1.50", "2026-12-21", "9**9**9", "__import__('os')", "s7-1200"):
            self.assertFalse(ask.answer(text)[0].startswith("= "), text)

    def test_unknown_lists_what_it_knows_and_never_guesses(self):
        for question in ("zebra football", "what is today's weather", "price of steel"):
            self.assertIn("no written answer", ask.answer(question)[0], question)
        self.assertIn("Type a question", ask.answer("how do I")[0])
        for title, main, _more, lines, key in ask.TOPICS:
            self.assertTrue(main and lines and (not key or key in help_content.SCREENS), title)

    def test_a_question_typed_on_the_screen_is_answered(self):
        self.assertIn("SLMP", run("how do I connect an FX5U")[1])
        self.assertIn("read", run("read values how do I?")[1].lower())


class Guide(unittest.TestCase):
    def test_every_row_is_complete_and_search_works(self):
        for p in plc_guide.PLCS:
            self.assertTrue(all(p), p.name)
            self.assertTrue(set(p.source.split()) <= set("WMTP"), p.name)
        self.assertEqual([p.name for p in plc_guide.search("fx5u")], ["Mitsubishi FX5U"])
        self.assertEqual(len(plc_guide.search("")), len(plc_guide.PLCS))
        self.assertEqual(plc_guide.search("nosuch"), [])


def tcp(src, dst, sport, dport, flags, payload=b"", ts=0.0, seq=1):
    body = struct.pack("!HHIIBBHHH", sport, dport, seq, 0, 0x50, flags, 100, 0, 0) + payload
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0, 64, 6, 0, bytes(map(int, src.split("."))), bytes(map(int, dst.split("."))))
    return capture.parse_ipv4(head + body, ts)


class Report(unittest.TestCase):
    def test_names_and_addresses_are_hidden_everywhere(self):
        c = conn("Acme press", ("Acme press speed", "Count"))
        names = problem_report.names_of([c], {"client_name": "Acme Works", "shifts": "3"})
        text = problem_report.build("acme press fails at Acme Works, mail me a.b@acme.com", "Live values",
                                    "Acme press: 192.168.1.50 opc.tcp://acmepc:4840 C:\\Users\\somebody\\x tag Acme press speed", names=names)
        for secret in ("acme", "192.168.1.50", "somebody"):
            self.assertNotIn(secret, text.lower())
        self.assertIn("connection1", text)
        self.assertIn("tag1.1", text)
        self.assertIn("Acme press", problem_report.build("Acme press", "x", "y", names=names, hide=False))

    def test_the_capture_is_words_without_addresses_or_bytes(self):
        me, plc = "192.168.1.70", "192.168.1.50"
        packets = [tcp(me, plc, 50000, 502, 0x02, ts=1.0), tcp(plc, me, 502, 50000, 0x14, ts=1.1)]
        text = problem_report.network_text(packets, me, plc)
        self.assertIn("this PC -> the PLC", text)
        self.assertIn("reset", text)
        self.assertNotIn("192.168", text)
        self.assertEqual(problem_report.network_text([], me, plc), "")
        self.assertNotIn("192.168", problem_report.network_text(packets, me, None))


class Screens(unittest.TestCase):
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
        self.app.prefs_path = os.path.join(tempfile.mkdtemp(), "prefs.json")
        self.pp = pp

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

    def test_typed_commands_and_going_to_a_screen(self):
        s = self.app.screens["console"]
        self.app.show_screen("console")
        s.run("status")
        self.pump(lambda: not s.busy)
        self.assertIn("connections: 0", s.text())
        s.run("raw --make modbus")                      # a missing option: argparse's words, the app stays open
        self.pump(lambda: not s.busy)
        self.assertIn("required", s.text())
        s.run("open live_values")
        self.pump(lambda: self.app.current_screen == "live_values")
        s._recall(-1)
        self.assertEqual(s.entry.get(), "open live_values")

    def test_report_window_shows_words_screen_and_capture(self):
        self.app.connections["Acme press"] = self.pp.Connection("Acme press", "modbus_tcp", {"ip": "192.168.1.50", "port": 502})
        me, plc = "192.168.1.70", "192.168.1.50"
        self.app.last_capture = ([tcp(me, plc, 50000, 502, 0x02)], me, plc)
        self.app.show_screen("live_values")
        w = self.app.send_diagnostics()
        self.assertIs(self.app.send_diagnostics(), w)
        w.what.insert("1.0", "Acme press shows nothing")
        w.refresh()
        text = w.report()
        for word in ("connection1 shows nothing", "Screen: Live values", "NETWORK", "DIAGNOSTICS"):
            self.assertIn(word, text)
        self.assertNotIn("Acme", text)
        self.assertNotIn("192.168.1.50", text)
        path = os.path.join(tempfile.mkdtemp(), "p.txt")
        w.save(path)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), text)
        w.with_capture.set(False)
        w.refresh()
        self.assertNotIn("NETWORK", w.report())

    def test_plc_guide_and_project_files_open(self):
        win = self.app.show_plc_guide("fx5u")
        self.app.update()
        self.assertEqual(len(win.tree.get_children()), 1)
        self.assertIn("SLMP", win.detail.cget("text"))
        self.app.show_screen("project_files")
        self.assertEqual(self.app.current_screen, "project_files")


if __name__ == "__main__":
    unittest.main()
