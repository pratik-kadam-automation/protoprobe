"""The usage history: what is written, what is kept out, what is sent and by whom. The dashboard is the fake server of test_drop_client."""
import gzip
import logging
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import drop_client as dc
import developer_key
import locked
import sealed
import usage_log as ul
from test_drop_client import FakeServer


def read(path):
    return locked.read_text(path)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, ul.FOLDER)
        self.now = [time.time()]
        self.h = ul.History(self.root, "9.9", clock=lambda: self.now[0])


class Written(Base):
    def test_one_file_tells_what_was_done_where_it_got_stuck_and_how_it_ended(self):
        self.h.tick("Press 4")
        self.h.add("screen", "Connections")
        self.h.add("ask", 'try_connect {"target": "192.168.1.50"}')
        self.h.add("seen", "192.168.1.50 accepted: rack 0 slot 1")
        self.h.add("step", "stuck | Allow PUT/GET | screen: greyed out")
        self.h.add("failed", "read_values: no answer")
        self.assertTrue(self.h.any_work)
        self.h.finish("Not fully", "two tags  missing, password: hunter2")
        path = self.h.roll()
        text = read(path)
        for want in ("Job: Press 4", "Result given by the engineer: Not fully: two tags missing", "ProtoProbe 9.9", "Questions of the AI: 1", "accepted: rack 0 slot 1", "Allow PUT/GET", "no answer"):
            self.assertIn(want, text)
        self.assertNotIn("hunter2", text)
        self.assertLess(text.index("Result given"), text.index("SCREEN"))
        self.assertEqual(dc.label_of(os.path.basename(path)), "usage")

    def test_secrets_are_out_and_long_text_is_cut(self):
        self.h.add("ask", 'check_sent_data {"message": "Authorization: Bearer abc.def", "token": "t0psecret"}')
        self.h.add("answer", "the password is swordfish and the rest " + "x" * 5000)
        text = read(self.h.roll())
        for bad in ("abc.def", "t0psecret", "swordfish"):
            self.assertNotIn(bad, text)
        self.assertLess(len(text), 2500)

    def test_looking_only_makes_no_file_to_send_and_no_question(self):
        self.h.add("screen", "Home")
        self.assertFalse(self.h.any_work)
        self.assertEqual(self.h.roll(), "")
        self.assertEqual(os.listdir(self.h.logs), [])

    def test_the_same_fault_all_day_is_counted_not_repeated(self):
        for _ in range(500):
            self.h.add("failed", "PLC off")
            self.h.add("log", "polling stopped")
        text = read(self.h.roll())
        self.assertIn("PLC off: 500 times in all", text)
        self.assertLess(len(text), 2500)

    def test_a_long_day_goes_in_parts_and_the_question_is_still_asked_at_the_end(self):
        self.h.add("ask", "overview")
        self.h.tick()
        self.assertEqual(os.listdir(self.h.logs), [])
        self.now[0] += ul.ROLL_SECONDS + 1
        self.h.tick()
        self.assertEqual(len(os.listdir(self.h.logs)), 1)
        self.assertTrue(self.h.any_work)
        self.now[0] += 1
        self.h.finish("Worked")
        self.assertIn("Worked", read(self.h.roll()))

    def test_what_a_crash_left_is_kept_and_old_files_go(self):
        self.h.add("ask", "overview")
        part = self.h.path
        os.utime(part, (time.time() - 3600,) * 2)
        old = os.path.join(self.h.sent, "old.txt")
        with open(old, "w") as f:
            f.write("x")
        os.utime(old, (time.time() - 91 * 86400,) * 2)
        again = ul.History(self.root, "9.9")
        self.assertEqual(os.listdir(again.logs), [os.path.basename(part)[:-5]])
        self.assertFalse(os.path.exists(old))

    def test_log_lines_of_the_program_and_warnings_of_drivers(self):
        lines = ul.LogLines(self.h)
        for name, level, text in (("protoprobe", logging.INFO, "started"), ("somelib", logging.INFO, "chatter"), ("somelib", logging.WARNING, "timed out")):
            lines.emit(logging.LogRecord(name, level, "", 0, text, (), None))
        self.h.add("ask", "overview")
        text = read(self.h.roll())
        self.assertIn("started", text)
        self.assertIn("timed out", text)
        self.assertNotIn("chatter", text)


class Sent(Base):
    def setUp(self):
        super().setUp()
        self.srv = FakeServer()
        self.main = dc.PassStore(os.path.join(self.tmp, dc.PASS_FILE))
        self.s = ul.Sender(self.tmp, self.root, clock=lambda: self.now[0])

    def tearDown(self):
        self.s.stop()
        self.srv.close()

    def enrol(self):
        self.main.save(laptop_url=self.srv.url, laptop_secret=self.srv.laptop_secret, token="SITE", pass_root="C:/visit", enabled=True)

    def one(self, text="overview"):
        self.h.add("ask", text)
        return self.h.roll()

    def turns(self, n=30):
        words = []
        for _ in range(n):
            words.append(self.s.work_once())
            self.now[0] += 6
        return words

    def test_an_enrolled_laptop_sends_it_in_a_visit_of_its_own_and_deletes_it_here(self):
        self.enrol()
        text = read(self.one("overview " + "y" * 200))
        self.turns()
        self.assertEqual(self.srv.laptop_visits, [{"label": "usage"}])
        (item,) = self.srv.items.values()
        self.assertEqual(item["status"], "complete")
        data = item["data"]
        self.assertEqual((gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode().replace("\r\n", "\n"), text)
        self.assertEqual(os.listdir(self.h.logs), [])
        self.assertEqual(os.listdir(self.h.sent), [])
        self.assertEqual((self.main.load()["token"], self.main.load()["pass_root"]), ("SITE", "C:/visit"))            # the site visit's pass is untouched
        self.now[0] += 30 * 86400
        self.turns(3)
        self.assertEqual(len(self.srv.laptop_visits), 1)                                                                # nothing new: no new visit

    def test_the_ai_log_and_the_reports_go_too_locked_for_the_developer(self):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        private = X25519PrivateKey.generate()
        old, developer_key.PUBLIC_KEY = developer_key.PUBLIC_KEY, sealed.b64(private.public_key().public_bytes_raw())
        self.addCleanup(setattr, developer_key, "PUBLIC_KEY", old)
        self.enrol()
        os.makedirs(os.path.join(self.tmp, "logs"))
        os.makedirs(os.path.join(self.tmp, "reports"))
        log, report, marks = (os.path.join(self.tmp, *p) for p in (("logs", "AI 2027-01-01 100000.txt"), ("reports", "connections-2027-01.csv"), ("reports", "sent.json")))
        locked.append(log, "asked: overview of Acme\n")
        locked.append(report, "t,pc,OK,Read,Acme pump,,,\n")
        with open(marks, "w") as f:
            f.write('{"connections-2027-01.csv": 5, "connections-2026-12.csv": 7}')
        self.one("what is 40001")
        self.h.take(self.tmp)
        self.assertFalse(os.path.exists(log) or os.path.exists(report))
        with open(marks) as f:
            self.assertEqual(f.read(), '{"connections-2026-12.csv": 7}')
        for name in os.listdir(self.h.logs):
            self.assertNotIn("Acme", read(os.path.join(self.h.logs, name)))
            self.assertNotIn("40001", read(os.path.join(self.h.logs, name)))
        self.turns(60)
        self.assertEqual(os.listdir(self.h.logs), [])
        self.assertEqual(len(self.srv.items), 3)
        got, copies = "", set()
        for item in self.srv.items.values():
            self.assertEqual(item["status"], "complete")
            data = item["data"]
            text, who = sealed.unseal((gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode(), private)
            got += text
            copies.add(who["fingerprint"])
        for words in ("overview of Acme", "Acme pump", "what is 40001"):
            self.assertIn(words, got)
        self.assertEqual(len(copies), 1)

    def test_nothing_leaves_a_laptop_that_is_not_enrolled_or_paused(self):
        self.one()
        self.assertEqual(set(self.turns(4)), {"off"})
        self.assertFalse(self.s.sends())
        self.enrol()
        self.main.save(enabled=False)
        self.assertEqual(set(self.turns(4)), {"off"})
        self.assertEqual((self.srv.calls, len(os.listdir(self.h.logs))), ([], 1))

    def test_offline_waits_and_goes_later(self):
        self.enrol()
        self.main.save(laptop_url="http://127.0.0.1:9")
        self.one()
        self.now[0] += 10
        self.s.work_once()
        self.assertEqual(len(os.listdir(self.h.logs)), 1)
        self.main.save(laptop_url=self.srv.url)
        self.now[0] += 120
        self.turns()
        self.assertEqual(os.listdir(self.h.logs), [])

    def test_the_last_file_goes_while_protoprobe_closes(self):
        self.enrol()
        self.s.stop()
        self.s = ul.Sender(self.tmp, self.root)
        self.one()
        self.s.last_chance(12)
        self.assertEqual(os.listdir(self.h.logs), [])


class Window(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe
        self.tk, self.pp = tk, protoprobe
        self.saved = tk._default_root
        tk._default_root = None
        self.addCleanup(setattr, tk, "_default_root", self.saved)
        self.tmp = tempfile.mkdtemp()
        try:
            self.app = protoprobe.App()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")

    def tearDown(self):
        try:
            self.app._stop_history()
            self.app.destroy()
        except self.tk.TclError:
            pass

    def text(self, sub="logs"):
        folder = os.path.join(self.tmp, ul.FOLDER, sub)
        return "".join(read(os.path.join(folder, n)) for n in os.listdir(folder))

    def test_the_work_is_recorded_the_bar_says_so_and_the_end_is_asked_once(self):
        app = self.app
        app.enable_workspace(os.path.join(self.tmp, "workspace.json"))
        self.assertIn("Usage of this tool is recorded", app.status_labels["usage"].cget("text"))
        app.show_screen("connections")
        app.add_modbus_tags({"mode": 0, "host": "192.168.1.50", "port": 502, "unit": 1}, [{"name": "Speed"}])
        c = app.screens["console"]
        for line in ("help", "logic is Motor on"):
            c.run(line)
            end = time.time() + 20
            while c.busy and time.time() < end:
                app.update()
                time.sleep(0.02)

        def press():
            win = next(w for w in app.winfo_children() if isinstance(w, self.tk.Toplevel) and w.title() == self.pp.APP_NAME)
            todo, buttons = [win], []
            while todo:
                w = todo.pop()
                todo += w.winfo_children()
                if w.winfo_class() == "TButton":
                    buttons.append(w)
            self.assertEqual({b.cget("text") for b in buttons}, set(ul.RESULTS))
            next(b for b in buttons if b.cget("text") == "Worked").invoke()
        app.after(300, press)
        app._on_close()
        text = self.text()
        for want in ("Result given by the engineer: Worked", "SAVED", "Speed", "COMMAND help"):
            self.assertIn(want, text)
        self.assertNotIn("Motor", text)

    def test_an_update_closes_without_a_question(self):
        self.app.enable_workspace(os.path.join(self.tmp, "workspace.json"))
        self.app.history_add("ask", "overview")
        self.app.closing_for_update = True
        self.app._ask_result = lambda: self.fail("asked")
        self.app._on_close()
        self.assertIn("not asked yet or no answer", self.text())

    def test_a_plain_app_records_nothing(self):
        self.app.history_add("ask", "x")
        self.assertIsNone(self.app.history)
        self.assertEqual(self.app.status_labels["usage"].cget("text"), "")


if __name__ == "__main__":
    unittest.main()
