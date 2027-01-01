import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import app_licence as al
import lease
import licence_tool

PC = "1A2B-3C4D-5E6F-7A8B"
DAY = 86400


class Licence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        self.pem = os.path.join(d, "key.pem")
        module = os.path.join(d, "licence_key.py")
        shutil.copy(os.path.join(HERE, "..", "licence_key.py"), module)
        with open(module, "r+", encoding="utf-8") as f:
            text = f.read()
        self.public = licence_tool.new_key(self.pem, module, "pw")
        with open(module, encoding="utf-8") as f:
            self.assertIn(self.public, f.read())
        self.now = 1_800_000_000.0
        self.folder = os.path.join(d, "profile")
        self.markers = [os.path.join(self.folder, "first.json"), os.path.join(d, "other", "first.json")]

        class FakeReg:
            def __init__(s): s.v = None
            def read(s): return s.v
            def write(s, first): s.v = first
        self.reg = FakeReg()

    def lic(self, key=None):
        clock = lease.Clock(os.path.join(self.folder, "clock.json"), wall=lambda: self.now, mono=lambda: 0.0, save_every_s=0)
        return al.Licence(self.folder, public_key=self.public if key is None else key, machine=PC, markers=self.markers, clock=clock, reg=self.reg)

    def signed(self, machine=PC, days=30, admin=False):
        import datetime
        data = licence_tool.sign(self.pem, "pw", machine, "ela", days, today=datetime.datetime.fromtimestamp(self.now, datetime.timezone.utc).date(), admin=admin)
        path = os.path.join(self.dir.name, "in.json")
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def test_no_public_key_means_no_licence(self):
        self.assertTrue(self.lic(key="").status()["ok"])

    def test_the_registry_keeps_the_start_date_when_both_marker_files_are_deleted(self):
        self.assertEqual(self.lic().status()["days_left"], 15)          # writes the start date to files and the registry
        for m in self.markers:
            if os.path.exists(m):
                os.remove(m)
        self.now += 10 * 86400                                          # the clock here is fixed, so move it on by hand
        self.assertEqual(self.lic().status()["days_left"], 5)          # the registry still has day 0, so it did not restart
        for m in self.markers:                                         # the step above rewrote the files from the registry
            if os.path.exists(m):
                os.remove(m)
        self.reg.v = None                                              # only wiping the files AND the registry restarts it
        self.assertEqual(self.lic().status()["days_left"], 15)

    def test_trial_ends_and_neither_the_clock_nor_deleting_the_folder_restarts_it(self):
        self.assertEqual(self.lic().status()["days_left"], 15)
        self.assertFalse(self.lic().status()["licensed"])
        self.now += 14 * DAY
        self.assertTrue(self.lic().status()["ok"])
        self.now += 2 * DAY
        self.assertFalse(self.lic().status()["ok"])
        self.now -= 16 * DAY
        self.assertFalse(self.lic().status()["ok"])
        self.now += 16 * DAY
        shutil.rmtree(self.folder)
        self.assertFalse(self.lic().status()["ok"])

    def test_the_owners_file_unlocks_this_pc_until_its_date(self):
        self.lic().status()
        self.now += 40 * DAY
        self.assertTrue(self.lic().install(self.signed())["licensed"])
        self.now += 29 * DAY
        self.assertTrue(self.lic().status()["ok"])
        self.now += 3 * DAY
        self.assertFalse(self.lic().status()["ok"])

    def test_only_an_admin_licence_may_take_screenshots(self):
        self.assertFalse(self.lic().status()["admin"])
        self.assertFalse(self.lic().install(self.signed())["admin"])
        self.assertTrue(self.lic().install(self.signed(admin=True))["admin"])
        self.assertTrue(self.lic(key="").status()["admin"])

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_days_left_go_down_while_the_app_stays_open(self):
        shown, later = [], []

        class Root:
            show_evaluation = staticmethod(shown.append)
            after = staticmethod(lambda _ms, work: later.append(work))
        lic = self.lic()
        for hours in (0, 23, 2, 24 * 20):
            self.now += hours * 3600
            (later.pop() if later else lambda: al._mark(Root, lic))()
        self.assertEqual([t.split(": ")[1] for t in shown], ["15 day(s) left", "15 day(s) left", "14 day(s) left", "0 day(s) left"])

    def test_windows_accepts_leaving_a_window_out_of_captures(self):
        import ctypes
        import gc
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        try:
            if not al.hide_from_capture(root):
                self.skipTest("this Windows session does not allow it (for example a build server)")
            user32 = ctypes.windll.user32
            value = ctypes.c_ulong()
            user32.GetWindowDisplayAffinity(user32.GetAncestor(root.winfo_id(), 2), ctypes.byref(value))
            self.assertIn(value.value, (0x11, 0x01))
        finally:
            root.destroy()
            gc.collect()

    def test_wrong_pc_and_edited_file_are_refused(self):
        with self.assertRaisesRegex(ValueError, "another PC"):
            self.lic().install(self.signed(machine="0000-0000-0000-0000"))
        path = self.signed()
        with open(path) as f:
            data = json.load(f)
        data["licence"]["expires"] = "2099-01-01"
        with open(path, "w") as f:
            json.dump(data, f)
        with self.assertRaisesRegex(ValueError, "not issued by"):
            self.lic().install(path)


if __name__ == "__main__":
    unittest.main()
