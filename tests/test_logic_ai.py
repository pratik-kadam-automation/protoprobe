"""The request for an AI and its answer. No AI is called; flow, log and book are made up (tests/test_logic_replay.py)."""
import gc
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import console  # noqa: E402
import help_content  # noqa: E402
import logic_ai as la  # noqa: E402
import test_logic_replay as made  # noqa: E402

CONFIG = """// for Asha at Acme Steel
var site = {name: 'Acme Steel', deployment_id: 'DP_ACME_001', gateway_id: 'GW_ACME_001_000001', topic: 'BigCo/DP_ACME_001/data', ip: '192.168.1.50', dir: '/data/acme_log'};
flow.set('cfg', {start_kw: 500, topic: site.topic}); return null;"""


def answer(code, label="CONFIG"):
    return f"Here is the change.\n\n```javascript\n// NODE: {label}\n{code}\n```\n\nI assumed kW.\n"


class Text(unittest.TestCase):
    def test_what_is_hidden_comes_back(self):
        text, back = la.hide(CONFIG, ["Asha", " "])
        for word in ("ACME", "Acme", "Asha", "BigCo", "192.168.1.50", "GW_", "DP_"):
            self.assertNotIn(word, text)
        self.assertIn("start_kw: 500", text)
        self.assertEqual(la.show_again(text, back), CONFIG)
        many, back = la.hide(" ".join(f"GW_A{i:03d}_1" for i in range(12)))                     # HIDDEN_ID_1 must not eat the start of HIDDEN_ID_12
        self.assertEqual(la.show_again(many, back), " ".join(f"GW_A{i:03d}_1" for i in range(12)))
        with self.assertRaises(la.AnswerError):
            la.show_again("HIDDEN_ID_99", back)

    def test_the_request_has_what_the_ai_needs(self):
        text = la.request("start above 400 kW", made.flow(config=CONFIG), {"L1_M1_kW": "L1 kw_m1"}, [("L1 kw_m1", "0", "400", 10.0)], "L1_Bn: 5 of 6 found", "- MISSED: x")
        for part in ("start above 400 kW", "L1_M1_kW: 0 to 400, one reading every 10 s", "// NODE: CONFIG", "// NODE: CALC", "5 of 6 found", "MISSED", "every 1 s", "do not write code: ask me"):
            self.assertIn(part, text)
        self.assertNotIn("GATE as it is", text)
        with self.assertRaises(la.AnswerError):
            la.request("  ", made.flow(), {}, [])

    def test_the_answer(self):
        flow, allowed = made.flow(), la.labels(made.flow())
        code = made.CONFIG.replace("500", "400")
        self.assertEqual(la.read_answer(answer(code), allowed), {"CONFIG": code + "\n"})
        self.assertEqual(la.read_answer(f"// NODE: CONFIG\r\n{code}\r\n", allowed), {"CONFIG": code + "\n"})      # only the code block was copied
        both = la.read_answer(answer(code) + answer("return null;", "CALC"), allowed)
        self.assertEqual(list(both), ["CONFIG", "CALC"])
        new, changes = la.apply(flow, {"CONFIG": code})
        self.assertEqual([c[:2] for c in changes], [("CONFIG", "-"), ("CONFIG", "+")])
        self.assertEqual(next(n for n in flow if n["id"] == "cfg")["func"], made.CONFIG)                            # the flow it came from is as it was
        self.assertIn("400", next(n for n in new if n["id"] == "cfg")["func"])

    def test_an_answer_that_cannot_be_used_says_why(self):
        allowed = la.labels(made.flow())
        for text, words in (("Which power do you mean?", "no code found"), (answer("x", "GATE"), "not in the request"), (answer("a") + answer("b"), "twice"), (answer(""), "empty")):
            with self.assertRaises(la.AnswerError) as cm:
                la.read_answer(text, allowed)
            self.assertIn(words, str(cm.exception))
        for code, words in ((made.CONFIG, "the same as"), ("// ...\nreturn null;", "shortened"), ("// rest of the code unchanged", "shortened")):
            with self.assertRaises(la.AnswerError) as cm:
                la.apply(made.flow(), {"CONFIG": code})
            self.assertIn(words, str(cm.exception))

    def test_every_result_is_a_new_file(self):
        folder = tempfile.mkdtemp()
        one = la.save([], folder, "C:/x/my flow.json")
        two = la.save([], folder, one)
        self.assertNotEqual(one, two)
        self.assertEqual(os.path.basename(two).count(" AI "), 1)

    def test_sentences(self):
        h = console.Host("1", dict, None, None, None, None, None, None, None, lambda *a: ("help", ""), lambda: list(help_content.SCREENS))
        h.owner = lambda on=None: True
        self.assertIn("Type: replay", "".join(self.say(h, "logic a batch starts above 400 kW")[1]))
        h.owner = lambda on=None: False
        self.assertFalse((self.say(h, "write logic for batch starts when current is above 5")[0] or "").startswith("ai:"))         # only on the owner's laptop
        self.assertNotIn("logic THE RULE", "".join(self.say(h, "help")[1]))
        h.owner = lambda on=None: True
        self.assertIn("logic THE RULE", "".join(self.say(h, "help")[1]))
        h.replayed = object()
        for said, rule in (("logic a batch starts above 400 kW", "a batch starts above 400 kW"), ("write logic for batch starts when current is above 5", "batch starts when current is above 5"), ("logic", ""),
                           ("change the logic so that a batch needs 10 s", "a batch needs 10 s")):
            self.assertEqual(self.say(h, said)[0], "ai:" + rule, said)
        for said in ("logic test", "how to write logic", "logic is not working why"):
            self.assertFalse((self.say(h, said)[0] or "").startswith("ai:"), said)
        self.assertIn("no earlier flow", "".join(self.say(h, "logic back")[1]))

    def say(self, host, line):
        out = []
        return console.run(line, host, out.append), out


@unittest.skipUnless(made.NODE, "Node.js is not installed")
class Window(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        saved = tk._default_root
        tk._default_root = None
        self.addCleanup(setattr, tk, "_default_root", saved)                # other tests in the same process still use theirs
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = saved
            self.skipTest(f"no display: {exc}")
        self.c, self.folder = self.app.screens["console"], tempfile.mkdtemp()
        self.c.host.node, self.c.host.folder = lambda: made.NODE, lambda: self.folder
        self.files = [os.path.join(self.folder, n) for n in ("line 1.json", "day.csv", "book.csv")]
        with open(self.files[0], "w") as f:
            json.dump(made.flow(config=CONFIG.replace("500", "5000")), f)                          # too high: it never sees a batch
        a, b = made.log().values()
        with open(self.files[1], "w") as f:
            f.write("line,time,kw_m1,kw_m2\n" + "".join(f"L1,{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))},{x},{y}\n" for t, x, y in zip(a.t, a.v, b.v)))
        with open(self.files[2], "w") as f:
            f.write("on,off\n" + "".join(f"{time.strftime('%H:%M', time.localtime(s))},{time.strftime('%H:%M', time.localtime(e))}\n" for s, e in made.batches()))

    def tearDown(self):
        self.app.destroy()
        gc.collect()

    def type(self, line):
        before = len(self.c.text())
        self.c.run(line)
        self.wait()
        return self.c.text()[before:]

    def wait(self):
        end = time.time() + 30
        while time.time() < end and self.c.busy:
            self.app.update()
            time.sleep(0.02)
        self.app.update()
        self.assertFalse(self.c.busy)

    def test_from_the_rule_to_the_result(self):
        self.assertIn("is off", self.type("owner off"))
        self.assertIn("is on", self.type("owner on"))
        self.type(f'replay "{self.files[0]}" "{self.files[1]}"')
        self.type(f'logbook "{self.files[2]}"')
        self.type("logic a batch starts when the power is above 500 kW")
        w = self.c.logic_window
        asked = w.asked.get("1.0", "end")
        self.assertIn("above 500 kW", asked)
        self.assertNotIn("ACME", asked.upper())
        w.copy()
        self.assertIn("start_kw: 5000", self.app.clipboard_get())
        w.answer.insert("1.0", "What do you mean?")
        w.take()
        self.assertIn("no code found", w.note.cget("text"))
        code = asked.split("// NODE: CONFIG\n")[1].split("```")[0].replace("5000", "500")
        w.win.clipboard_clear()
        w.win.clipboard_append(answer(code))
        w.paste()
        before = len(self.c.text())
        w.take()
        self.wait()
        text = self.c.text()[before:]
        self.assertIn("CONFIG + flow.set('cfg', {start_kw: 500,", text)
        self.assertIn("6 batches counted", text)
        self.assertEqual(os.listdir(os.path.join(self.folder, "flows"))[0][:10], "line 1 AI ")
        with open(os.path.join(self.folder, "flows", os.listdir(os.path.join(self.folder, "flows"))[0]), encoding="utf-8") as f:
            self.assertIn("DP_ACME_001", f.read())                                                        # the hidden names are back
        with open(self.files[0]) as f:
            self.assertIn("5000", f.read())
        self.assertIn("line 1.json", self.type("logic back"))


if __name__ == "__main__":
    unittest.main()
