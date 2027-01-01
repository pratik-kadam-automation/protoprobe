import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import conn_report
import drop_client
import jobs
import locked
import workspace

WINDOWS = os.name == "nt"


class Locked(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def p(self, *names):
        path = os.path.join(self.dir, *names)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    def raw(self, path):
        with open(path, "rb") as f:
            return f.read()

    def plain(self, text, *names):
        path = self.p(*names)
        with open(path, "wb") as f:
            f.write(text.encode("utf-8"))
        return path

    def test_what_is_written_comes_back_and_cannot_be_read_on_the_disk(self):
        path = self.p("a.json")
        locked.write_text(path, '{"customer": "Acme é"}\n')
        self.assertEqual(locked.read_text(path), '{"customer": "Acme é"}\n')
        if WINDOWS:
            self.assertNotIn(b"Acme", self.raw(path))
            self.assertTrue(locked.is_locked(path))

    def test_a_log_grows_line_by_line_also_after_a_readable_start(self):
        path = self.plain("old line\n", "usage", "x.part")
        locked.append(path, "pump 1\n")
        locked.append(path, "pump 2\n")
        self.assertEqual(locked.read_text(path), "old line\npump 1\npump 2\n")

    @unittest.skipUnless(WINDOWS, "DPAPI")
    def test_a_damaged_line_costs_only_that_line_in_a_log_and_is_an_error_elsewhere(self):
        path = self.p("x.part")
        locked.append(path, "one\n")
        with open(path, "ab") as f:
            f.write(b"PP1:QUJD\n")
        locked.append(path, "three\n")
        self.assertEqual(locked.read_text(path, strict=False), "one\n(a line that cannot be read)\nthree\n")
        with self.assertRaises(ValueError):
            locked.read_text(path)

    @unittest.skipUnless(WINDOWS, "DPAPI")
    def test_windows_does_not_open_it_without_the_word(self):
        path = self.p("a.json")
        locked.write_text(path, "secret")
        word, locked.WORD = locked.WORD, b"another word"
        self.addCleanup(setattr, locked, "WORD", word)
        with self.assertRaises(ValueError):
            locked.read_text(path)

    @unittest.skipUnless(WINDOWS, "DPAPI")
    def test_files_of_an_older_version_are_locked_once_with_their_time(self):
        ws = self.plain(json.dumps({"schema": 1, "connections": []}), "workspace.json")
        job = self.plain(json.dumps({"version": 1, "jobs": [{"id": "a", "machine": "Acme"}]}), "home-jobs.json")
        use = self.plain("PROTOPROBE USAGE\r\nAcme\r\n", "usage", "logs", "u.txt")
        other = self.plain("{}", "lab", "flow.json")
        zipped = self.plain("x", "usage", "outbox-cache", "u.txt.gz")
        os.utime(use, (1000000, 1000000))
        self.assertEqual(locked.lock_folder(self.dir), 3)
        self.assertEqual(locked.lock_folder(self.dir), 0)
        for path in (ws, job, use):
            self.assertTrue(locked.is_locked(path), path)
        self.assertFalse(locked.is_locked(other))
        self.assertFalse(os.path.exists(zipped))
        self.assertEqual(os.path.getmtime(use), 1000000)
        self.assertEqual(workspace.load(ws)[0]["schema"], 1)
        self.assertEqual(jobs.load(job)[0]["machine"], "Acme")

    def test_reports_already_sent_are_not_sent_again_after_locking(self):
        head = ",".join(conn_report.HEADER) + "\r\n"
        sent = head + "t,pc,OK,Read,old one,,,\r\n"
        path = self.plain("\ufeff" + sent + "t,pc,OK,Read,new one,,,\r\n", "reports", "connections-2026-12.csv")
        self.plain(json.dumps({os.path.basename(path): len(("\ufeff" + sent).encode("utf-8"))}), "reports", "sent.json")
        locked.lock_folder(self.dir)
        conn_report.start(os.path.join(self.dir, "workspace.json"))
        self.addCleanup(conn_report.stop)
        text, marks = conn_report.pending()
        self.assertEqual(text, "t,pc,OK,Read,new one,,,")
        self.assertEqual(marks[os.path.basename(path)], os.path.getsize(path))

    def test_the_sender_sends_the_readable_text_in_parts(self):
        path = self.p("logs", "u.txt")
        text = "PROTOPROBE USAGE\n" + "motor 7 reads 41\n" * 4000                # large enough for the packed copy, which a locked file does not get
        locked.write_text(path, text)
        box = drop_client.Outbox(self.p("outbox.db"))
        self.addCleanup(box.close)
        self.assertTrue(box.add_file(path, "c1"))
        got, sums = [], []

        class Api:
            def create_item(self, meta):
                sums.append((meta["size"], meta["sha256"]))
                return 200, {"received": 0}

            def send_chunk(self, _cid, offset, data):
                got.append(data)
                return {"received": offset + len(data)}

            def complete(self, _cid, sha256):
                sums.append(sha256)
                return {}
        sender = drop_client.Sender(Api(), box, chunk=9000)
        for _ in range(30):
            if sender.step() != "sent":
                break
        import hashlib
        if WINDOWS:
            self.assertEqual(b"".join(got).decode(), text)
            self.assertEqual(sums[0], (len(text), hashlib.sha256(text.encode()).hexdigest()))
            self.assertFalse(os.path.exists(self.p("outbox-cache", "u.txt.gz")))
        self.assertEqual(box.counts()["done"], 1)

    def test_a_workspace_saved_for_another_laptop_stays_readable(self):
        mine, copy = self.p("workspace.json"), self.p("for-the-other-laptop.json")
        workspace.save_atomic(mine, {"schema": 1, "name": "Acme"}, lock=True)
        workspace.save_atomic(copy, {"schema": 1, "name": "Acme"})
        self.assertIn(b"Acme", self.raw(copy))
        self.assertEqual(b"Acme" in self.raw(mine), not WINDOWS)
        self.assertEqual(workspace.load(mine), workspace.load(copy))

    def test_quick_enough_for_a_busy_log(self):
        t = time.time()
        for _ in range(200):
            locked.append(self.p("x.part"), "a line\n")
        self.assertLess(time.time() - t, 5)


class View(unittest.TestCase):
    def test_the_records_are_read_and_saved_as_a_copy(self):
        import tkinter as tk
        import unittest.mock as mock
        import records_view
        old = getattr(tk, "_default_root", None)
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no screen")
        self.addCleanup(setattr, tk, "_default_root", old)
        self.addCleanup(root.destroy)
        root.withdraw()
        with tempfile.TemporaryDirectory() as d:
            locked.append(os.path.join(d, "AI 1.txt"), "asked: what is 40001\n")
            locked.append(os.path.join(d, "other.txt"), "not this one\n")
            w = records_view.RecordsView(root, "Log", [d], starts="AI ")
            self.assertEqual(w.files.size(), 1)
            self.assertIn("what is 40001", w.text.get("1.0", "end"))
            to = os.path.join(d, "copy.txt")
            with mock.patch.object(records_view.filedialog, "asksaveasfilename", return_value=to):
                w.save()
            with open(to, encoding="utf-8") as f:
                self.assertEqual(f.read(), "asked: what is 40001\n")
            self.assertEqual(records_view.RecordsView(root, "Log", [os.path.join(d, "none")]).files.size(), 0)


if __name__ == "__main__":
    unittest.main()
