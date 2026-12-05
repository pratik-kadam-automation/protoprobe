"""The phone page server, with real sockets on this machine: token, network check, saving into the visit folder, size cap, events, notes, stop."""
import http.client
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import phone_server as ps  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "visit", "day")
        os.makedirs(self.root)
        self.files, self.events = [], []
        self.srv = ps.PhoneServer(lambda: self.root, lambda *a: self.files.append(a), lambda *a: self.events.append(a), host="127.0.0.1", max_file_mb=1, now=lambda: 1700000000)
        self.port = self.srv.start()

    def tearDown(self):
        self.srv.stop()
        self.tmp.cleanup()

    def call(self, method, path, body=None, token=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        sep = "&" if "?" in path else "?"
        c.request(method, path + (f"{sep}t={self.srv.token}" if token else ""), body=body, headers={"Content-Length": str(len(body))} if body is not None else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data


class Server(Base):
    def test_page_and_status_need_the_token(self):
        self.assertEqual(self.call("GET", "/", token=False)[0], 403)
        self.assertEqual(self.call("GET", "/api/status", token=False)[0], 403)
        code, html = self.call("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"ProtoProbe phone page", html)
        self.assertNotIn(b"http://", html)                                    # nothing is loaded from the internet

    def test_a_file_is_saved_by_kind_with_its_label(self):
        code, data = self.call("POST", "/api/file?label=hmi_running&name=IMG_1.jpg", b"jpegbytes")
        self.assertEqual(code, 200)
        saved = os.path.join(self.root, "photos", json.loads(data)["saved"])
        self.assertTrue(os.path.isfile(saved))
        self.assertTrue(os.path.basename(saved).startswith("hmi_running_"))
        self.assertEqual(open(saved, "rb").read(), b"jpegbytes")
        self.assertEqual(self.files[0][1:3], ("photos", "hmi_running"))
        self.call("POST", "/api/file?label=alarm&name=clip.mp4", b"vid")
        self.assertTrue(os.listdir(os.path.join(self.root, "clips")))
        st = json.loads(self.call("GET", "/api/status")[1])
        self.assertEqual(st["kinds"], {"photos": 1, "clips": 1})
        self.assertIn("a photo of the HMI right after it stops", st["wanted"])
        self.assertNotIn("a photo of the HMI while the machine runs", st["wanted"])

    def test_a_name_cannot_climb_out_of_the_folder_and_a_label_is_cleaned(self):
        code, data = self.call("POST", "/api/file?label=../../x&name=../../evil.jpg", b"x")
        self.assertEqual(code, 200)
        saved = json.loads(data)["saved"]
        self.assertNotIn("..", saved)
        self.assertTrue(saved.startswith("other_"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil.jpg")))

    def test_too_big_and_cut_off_uploads_are_refused_and_leave_nothing(self):
        self.assertEqual(self.call("POST", "/api/file?name=a.mp4", b"x" * (2 * 1024 * 1024))[0], 413)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", f"/api/file?t={self.srv.token}&name=cut.jpg")
        c.putheader("Content-Length", "1000")
        c.endheaders()
        c.send(b"only a little")
        c.sock.shutdown(1)
        r = c.getresponse()
        self.assertEqual(r.status, 400)
        c.close()
        left = [f for d, _, fs in os.walk(self.root) for f in fs]
        self.assertEqual(left, [])

    def test_no_visit_folder_gives_a_clear_answer(self):
        self.root = ""
        code, data = self.call("POST", "/api/file?name=a.jpg", b"x")
        self.assertEqual(code, 409)
        self.assertIn("visit folder", json.loads(data)["error"])

    def test_events_and_notes(self):
        self.assertEqual(self.call("POST", "/api/event", json.dumps({"what": "Stop"}).encode())[0], 200)
        self.assertEqual(self.events[0][0], "Stop")
        self.assertEqual(self.call("POST", "/api/event", json.dumps({"what": "Nonsense"}).encode())[0], 400)
        code, data = self.call("POST", "/api/note", json.dumps({"text": "alarm 12 = door open", "label": "alarm"}).encode())
        self.assertEqual(code, 200)
        self.assertEqual(open(os.path.join(self.root, "logs", json.loads(data)["saved"]), encoding="utf-8").read().strip(), "alarm 12 = door open")
        self.assertEqual(self.call("POST", "/api/note", json.dumps({"text": "  "}).encode())[0], 400)

    def test_nothing_can_be_downloaded(self):
        self.call("POST", "/api/file?name=a.jpg", b"x")
        self.assertEqual(self.call("GET", "/photos/a.jpg")[0], 404)
        self.assertEqual(self.call("GET", "/../../etc/passwd")[0], 404)


class Outsiders(unittest.TestCase):
    def test_a_client_outside_the_private_ranges_is_refused(self):
        srv = ps.PhoneServer(lambda: "", host="127.0.0.1", allow=lambda host: False)
        port = srv.start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", f"/?t={srv.token}")
            self.assertEqual(c.getresponse().status, 403)
        finally:
            srv.stop()

    def test_private_ranges(self):
        for ok in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "127.0.0.1", "169.254.1.1"):
            self.assertTrue(ps.is_private(ok), ok)
        for bad in ("8.8.8.8", "1.1.1.1", "not an ip", ""):
            self.assertFalse(ps.is_private(bad), bad)

    def test_addresses_for_the_qr_code(self):
        urls = ps.lan_urls([("10.8.0.6", "255.255.255.0"), ("192.168.43.10", "255.255.255.0"), ("169.254.5.5", "255.255.0.0"), ("8.8.8.8", "255.0.0.0")], 8123, "tok")
        self.assertEqual(urls, ["http://192.168.43.10:8123/?t=tok", "http://10.8.0.6:8123/?t=tok"])


class Life(unittest.TestCase):
    def test_stop_closes_the_port(self):
        srv = ps.PhoneServer(lambda: "", host="127.0.0.1")
        port = srv.start()
        self.assertTrue(srv.running())
        srv.stop()
        self.assertFalse(srv.running())
        with self.assertRaises(OSError):
            http.client.HTTPConnection("127.0.0.1", port, timeout=2).request("GET", "/")


if __name__ == "__main__":
    unittest.main()
