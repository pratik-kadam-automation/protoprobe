"""The installer's optional downloads: what the installer script asks for matches what the program can do, and a failing part never raises."""
import os
import re
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import install_components as ic  # noqa: E402

ISS = os.path.join(os.path.dirname(__file__), "..", "packaging", "protoprobe.iss")


class FakeSetup:
    class SetupError(Exception):
        pass

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def setup_nodered(self, base, say):
        self.calls.append("nodered")
        say("fake node-red")
        if self.fail == "nodered":
            raise self.SetupError("no internet")

    def setup_grafana(self, base, say):
        self.calls.append("grafana")
        if self.fail == "grafana":
            raise RuntimeError("boom")


class Install(unittest.TestCase):
    def test_runs_each_part_and_reports(self):
        with tempfile.TemporaryDirectory() as base:
            fake, log = FakeSetup(), []
            r = ic.install(["nodered", "grafana", "bogus"], base, log.append, fake)
            self.assertEqual(r, {"nodered": "ok", "grafana": "ok", "bogus": "unknown component"})
            self.assertEqual(fake.calls, ["nodered", "grafana"])

    def test_a_failure_is_reported_in_words_and_never_raised(self):
        with tempfile.TemporaryDirectory() as base:
            r = ic.install(["nodered", "grafana"], base, lambda t: None, FakeSetup(fail="nodered"))
            self.assertEqual(r["nodered"], "no internet")
            r = ic.install(["grafana"], base, lambda t: None, FakeSetup(fail="grafana"))
            self.assertIn("Unexpected problem", r["grafana"])

    def test_what_is_already_there_is_skipped(self):
        with tempfile.TemporaryDirectory() as base:
            red = os.path.join(base, "tools", "nodered", "node_modules", "node-red")
            os.makedirs(red)
            open(os.path.join(red, "red.js"), "w").close()
            node = os.path.join(base, "tools", "node", "node-v12.22.12-win-x64")    # on Windows Node-RED counts only with the pinned Node.js
            os.makedirs(node)
            open(os.path.join(node, "node.exe"), "w").close()
            fake = FakeSetup()
            self.assertEqual(ic.install(["nodered"], base, lambda t: None, fake), {"nodered": "already there"})
            self.assertEqual(fake.calls, [])

    def test_main_exit_code_and_log(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"PROTOPROBE_HOME": home}
            self.assertEqual(ic.main(["nodered"], env, FakeSetup()), 0)
            self.assertEqual(ic.main(["nodered"], env, FakeSetup(fail="nodered")), 1)
            self.assertTrue(os.path.isfile(os.path.join(home, "lab", "install-components.log")))


class DownloadDeadline(unittest.TestCase):
    def test_a_download_that_takes_too_long_is_stopped_with_a_sentence(self):
        import lab_setup
        from unittest import mock

        class Slow:
            def read(self, n):
                time.sleep(0.05)
                return b"x" * 10
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with mock.patch.object(lab_setup.urllib.request, "urlopen", lambda req, timeout=0: Slow()):
            with self.assertRaises(lab_setup.SetupError) as cm:
                lab_setup.get_bytes("https://nodejs.org/x.zip", deadline_s=0.2)
        self.assertIn("took longer", str(cm.exception))


class InstallerScript(unittest.TestCase):
    def setUp(self):
        with open(ISS, "r", encoding="utf-8") as f:
            self.text = f.read()

    def test_every_run_line_names_a_known_component_that_exists_in_the_script(self):
        names = set(re.findall(r'^Name: "(\w+)"; Description: "[^"]*"; (?:Types|Flags)', self.text, re.M))
        runs = re.findall(r'--install-components (\w+)".*?Components: (\w+)', self.text)
        self.assertEqual(sorted(r[0] for r in runs), ['nodered'])      # Grafana is not fetched by the installer (0.6.17): its download was never verified
        for part, comp in runs:
            self.assertEqual(part, comp)
            self.assertIn(comp, names)

    def test_the_program_files_belong_to_the_required_core_and_downloads_are_not_default(self):
        files = self.text.split("[Files]")[1].split("[Icons]")[0]
        self.assertEqual(files.count("Components: core"), 4)
        self.assertIn("Flags: fixed", self.text)
        for line in self.text.splitlines():
            if line.startswith('Name: "nodered"') or line.startswith('Name: "grafana"'):
                self.assertNotIn("standard", line)                     # not selected by default

    def test_downloads_run_as_the_installing_person(self):
        for line in self.text.splitlines():
            if "--install-components" in line:
                self.assertIn("runasoriginaluser", line)


if __name__ == "__main__":
    unittest.main()
