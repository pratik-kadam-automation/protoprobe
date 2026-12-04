"""updater.py: version compare, picking the release files, the checksum gate. No internet: every network call is a fake."""
import hashlib
import os
import tempfile
import unittest

import updater

GOOD = b"installer bytes"
SUMS = f"{hashlib.sha256(GOOD).hexdigest()}  ProtoProbe-Setup-0.6.0.exe\n{'0' * 64}  ProtoProbe.exe\n"


def release(tag="v0.6.0", setup="ProtoProbe-Setup-0.6.0.exe", host="https://github.com/x/y/releases/download/v0.6.0/"):
    return {"tag_name": tag, "body": "What changed", "assets": [
        {"name": setup, "browser_download_url": host + setup},
        {"name": "SHA256SUMS.txt", "browser_download_url": host + "SHA256SUMS.txt"},
        {"name": "ProtoProbe.exe", "browser_download_url": host + "ProtoProbe.exe"}]}


class TestVersions(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(updater.parse_version("v0.5.4"), (0, 5, 4))
        self.assertIsNone(updater.parse_version("latest"))
        self.assertGreater(updater.parse_version("0.10.0"), updater.parse_version("0.9.9"))   # numbers, not text

    def test_newer_older_same(self):
        self.assertEqual(updater.check("0.5.4", lambda u: release())["tag"], "v0.6.0")
        self.assertIsNone(updater.check("0.6.0", lambda u: release()))
        self.assertIsNone(updater.check("0.7.0", lambda u: release()))


class TestSizes(unittest.TestCase):
    def test_kb_below_a_megabyte_then_mb(self):
        self.assertEqual(updater.format_size(0), "0 KB")
        self.assertEqual(updater.format_size(500), "1 KB")
        self.assertEqual(updater.format_size(812 * 1024), "812 KB")
        self.assertEqual(updater.format_size(25 * 1024 * 1024 + 300000), "25.3 MB")

    def test_progress_text(self):
        self.assertEqual(updater.progress_text(10 * 1024 * 1024, 20 * 1024 * 1024), "50%  (10.0 MB of 20.0 MB)")
        self.assertEqual(updater.progress_text(2048, 0), "2 KB so far")
        self.assertTrue(updater.progress_text(9, 5).startswith("100%"))

    def test_the_release_carries_the_installer_size(self):
        data = release()
        data["assets"][0]["size"] = 26_000_000
        self.assertEqual(updater.latest_release(lambda u: data)["installer_size"], 26_000_000)


class TestRelease(unittest.TestCase):
    def test_missing_files_say_so(self):
        data = release()
        data["assets"] = data["assets"][:1]
        with self.assertRaises(ValueError) as c:
            updater.latest_release(lambda u: data)
        self.assertIn("SHA256SUMS", str(c.exception))

    def test_a_file_from_another_host_is_ignored(self):
        with self.assertRaises(ValueError):
            updater.latest_release(lambda u: release(host="https://evil.example.com/"))
        self.assertTrue(updater._trusted("https://github.com/a/b"))
        self.assertTrue(updater._trusted("https://objects.githubusercontent.com/a"))
        self.assertFalse(updater._trusted("http://github.com/a"))
        self.assertFalse(updater._trusted("https://github.com.evil.example/a"))

    def test_installer_must_match_the_tag(self):
        with self.assertRaises(ValueError):
            updater.latest_release(lambda u: release(setup="ProtoProbe-Setup-0.5.0.exe"))

    def test_bad_tag(self):
        with self.assertRaises(ValueError):
            updater.latest_release(lambda u: release(tag="nightly"))


class TestChecksum(unittest.TestCase):
    def setUp(self):
        self.info = updater.latest_release(lambda u: release())

    def run_download(self, payload, sums=SUMS):
        d = tempfile.mkdtemp()

        def fake_download(url, dest, progress=None):
            with open(dest, "wb") as f:
                f.write(payload)
        return d, lambda: updater.download_verified(self.info, d, download=fake_download, fetch_text=lambda u: sums)

    def test_expected_hash_reads_both_spellings(self):
        self.assertEqual(updater.expected_hash(SUMS, "ProtoProbe-Setup-0.6.0.exe"), hashlib.sha256(GOOD).hexdigest())
        self.assertEqual(updater.expected_hash(("a" * 64) + " *x.exe", "x.exe"), "a" * 64)
        self.assertIsNone(updater.expected_hash(SUMS, "other.exe"))

    def test_good_download_is_returned(self):
        d, go = self.run_download(GOOD)
        path = go()
        self.assertEqual(os.path.basename(path), "ProtoProbe-Setup-0.6.0.exe")
        self.assertTrue(os.path.exists(path))

    def test_wrong_bytes_are_refused_and_deleted(self):
        d, go = self.run_download(b"tampered")
        with self.assertRaises(ValueError):
            go()
        self.assertFalse(os.path.exists(os.path.join(d, "ProtoProbe-Setup-0.6.0.exe")))

    def test_installer_not_listed_in_the_sums_is_refused_before_downloading(self):
        d, go = self.run_download(GOOD, sums=f"{'0' * 64}  ProtoProbe.exe\n")
        with self.assertRaises(ValueError):
            go()
        self.assertFalse(os.listdir(d))

    def test_installer_command_is_a_silent_upgrade_in_place(self):
        cmd = updater.installer_command("setup.exe")
        self.assertEqual(cmd[0], "setup.exe")
        self.assertIn("/SILENT", cmd)
        self.assertIn("/CLOSEAPPLICATIONS", cmd)


if __name__ == "__main__":
    unittest.main()
