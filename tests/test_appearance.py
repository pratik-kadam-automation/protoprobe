"""Window transparency and typeface: clamped, applied, remembered; the dark glass scheme exists."""
import gc
import os
import tempfile
import unittest

import appearance
import prefs
import protoprobe
import themes


class Clamp(unittest.TestCase):
    def test_opacity_is_clamped_and_junk_is_solid(self):
        self.assertEqual(appearance.clamp_opacity(0.1), 0.5)
        self.assertEqual(appearance.clamp_opacity(3), 1.0)
        self.assertEqual(appearance.clamp_opacity(0.8), 0.8)
        for junk in (None, "x", float("nan")):
            self.assertEqual(appearance.clamp_opacity(junk), 1.0)

    def test_glass_dark_is_a_dark_scheme(self):
        self.assertTrue(themes.PALETTES["glass_dark"]["dark"])


class OnAnApp(unittest.TestCase):
    def setUp(self):
        self.app = protoprobe.App()
        self.app.withdraw()
        self.dir = tempfile.mkdtemp()
        self.app.prefs_path = os.path.join(self.dir, "prefs.json")

    def tearDown(self):
        self.app.destroy()
        gc.collect()

    def test_opacity_is_applied_and_remembered(self):
        self.app.set_opacity(0.8)
        self.assertEqual(self.app.opacity, 0.8)
        self.assertEqual(prefs.load(self.app.prefs_path)["opacity"], 0.8)

    def test_font_change_is_applied_and_remembered_and_unknown_is_ignored(self):
        before = themes.FONT_FAMILY
        have = appearance.installed_fonts(self.app)
        if have:
            used = self.app.set_font(have[0])
            self.assertEqual(used, have[0])
            self.assertEqual(prefs.load(self.app.prefs_path)["font_family"], have[0])
        self.assertEqual(appearance.apply_font(self.app, "No Such Font 123"), themes.FONT_FAMILY)
        themes.FONT_FAMILY = protoprobe.ui_style.FONT = before

    def test_glass_dark_applies(self):
        self.app.apply_palette("glass_dark")
        self.assertEqual(self.app.palette_key, "glass_dark")


if __name__ == "__main__":
    unittest.main()
