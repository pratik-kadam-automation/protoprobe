"""wireshark_tools: finding Wireshark and building the command (argument lists only; nothing is started)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import wireshark_tools as w  # noqa: E402


class Tests(unittest.TestCase):
    def test_finds_it_on_path_or_in_program_files(self):
        self.assertEqual(w.find_wireshark(which=lambda n: "/x/wireshark"), "/x/wireshark")
        env = {"ProgramFiles": "P", "ProgramFiles(x86)": "Q"}
        self.assertEqual(w.candidate_paths("win32", env), [os.path.join("P", "Wireshark", "Wireshark.exe"), os.path.join("Q", "Wireshark", "Wireshark.exe")])
        self.assertIsNone(w.find_wireshark(which=lambda n: None, exists=lambda p: False, platform="win32", env=env))

    def test_command_uses_only_manual_options_and_an_argument_list(self):
        self.assertEqual(w.build_command("W", "Ethernet 2", "192.168.7.5"), ["W", "-i", "Ethernet 2", "-k", "-f", "host 192.168.7.5"])
        self.assertEqual(w.build_command("W"), ["W"])
        with self.assertRaises(ValueError):
            w.build_command("W", "bad\nname", "")
        with self.assertRaises(ValueError):
            w.build_command("W", "Ethernet", "1.2.3.4; calc")
        with self.assertRaises(ValueError):
            w.build_command("W", "Ethernet", "999.1.1.1")

    def test_launch_says_where_to_get_it_when_missing_and_starts_it_when_there(self):
        ok, msg = w.launch("Ethernet", "10.0.0.5", finder=lambda: None)
        self.assertFalse(ok)
        self.assertIn("wireshark.org", msg)
        seen = []
        ok, msg = w.launch("Ethernet", "10.0.0.5", finder=lambda: "W", popen=lambda cmd, **k: seen.append(cmd))
        self.assertTrue(ok)
        self.assertEqual(seen, [["W", "-i", "Ethernet", "-k", "-f", "host 10.0.0.5"]])

        def boom(cmd, **k):
            raise OSError("denied")
        self.assertFalse(w.launch("", "", finder=lambda: "W", popen=boom)[0])

    LISTING = r"""1. \Device\NPF_{00000000-0000-0000-0000-000000000001} (Local Area Connection* 10)
4. \Device\NPF_{00000000-0000-0000-0000-000000000004} (Bluetooth Network Connection)
5. \Device\NPF_{00000000-0000-0000-0000-000000000005} (Wi-Fi)
7. \Device\NPF_{00000000-0000-0000-0000-000000000007} (Local Area Connection* 1)
9. \Device\NPF_{00000000-0000-0000-0000-000000000009} (Local Area Connection)
10. \Device\NPF_Loopback (Adapter for loopback traffic capture)
12. \Device\NPF_{00000000-0000-0000-0000-000000000012} (Ethernet)
13. etwdump (Event Tracing for Windows (ETW) reader)
"""

    def test_the_interface_list_of_a_real_laptop_is_read_and_matched_exactly(self):
        ifs = w.parse_interfaces(self.LISTING)
        self.assertEqual(len(ifs), 8)
        self.assertEqual((ifs[2]["number"], ifs[2]["name"]), ("5", "Wi-Fi"))
        self.assertEqual(w.resolve_interface("Wi-Fi", ifs), "5")
        self.assertEqual(w.resolve_interface("ethernet", ifs), "12")                       # case does not matter
        self.assertEqual(w.resolve_interface("Local Area Connection", ifs), "9")           # not the '* 1' one
        self.assertEqual(w.resolve_interface("Local Area Connection* 1", ifs), "7")
        self.assertIsNone(w.resolve_interface("Nope", ifs))
        self.assertIsNone(w.resolve_interface("", ifs))

    def test_launch_passes_wiresharks_own_number(self):
        seen = []
        ok, msg = w.launch("Wi-Fi", "10.0.0.5", finder=lambda: "W", popen=lambda cmd, **k: seen.append(cmd), interfaces_fn=lambda: w.parse_interfaces(self.LISTING))
        self.assertTrue(ok)
        self.assertEqual(seen, [["W", "-i", "5", "-k", "-f", "host 10.0.0.5"]])
        seen.clear()
        ok, msg = w.launch("Unknown", "", finder=lambda: "W", popen=lambda cmd, **k: seen.append(cmd), interfaces_fn=lambda: [])
        self.assertTrue(ok)
        self.assertEqual(seen, [["W", "-i", "Unknown", "-k"]])
        self.assertIn("pick the adapter in Wireshark", msg)


if __name__ == "__main__":
    unittest.main()
