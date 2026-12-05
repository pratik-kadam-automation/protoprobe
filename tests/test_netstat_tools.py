import unittest
import netstat_tools as ns

WIN = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1032
  TCP    10.0.0.5:50111         10.0.0.31:502          ESTABLISHED     4242
  TCP    10.0.0.5:50112         10.0.0.31:102          SYN_SENT        4242
  TCP    [::1]:49700            [::1]:49701            TIME_WAIT       0
"""
TASKS = '"System","4","Services","0","144 K"\r\n"ProtoProbe.exe","4242","Console","1","90,000 K"\r\n'
SS = """ESTAB  0  0  10.0.0.5:50111  10.0.0.31:502  users:(("python3",pid=77,fd=5))
LISTEN 0  128  0.0.0.0:22  0.0.0.0:*
SYN-SENT 0 1 10.0.0.5:50112 10.0.0.31:102
"""


class Fake:
    def __init__(self, out): self.stdout = out


class Netstat(unittest.TestCase):
    def test_windows_rows_and_names(self):
        def runner(cmd, **kw):
            return Fake(WIN if cmd[0] == "netstat" else TASKS)
        rows, err = ns.read_connections("win32", runner)
        self.assertEqual(err, "")
        self.assertEqual(len(rows), 4)
        r = next(r for r in rows if r["remote"] == "10.0.0.31:502")
        self.assertEqual((r["state"], r["process"]), ("ESTABLISHED", "ProtoProbe.exe"))

    def test_ss_rows(self):
        rows = ns.parse_ss(SS)
        self.assertEqual([r["state"] for r in rows], ["ESTABLISHED", "LISTENING", "SYN_SENT"])
        self.assertEqual(rows[0]["process"], "python3")

    def test_endpoint_split(self):
        self.assertEqual(ns.split_endpoint("[::1]:80"), ("::1", "80"))
        self.assertEqual(ns.split_endpoint("10.0.0.5:502"), ("10.0.0.5", "502"))

    def test_filter_and_verdict(self):
        rows = ns.parse_netstat_windows(WIN)
        self.assertEqual(len(ns.parse_netstat_windows(WIN)), 4)
        self.assertEqual(len([r for r in rows if ns.matches(r, "", "10.0.0.31")]), 2)
        self.assertEqual(len([r for r in rows if ns.matches(r, "syn_sent")]), 1)
        v = ns.plc_verdict(rows, "10.0.0.31")
        self.assertIn("SYN_SENT", v)
        self.assertIn("never answered", v)
        self.assertIn("No TCP connection", ns.plc_verdict(rows, "10.0.0.99"))

    def test_missing_program(self):
        def runner(cmd, **kw):
            raise FileNotFoundError()
        rows, err = ns.read_connections("linux", runner)
        self.assertEqual(rows, [])
        self.assertIn("not found", err)


if __name__ == "__main__":
    unittest.main()
