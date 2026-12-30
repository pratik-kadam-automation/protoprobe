"""'Set up for me' for the Test lab: checksums, safe unzip, the Node.js / Node-RED / Grafana steps with a fake network and fake child programs."""
import hashlib
import io
import os
import tempfile
import unittest
import zipfile

import lab_setup as ls


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class Checks(unittest.TestCase):
    def test_checksum_forms_and_refusals(self):
        data = b"abc"
        h = hashlib.sha256(data).hexdigest()
        ls.check_sha256(data, f"{h}  file.zip\n{'0' * 64}  other.zip\n", "file.zip")
        ls.check_sha256(data, h + "\n", "file.zip")                       # a single-hash .sha256 file
        for bad in ("", f"{'0' * 64}  file.zip", f"{h}  other.zip", "nonsense"):
            with self.assertRaises(ls.SetupError, msg=bad):
                ls.check_sha256(data, bad, "file.zip")

    def test_unzip_refuses_a_file_outside_its_folder(self):
        with tempfile.TemporaryDirectory() as d:
            z = os.path.join(d, "x.zip")
            with open(z, "wb") as f:
                f.write(make_zip({"../evil.txt": "x"}))
            with self.assertRaises(ls.SetupError):
                ls.safe_extract(z, os.path.join(d, "out"))
            self.assertFalse(os.path.exists(os.path.join(d, "evil.txt")))

    def test_only_known_hosts_are_downloaded_from(self):
        with self.assertRaises(ls.SetupError):
            ls.get_bytes("https://example.com/x.zip")
        with self.assertRaises(ls.SetupError):
            ls.get_bytes("http://nodejs.org/dist/x.zip")                    # not https


class NodeAndRed(unittest.TestCase):
    def fake_net(self, node_zip):
        name = "node-v12.22.12-win-x64.zip"
        sums = f"{hashlib.sha256(node_zip).hexdigest()}  {name}\n"

        def fetch(url, timeout=30):
            if url.endswith("SHASUMS256.txt"):
                return sums.encode()
            if url.endswith(name):
                return node_zip
            raise ls.SetupError("unexpected " + url)
        return fetch

    def test_windows_downloads_the_pinned_node_checks_and_unpacks_it(self):
        z = make_zip({"node-v12.22.12-win-x64/node.exe": "MZ", "node-v12.22.12-win-x64/node_modules/npm/bin/npm-cli.js": "//"})
        with tempfile.TemporaryDirectory() as d:
            calls = []

            def run(cmd, cwd, env=None):
                calls.append(cmd)
                red = os.path.join(d, "tools", "nodered", "node_modules", "node-red")
                os.makedirs(red, exist_ok=True)
                open(os.path.join(red, "red.js"), "w").close()
                return 0, ""
            node = ls.setup_nodered(d, fetch=self.fake_net(z), run=run, which=lambda n: r"C:\nodejs\node.exe", platform="win32")   # the PC's own node is not used
            self.assertTrue(node.endswith("node.exe") and os.path.exists(node))
            self.assertEqual(calls[0][0], node)
            self.assertTrue(calls[0][1].endswith("npm-cli.js"))
            self.assertIn("node-red@2.2.3", calls[0])
            self.assertTrue(ls.lab_red_js(d, "win32"))
            self.assertFalse(os.path.exists(os.path.join(d, "tools", "downloads", "node-v12.22.12-win-x64.zip")))   # the download is removed

    def test_a_wrong_checksum_deletes_the_download_and_installs_nothing(self):
        z = make_zip({"node-v12.22.12-win-x64/node.exe": "MZ"})
        net = self.fake_net(z)

        def tampered(url, timeout=30):
            return b"tampered" if url.endswith(".zip") else net(url)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ls.SetupError) as cm:
                ls.setup_nodered(d, fetch=tampered, run=lambda *a, **k: (0, ""), which=lambda n: None, platform="win32")
            self.assertIn("checksum", str(cm.exception))
            self.assertFalse(ls.lab_node(d))
            self.assertEqual(os.listdir(os.path.join(d, "tools", "downloads")), [])

    def test_a_newer_node_from_an_earlier_setup_does_not_count(self):
        with tempfile.TemporaryDirectory() as d:
            for rel in (("node", "node-v26.15.1-win-x64", "node.exe"), ("nodered", "node_modules", "node-red", "red.js")):
                os.makedirs(os.path.join(d, "tools", *rel[:-1]))
                open(os.path.join(d, "tools", *rel), "w").close()
            self.assertEqual(ls.lab_node(d), "")
            self.assertEqual(ls.lab_red_js(d, "win32"), "")                    # so Set up for me is offered again
            self.assertTrue(ls.lab_red_js(d, "linux"))

    def test_elsewhere_without_node_says_to_install_it(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ls.SetupError) as cm:
                ls.setup_nodered(d, which=lambda n: None, platform="linux")
            self.assertIn("Install Node.js", str(cm.exception))

    def test_npm_failure_shows_its_output(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ls.SetupError) as cm:
                ls.setup_nodered(d, run=lambda *a, **k: (1, "ENOTFOUND registry"), which=lambda n: "/usr/bin/" + n, platform="linux")
            self.assertIn("ENOTFOUND registry", str(cm.exception))


class Grafana(unittest.TestCase):
    def test_download_checked_against_the_published_checksum(self):
        z = make_zip({"grafana-v11.3.0/bin/grafana-server.exe": "MZ"})
        name = "grafana-11.3.0.windows-amd64.zip"

        def fetch(url, timeout=30):
            return z if url.endswith(".zip") else (hashlib.sha256(z).hexdigest() + "\n").encode()
        with tempfile.TemporaryDirectory() as d:
            exe = ls.setup_grafana(d, fetch=fetch, platform="win32")
            self.assertTrue(exe.endswith(os.path.join("bin", "grafana-server.exe")))
            self.assertEqual(ls.lab_grafana(d), exe)
            bad = lambda url, timeout=30: z if url.endswith(".zip") else (b"0" * 64)
            shutil_rm = __import__("shutil").rmtree
            shutil_rm(os.path.join(d, "tools", "grafana"))
            with self.assertRaises(ls.SetupError):
                ls.setup_grafana(d, fetch=bad, platform="win32")
            self.assertFalse(ls.lab_grafana(d))

    def test_a_missing_file_is_said_in_words(self):
        import urllib.error

        def gone(url, timeout=30):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ls.SetupError) as cm:
                ls.setup_grafana(d, fetch=gone, platform="win32")
            self.assertIn("could not download", str(cm.exception))

    def test_not_windows_points_to_the_official_installer(self):
        with self.assertRaises(ls.SetupError):
            ls.setup_grafana(tempfile.gettempdir(), platform="linux")


if __name__ == "__main__":
    unittest.main()
