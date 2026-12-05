import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import http.server
import socketserver

import capture
import tshark_live as tl

REAL = shutil.which("tshark")
LINE_NEW = "    4 0.000067753    10.0.0.5 → 10.0.0.31    HTTP 143 GET / HTTP/1.1 "
LINE_OLD = "  7 1.500000 10.0.0.31 -> 10.0.0.5 TCP 66 502 → 50111 [ACK] Seq=1 Ack=1"


class Parse(unittest.TestCase):
    def test_lines(self):
        p = tl.parse_line(LINE_NEW)
        self.assertEqual((p["no"], p["src"], p["dst"], p["proto"], p["length"]), (4, "10.0.0.5", "10.0.0.31", "HTTP", 143))
        self.assertEqual(p["info"], "GET / HTTP/1.1")
        self.assertEqual(tl.parse_line(LINE_OLD)["dst"], "10.0.0.5")
        self.assertIsNone(tl.parse_line("Capturing on 'Wi-Fi'"))
        self.assertIn("HTTP", tl.format_line(tl.parse_line(LINE_NEW)))

    def test_command(self):
        cmd = tl.build_command("tshark", "5", "x.pcap", "10.0.0.31")
        self.assertEqual(cmd[:4], ["tshark", "-i", "5", "-n"])
        self.assertEqual(cmd[-2:], ["-f", "host 10.0.0.31"])
        self.assertNotIn("-f", tl.build_command("tshark", "5", "x.pcap"))
        for bad in ("", "Wi-Fi", "5; calc", None):
            with self.assertRaises(ValueError):
                tl.build_command("tshark", bad, "x.pcap")
        with self.assertRaises(ValueError):
            tl.build_command("tshark", "5", "x.pcap", "10.0.0.999")
        with self.assertRaises(ValueError):
            tl.build_command("tshark", "5", "x.pcap", "10.0.0.1 or tcp")


class FakeProc:
    def __init__(self, out, err, code=None):
        import io
        self.stdout, self.stderr, self._code = io.StringIO(out), io.StringIO(err), code
        self.terminated = False

    def poll(self): return self._code
    def terminate(self): self.terminated, self._code = True, 0
    def wait(self, timeout=None): return 0
    def kill(self): pass


class Live(unittest.TestCase):
    def test_fake_process_lines_and_failure(self):
        proc = FakeProc(LINE_NEW + "\n" + "garbage\n" + LINE_OLD + "\n", "tshark: You don't have permission to capture on that device\n", code=1)
        cap = tl.LiveCapture("tshark", "5", "x.pcap", "", popen=lambda *a, **k: proc)
        self.assertEqual(cap.start(), "")
        for t in cap._threads:
            t.join(2)
        self.assertEqual(cap.lines.qsize(), 2)
        self.assertIn("administrator", cap.failure())

    def test_start_error_is_words(self):
        def boom(*a, **k): raise OSError("no such file")
        self.assertIn("could not be started", tl.LiveCapture("tshark", "5", "x.pcap", popen=boom).start())

    def test_stop_terminates(self):
        proc = FakeProc("", "")
        cap = tl.LiveCapture("tshark", "5", "x.pcap", popen=lambda *a, **k: proc)
        cap.start()
        cap.stop()
        self.assertTrue(proc.terminated)


@unittest.skipUnless(REAL and sys.platform.startswith("linux") and os.geteuid() == 0, "needs real tshark and root on Linux")
class RealTshark(unittest.TestCase):
    def test_loopback_capture_then_own_verdict(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            def log_message(self, *a): pass
        srv = socketserver.TCPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        d = tempfile.mkdtemp()
        pcap = os.path.join(d, "c.pcap")
        out = subprocess.run([REAL, "-D"], capture_output=True, text=True).stdout
        import wireshark_tools as wt
        num = wt.resolve_interface("Loopback: lo", wt.parse_interfaces(out)) or next(i["number"] for i in wt.parse_interfaces(out) if i["device"] == "lo")
        cap = tl.LiveCapture(REAL, num, pcap, "127.0.0.1")
        cap.cmd[cap.cmd.index("-f") + 1] = f"tcp port {srv.server_address[1]}"        # loopback: a port filter, host would match everything
        self.assertEqual(cap.start(), "")
        time.sleep(1.5)
        subprocess.run(["curl", "-s", f"http://127.0.0.1:{srv.server_address[1]}/"], capture_output=True)
        time.sleep(1.0)
        cap.stop()
        srv.shutdown()
        self.assertGreater(cap.lines.qsize(), 3)
        packets, skipped, error = capture.load_capture(pcap)
        self.assertEqual(error, "")
        self.assertGreater(len(packets), 3)


if __name__ == "__main__":
    unittest.main()
