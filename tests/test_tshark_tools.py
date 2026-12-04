"""tshark_tools: finding tshark, building a safe command, and reporting without a real tshark (fake runner)."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tshark_tools as t  # noqa: E402


class Find(unittest.TestCase):
    def test_path_then_installer_folder(self):
        self.assertEqual(t.find_tshark(which=lambda n: "/x/tshark", exists=lambda p: False), "/x/tshark")
        got = t.find_tshark(which=lambda n: None, exists=lambda p: p.endswith("tshark.exe"), platform="win32", env={"ProgramFiles": "C:\\PF"})
        self.assertTrue(got.endswith("tshark.exe") and "Wireshark" in got)
        self.assertIsNone(t.find_tshark(which=lambda n: None, exists=lambda p: False, platform="win32", env={}))


class Command(unittest.TestCase):
    def test_documented_options_only(self):
        cmd = t.build_command("tshark", "c.pcap", "tcp.port==5006,mbtcp", "ip.addr==10.0.0.9")
        self.assertEqual(cmd[:6], ["tshark", "-r", "c.pcap", "-q", "-n", "-z"])
        self.assertIn("expert", cmd)
        self.assertIn("conv,tcp", cmd)
        self.assertEqual(cmd[cmd.index("-d") + 1], "tcp.port==5006,mbtcp")
        self.assertEqual(cmd[cmd.index("-Y") + 1], "ip.addr==10.0.0.9")

    def test_bad_decode_as_is_refused(self):
        for bad in ("5006,mbtcp", "tcp.port==5006", "tcp.port==5006,mb;tcp", "tcp.port==x,s7"):
            with self.assertRaises(ValueError):
                t.build_command("tshark", "c.pcap", bad)
        self.assertNotIn("-d", t.build_command("tshark", "c.pcap", " "))


class Analyse(unittest.TestCase):
    def test_missing_tshark_says_what_to_do(self):
        text, err = t.analyse("c.pcap", tshark=None, runner=None) if t.find_tshark() is None else ("", "skip")
        if err != "skip":
            self.assertIn("not installed", err)

    def test_output_and_errors(self):
        ok = lambda cmd, **kw: SimpleNamespace(stdout="Expert Info ...", stderr="", returncode=0)
        self.assertEqual(t.analyse("c.pcap", tshark="tshark", runner=ok), ("Expert Info ...", ""))
        bad = lambda cmd, **kw: SimpleNamespace(stdout="", stderr="the file is not a capture", returncode=2)
        text, err = t.analyse("c.pcap", tshark="tshark", runner=bad)
        self.assertEqual(text, "")
        self.assertIn("not a capture", err)

        def boom(cmd, **kw):
            raise OSError("no such file")
        self.assertIn("could not run", t.analyse("c.pcap", tshark="tshark", runner=boom)[1])
        self.assertIn("Decode As", t.analyse("c.pcap", tshark="tshark", decode_as="oops", runner=ok)[1])


if __name__ == "__main__":
    unittest.main()
