"""The Check-for-updates window and the start-up notice. Fake GitHub, fake download, fake installer start: nothing leaves this machine."""
import gc
import hashlib
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]

GOOD = b"new installer"


def release(tag="v9.9.9"):
    host = "https://github.com/x/y/releases/download/" + tag + "/"
    name = f"ProtoProbe-Setup-{tag[1:]}.exe"
    return {"tag_name": tag, "body": "Fixes things", "assets": [{"name": name, "browser_download_url": host + name},
                                                                {"name": "SHA256SUMS.txt", "browser_download_url": host + "SHA256SUMS.txt"}]}


class UpdateWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        import updater
        self.tk, self.pp, self.updater = tk, pp, updater
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        from tkinter import messagebox
        self.mb, self._orig = messagebox, messagebox.askyesno
        messagebox.askyesno = lambda *a, **k: True
        self.started = []
        self._frozen = (getattr(sys, "frozen", None), sys.platform)

    def tearDown(self):
        self.mb.askyesno = self._orig
        self.app.destroy()
        gc.collect()
        import tkinter
        tkinter._default_root = self._saved_root

    def pump(self, win, until, seconds=5):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.app.update()
            time.sleep(0.02)
        self.assertTrue(until(), win.status.cget("text"))

    def window(self, fetch, can=True, download=None):
        import update_ui
        patcher = mock.patch.object(self.updater, "can_self_update", lambda: can)
        patcher.start()
        self.addCleanup(patcher.stop)
        win = update_ui.UpdateWindow(self.app, "0.5.4", popen=lambda cmd: self.started.append(cmd), fetch_json=fetch, download_fn=download)
        self.app._on_close = lambda: self.started.append("closed")
        return win

    def test_newest_version_says_so(self):
        win = self.window(lambda u: release("v0.5.4"))
        self.pump(win, lambda: "newest" in win.status.cget("text"))

    def test_no_internet_says_so_in_words(self):
        def boom(u):
            raise OSError("timed out")
        win = self.window(boom)
        self.pump(win, lambda: "Could not reach GitHub" in win.status.cget("text"))

    def test_update_downloads_checks_and_starts_the_installer(self):
        sums = f"{hashlib.sha256(GOOD).hexdigest()}  ProtoProbe-Setup-9.9.9.exe\n"
        def fake_download(url, dest, progress=None):
            if progress:
                progress(len(GOOD) // 2, len(GOOD))
            with open(dest, "wb") as f:
                f.write(GOOD)
        win = self.window(lambda u: release(), download=fake_download)
        orig = self.updater.download_verified
        with mock.patch.object(self.updater, "download_verified",
                               lambda info, folder, progress=None, **kw: orig(info, tempfile.mkdtemp(), progress, fetch_text=lambda u: sums, **kw)):
            self.pump(win, lambda: str(win.update_btn.cget("state")) == "normal")
            win.update_btn.invoke()
            self.pump(win, lambda: bool(self.started))
        self.assertTrue(self.started[0][0].endswith("ProtoProbe-Setup-9.9.9.exe"))
        self.assertIn("Downloaded", win.status.cget("text"))
        self.assertIn("/SILENT", self.started[0])
        self.assertEqual(self.started[1], "closed")                                    # the app closes so the installer can replace it

    def test_a_copy_that_is_not_the_installed_app_cannot_update_itself(self):
        win = self.window(lambda u: release(), can=False)
        self.pump(win, lambda: "cannot update itself" in win.status.cget("text"))
        self.assertEqual(str(win.update_btn.cget("state")), "disabled")


class StartupNotice(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.pp = pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        import tkinter
        tkinter._default_root = self._saved_root

    def test_a_plain_app_never_asks_the_internet(self):
        import updater
        with mock.patch.object(updater, "check", lambda *a, **k: self.fail("a plain App() must not call GitHub")):
            self.app.enable_update_check()
            self.app.update()

    def test_an_earlier_finding_is_shown_and_an_old_one_is_not(self):
        import prefs
        d = tempfile.mkdtemp()
        self.app.prefs_path = os.path.join(d, "prefs.json")
        data = prefs.load(self.app.prefs_path)
        data.update(last_update_check=time.time(), update_available="v99.0.0")
        prefs.save(self.app.prefs_path, data)
        self.app.enable_update_check()
        self.assertIn("v99.0.0", self.app.status_labels["update"].cget("text"))
        self.assertIn("click here", self.app.status_labels["update"].cget("text"))
        data["update_available"] = "v0.0.1"
        prefs.save(self.app.prefs_path, data)
        self.app.enable_update_check()
        self.assertEqual(self.app.status_labels["update"].cget("text"), "")

    def test_a_newer_version_asks_once_per_start_and_yes_opens_the_update_window(self):
        import prefs
        d = tempfile.mkdtemp()
        self.app.prefs_path = os.path.join(d, "prefs.json")
        data = prefs.load(self.app.prefs_path)
        data.update(last_update_check=time.time(), update_available="v99.0.0")
        prefs.save(self.app.prefs_path, data)
        asked, opened = [], []
        self.app.check_for_updates = lambda: opened.append(1)
        self.app.enable_update_check(popup=lambda text: asked.append(text) or True)
        end = time.time() + 4
        while time.time() < end and not asked:
            self.app.update()
            time.sleep(0.05)
        self.assertEqual(len(asked), 1)
        self.assertIn("v99.0.0", asked[0])
        self.assertEqual(opened, [1])
        self.app._show_update_notice("v99.0.0")                         # shown again in the same run: no second question
        end = time.time() + 2.5
        while time.time() < end:
            self.app.update()
            time.sleep(0.05)
        self.assertEqual(len(asked), 1)

    def test_later_keeps_the_status_text_and_a_plain_app_never_asks(self):
        import prefs
        d = tempfile.mkdtemp()
        self.app.prefs_path = os.path.join(d, "prefs.json")
        data = prefs.load(self.app.prefs_path)
        data.update(last_update_check=time.time(), update_available="v99.0.0")
        prefs.save(self.app.prefs_path, data)
        self.app.check_for_updates = lambda: self.fail("Later must not open the window")
        asked = []
        self.app.enable_update_check(popup=lambda text: asked.append(1) and False)
        end = time.time() + 3
        while time.time() < end and not asked:
            self.app.update()
            time.sleep(0.05)
        self.assertEqual(len(asked), 1)
        self.assertIn("v99.0.0", self.app.status_labels["update"].cget("text"))

    def test_switched_off_in_prefs_stays_quiet(self):
        import prefs
        d = tempfile.mkdtemp()
        self.app.prefs_path = os.path.join(d, "prefs.json")
        data = prefs.load(self.app.prefs_path)
        data.update(update_check=False, update_available="v99.0.0")
        prefs.save(self.app.prefs_path, data)
        self.app.enable_update_check()
        self.assertEqual(self.app.status_labels["update"].cget("text"), "")


if __name__ == "__main__":
    unittest.main()
