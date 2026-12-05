"""Auto-fit and zoom of the main window: the arithmetic, and the App hook (opt-in, so other tests are not resized)."""
import gc
import os
import sys
import tkinter
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import autoscale as a  # noqa: E402


class Maths(unittest.TestCase):
    def test_start_size_fits_the_screen(self):
        self.assertEqual(a.start_geometry(1920, 1080), "1600x950+160+43")
        w, h = [int(v) for v in a.start_geometry(1366, 768).split("+")[0].split("x")]
        self.assertLessEqual(w, 1366)
        self.assertLessEqual(h, 768)
        self.assertGreaterEqual(w, 980)

    def test_small_screen_never_exceeds_the_screen(self):
        w, h = [int(v) for v in a.start_geometry(800, 600).split("+")[0].split("x")]
        self.assertEqual((w, h), (800, 600))

    def test_zoom_grows_with_the_window_and_is_capped(self):
        self.assertEqual(a.zoom_for(1000, 600), 1.0)
        self.assertEqual(a.zoom_for(1200, 760), 1.0)
        self.assertEqual(a.zoom_for(1500, 950), 1.25)
        self.assertEqual(a.zoom_for(3840, 2160), 1.35)
        self.assertEqual(a.zoom_for(4000, 700), 1.0)                # the smaller side decides

    def test_small_changes_do_not_re_zoom(self):
        self.assertFalse(a.worth_changing(1.0, 1.0))
        self.assertTrue(a.worth_changing(1.0, 1.05))


class OnTheApp(unittest.TestCase):
    def test_zoom_follows_the_window_and_is_off_by_default(self):
        import protoprobe as pp
        old = tkinter._default_root
        tkinter._default_root = None
        try:
            app = pp.App()
        except tkinter.TclError as exc:
            tkinter._default_root = old
            self.skipTest(str(exc))
        try:
            self.assertFalse(hasattr(app, "_autoscale"))            # not resized unless main() opts in
            app.enable_autoscale()
            base = app._base_scaling
            app.apply_zoom(1900, 1000)                              # sizes given: a CI runner's small screen would not let the window grow
            self.assertGreater(app._zoom, 1.0)
            # Tk stores scaling as whole pixels per inch (Windows runner: 1.7367 became 1.7329), so allow 1 %
            want = base * app._zoom
            self.assertAlmostEqual(float(app.tk.call("tk", "scaling")), want, delta=want * 0.01)
            app.apply_zoom(1000, 640)
            self.assertEqual(app._zoom, 1.0)
        finally:
            app.destroy()
            gc.collect()
            tkinter._default_root = old


if __name__ == "__main__":
    unittest.main()
