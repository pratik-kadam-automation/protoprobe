"""Tests of drop_client.py against a small fake of the drop box server (the contract drop-api/0), on a local port. Synthetic data only. Nothing here touches a real server."""
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import drop_client as dc  # noqa: E402

TOKEN_OK = "T-ok"


def make_pass(vis="VIS-ABC123", dev="LT-1", exp=None):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return b({"alg": "HS256", "typ": "JWT"}) + "." + b({"iss": "drop", "vis": vis, "dev": dev, "role": "laptop", "exp": int(exp or time.time() + 5 * 86400)}) + ".sig"


class FakeServer:
    """Items by client id; the same rules as the real server: exact offsets, hash check at the end, a known id is a no-op, notes are idempotent."""
    def __init__(self):
        self.items, self.notes, self.calls = {}, {}, []
        self.phones_made, self.no_phone_host = 0, False
        self.review = None
        self.laptop_secret, self.laptop_visits, self.laptop_status, self.issued = "lk_" + "a" * 43, [], 201, set()
        self.request_state, self.requests = "none", []
        self.fail_next = []                    # [(path-prefix, status, body)] answered once, in order
        self.visit_ends = None
        self.token = None
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _send(self, code, obj, extra=None):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(b)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n) if n else b""

            def _go(self):
                u = urlparse(self.path)
                raw = self._body()
                outer.calls.append((self.command, u.path))
                if u.path == "/drop/v1/ping":
                    return self._send(200, {"ok": True, "now_ms": int(time.time() * 1000)})
                if self.command == "POST" and u.path == "/drop/v1/laptop/visit":
                    if self.headers.get("Authorization") != "Laptop " + outer.laptop_secret:
                        return self._send(401, {"ok": False, "error": "This laptop is not enrolled."})
                    if outer.laptop_status != 201:
                        return self._send(outer.laptop_status, {"ok": False, "error": "This laptop was switched off by the dashboard."})
                    outer.laptop_visits.append(json.loads(raw or b"{}"))
                    code = "VIS-LAP%03d" % len(outer.laptop_visits)
                    tok = make_pass(vis=code, exp=time.time() + 6 * 86400 + len(outer.laptop_visits))
                    outer.issued.add(tok)
                    return self._send(201, {"ok": True, "visit": {"code": code, "ends_at": "2030-01-01T00:00:00.000Z"}, "token": tok})
                got = (self.headers.get("Authorization") or "")[7:]
                if got not in outer.issued and self.headers.get("Authorization") != "Bearer " + (outer.token or TOKEN_OK):
                    return self._send(401, {"ok": False, "error": "A valid pass is required."})
                for i, (prefix, code, body) in enumerate(outer.fail_next):
                    if u.path.startswith(prefix):
                        outer.fail_next.pop(i)
                        return self._send(code, body, {"Retry-After": "7"} if code == 429 else None)
                seg = u.path.split("/")[3:]
                if self.command == "GET" and seg == ["me"]:
                    return self._send(200, {"ok": True, "visit_ends_at": outer.visit_ends or "2020-01-01T00:00:00.000Z"})
                if self.command == "GET" and seg == ["review"]:
                    return self._send(200, {"ok": True, "review": outer.review, "request": {"state": outer.request_state, "requested_at": None}})
                if self.command == "POST" and seg == ["review", "request"]:
                    outer.requests.append(json.loads(raw or b"{}"))
                    already = outer.request_state == "asked"
                    outer.request_state = "asked"
                    return self._send(200, {"ok": True, "already": already, "request": {"state": "asked"}})
                if self.command == "POST" and seg == ["phones"]:
                    if outer.no_phone_host:
                        return self._send(200, {"ok": True, "token": "PT", "dev": "PH-1", "page_url": None})
                    b = json.loads(raw or b"{}")
                    outer.phones_made += 1
                    dev = b.get("dev") or "PH-%d" % outer.phones_made
                    return self._send(200, {"ok": True, "dev": dev, "page_url": "https://drop.example.test/m/#t=" + make_pass(dev=dev, exp=time.time() + 3 * 86400 + outer.phones_made)})
                if self.command == "POST" and seg == ["renew"]:
                    return self._send(200, {"ok": True, "token": "T-new"})
                if self.command == "POST" and seg == ["items"]:
                    b = json.loads(raw)
                    it = outer.items.get(b["client_id"])
                    if it and it["status"] == "complete":
                        return self._send(200, {"ok": True, "status": "complete"})
                    if it:
                        return self._send(200, {"ok": True, "status": "partial", "received": len(it["data"])})
                    outer.items[b["client_id"]] = {"meta": b, "data": b"", "status": "receiving"}
                    return self._send(201, {"ok": True, "status": "partial", "received": 0, "chunk_size": 2097152})
                if self.command == "PUT" and seg[0] == "items" and seg[2] == "chunks":
                    it = outer.items.get(seg[1])
                    off = int(parse_qs(u.query)["offset"][0])
                    if off != len(it["data"]):
                        return self._send(409, {"ok": False, "error": "offset", "received": len(it["data"])})
                    it["data"] += raw
                    return self._send(200, {"ok": True, "received": len(it["data"])})
                if self.command == "POST" and seg[0] == "items" and seg[2] == "complete":
                    it = outer.items.get(seg[1])
                    want = json.loads(raw)["sha256"]
                    if len(it["data"]) != it["meta"]["size"]:
                        return self._send(409, {"ok": False, "error": "incomplete", "received": len(it["data"])})
                    if hashlib.sha256(it["data"]).hexdigest() != want:
                        it["data"] = b""
                        return self._send(422, {"ok": False, "error": "hash"})
                    it["status"] = "complete"
                    return self._send(200, {"ok": True, "status": "complete"})
                if self.command == "POST" and seg == ["notes"]:
                    b = json.loads(raw)
                    if b["client_id"] in outer.notes:
                        return self._send(200, {"ok": True, "status": "complete"})
                    outer.notes[b["client_id"]] = b
                    return self._send(201, {"ok": True, "status": "complete"})
                return self._send(404, {"ok": False, "error": "Not found."})

            do_GET = do_POST = do_PUT = _go

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "visit")
        for s in dc.FOLDERS:
            os.makedirs(os.path.join(self.root, s))
        self.srv = FakeServer()
        self.addCleanup(self.srv.close)
        self.box = dc.Outbox(os.path.join(self.root, dc.OUTBOX_FILE))
        self.addCleanup(self.box.close)
        self.now = [1000.0]
        self.api = dc.Api(self.srv.url, lambda: TOKEN_OK, timeout=5)
        self.sender = dc.Sender(self.api, self.box, chunk=1000, clock=lambda: self.now[0])

    def put(self, sub, name, data, age=60):
        p = os.path.join(self.root, sub, name)
        with open(p, "wb") as f:
            f.write(data)
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def drain(self, limit=200):
        words = []
        for _ in range(limit):
            w = self.sender.step()
            words.append(w)
            if w in ("idle", "blocked", "offline", "failed"):
                break
        return words


class Address(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(dc.normalise_url("drop.example.test:8443"), "https://drop.example.test:8443")
        self.assertEqual(dc.normalise_url("https://Drop.Example.test/"), "https://drop.example.test")
        self.assertEqual(dc.normalise_url("http://127.0.0.1:3100"), "http://127.0.0.1:3100")
        for bad in ("", "http://drop.example.test", "https://x/path", "ftp://x", "https://a b"):
            with self.assertRaises(ValueError, msg=bad):
                dc.normalise_url(bad)

    def test_pass_text(self):
        self.assertIn("ends in 5.0 days", dc.pass_text(make_pass(exp=2000 + 5 * 86400), now=2000))
        self.assertIn("has ended", dc.pass_text(make_pass(exp=1000), now=2000))
        self.assertEqual(dc.pass_text("garbage"), "not a visit pass")
        self.assertEqual(dc.decode_pass("a.b.c"), {})


class Sending(Base):
    def test_a_file_goes_in_chunks_and_arrives_whole(self):
        data = os.urandom(3500)
        self.put("clips", "video_running_101010_clip.mp4", data)
        self.assertEqual(dc.scan_visit(self.box, self.root), 1)
        words = self.drain()
        self.assertEqual(words[-1], "idle")
        (it,) = self.srv.items.values()
        self.assertEqual(it["data"], data)
        self.assertEqual(it["status"], "complete")
        self.assertEqual(it["meta"]["label"], "video_running")
        self.assertEqual(self.box.counts()["done"], 1)
        self.assertEqual(self.box.counts()["bytes_left"], 0)

    def test_scan_queues_once_skips_unsettled_and_temp_files(self):
        self.put("photos", "a.jpg", b"x" * 10)
        self.put("photos", "b.jpg.part", b"x" * 10)
        self.put("logs", "guided.json", b"{}")
        self.put("photos", "fresh.jpg", b"y" * 10, age=0)
        self.put("audio", "empty.m4a", b"")
        self.assertEqual(dc.scan_visit(self.box, self.root), 1)
        self.assertEqual(dc.scan_visit(self.box, self.root), 0)          # second scan: nothing new
        self.assertEqual(self.box.counts()["waiting"], 1)
        os.utime(os.path.join(self.root, "photos", "fresh.jpg"), (time.time() - 60,) * 2)
        self.assertEqual(dc.scan_visit(self.box, self.root), 1)          # settled now

    def test_the_phone_keeps_its_own_client_id_and_time(self):
        self.put("clips", "hmi_running_101010_a.mp4", b"1" * 50)
        with open(os.path.join(self.root, "logs", "phone-clock.csv"), "w", encoding="utf-8") as f:
            f.write("saved_as,taken_laptop_time,taken_phone_ms,offset_ms,arrived_laptop_time,late_seconds,client_id,time_from_phone\n")
            f.write("hmi_running_101010_a.mp4,2026-12-05 10:10:10,1,-40,2026-12-05 10:10:20,10,phoneid-abc-123,yes\n")
        dc.scan_visit(self.box, self.root)
        self.drain()
        self.assertIn("phoneid-abc-123", self.srv.items)
        self.assertEqual(self.srv.items["phoneid-abc-123"]["meta"]["clock_offset_ms"], -40)
        self.assertEqual(self.srv.items["phoneid-abc-123"]["meta"]["label"], "hmi_running")
        self.assertIsNotNone(self.srv.items["phoneid-abc-123"]["meta"]["captured_at_ms"])

    def test_the_same_content_is_one_item_and_a_known_item_is_not_sent_again(self):
        self.put("photos", "one.jpg", b"same bytes")
        dc.scan_visit(self.box, self.root)
        self.drain()
        self.assertEqual(len(self.srv.items), 1)
        chunk_calls = [c for c in self.srv.calls if c[0] == "PUT"]
        # a second laptop (or a restart with a new outbox) queues the same file: the server says complete, nothing is sent
        box2 = dc.Outbox(os.path.join(self.tmp, "again.sqlite"))
        self.addCleanup(box2.close)
        dc.scan_visit(box2, self.root)
        s2 = dc.Sender(self.api, box2, chunk=1000, clock=lambda: self.now[0])
        while s2.step() not in ("idle", "failed", "blocked", "offline"):
            pass
        self.assertEqual(len(self.srv.items), 1)
        self.assertEqual([c for c in self.srv.calls if c[0] == "PUT"], chunk_calls)
        self.assertEqual(box2.counts()["done"], 1)

    def test_events_and_notes_go_as_small_notes_once(self):
        self.assertTrue(dc.queue_event(self.box, "Stop", "guard door", at=1700000000))
        self.assertFalse(dc.queue_event(self.box, "Stop", "guard door", at=1700000000))
        self.assertTrue(self.box.add_note("note-abcdef-01", "note", "voice_stops", "Stops when the door opens.", captured_ms=5))
        self.drain()
        self.assertEqual(len(self.srv.notes), 2)
        ev = [n for n in self.srv.notes.values() if n["kind"] == "event"][0]
        self.assertEqual(ev["text"], "Stop: guard door")
        self.assertEqual(ev["captured_at_ms"], 1700000000000)

    def test_resume_after_the_link_dropped_in_the_middle(self):
        data = os.urandom(3000)
        self.put("clips", "big.mp4", data)
        dc.scan_visit(self.box, self.root)
        self.sender.step()                       # create
        self.sender.step()                       # chunk 1
        self.assertEqual(len(list(self.srv.items.values())[0]["data"]), 1000)
        # the app restarts: a new sender on a new connection to the SAME outbox file
        self.box.close()
        self.box = dc.Outbox(os.path.join(self.root, dc.OUTBOX_FILE))
        self.sender = dc.Sender(dc.Api(self.srv.url, lambda: TOKEN_OK), self.box, chunk=1000, clock=lambda: self.now[0])
        self.drain()
        self.assertEqual(list(self.srv.items.values())[0]["data"], data)
        puts = [c for c in self.srv.calls if c[0] == "PUT"]
        self.assertEqual(len(puts), 3)           # 3 chunks in total, none repeated

    def test_the_server_holds_a_different_amount_so_we_carry_on_from_there(self):
        data = os.urandom(2500)
        self.put("clips", "mid.mp4", data)
        dc.scan_visit(self.box, self.root)
        self.sender.step()
        self.srv.fail_next.append(("/drop/v1/items/", 409, {"ok": False, "error": "offset", "received": 0}))
        self.drain()
        self.assertEqual(list(self.srv.items.values())[0]["data"], data)

    def test_no_network_backs_off_and_comes_back(self):
        self.put("photos", "p.jpg", b"z" * 100)
        dc.scan_visit(self.box, self.root)
        dead = dc.Api("http://127.0.0.1:9", lambda: TOKEN_OK, timeout=1)
        s = dc.Sender(dead, self.box, chunk=1000, clock=lambda: self.now[0])
        self.assertEqual(s.step(), "offline")
        self.assertEqual(s.step(), "idle")       # waiting out the back-off
        self.assertEqual(self.box.counts()["waiting"], 1)
        self.assertIn("No answer", s.last_error)
        self.now[0] += 400                       # the back-off is over and the network is back
        self.sender.clock = lambda: self.now[0]
        self.assertEqual(self.drain()[-1], "idle")
        self.assertEqual(self.box.counts()["done"], 1)

    def test_a_server_error_and_a_busy_answer_retry_later_not_fail(self):
        self.put("photos", "p.jpg", b"z" * 100)
        dc.scan_visit(self.box, self.root)
        self.srv.fail_next.append(("/drop/v1/items", 503, {"ok": False, "error": "off"}))
        self.assertEqual(self.sender.step(), "offline")
        self.srv.fail_next.append(("/drop/v1/items", 429, {"ok": False, "error": "slow down"}))
        self.now[0] += 100
        self.assertEqual(self.sender.step(), "offline")
        row = self.box.db.execute("SELECT next_try FROM items").fetchone()
        self.assertAlmostEqual(row["next_try"], self.now[0] + 7, delta=0.5)    # Retry-After is obeyed
        self.assertEqual(self.box.counts()["failed"], 0)

    def test_a_bad_pass_a_closed_visit_and_a_full_box_stop_everything_with_a_sentence(self):
        self.put("photos", "p.jpg", b"z" * 100)
        dc.scan_visit(self.box, self.root)
        bad = dc.Sender(dc.Api(self.srv.url, lambda: "wrong"), self.box, clock=lambda: self.now[0])
        self.assertEqual(bad.step(), "blocked")
        self.assertIn("pass", bad.blocked)
        self.srv.fail_next.append(("/drop/v1/items", 403, {"ok": False, "error": "This visit is closed."}))
        self.assertEqual(self.sender.step(), "blocked")
        self.assertEqual(self.sender.blocked, "This visit is closed.")
        self.sender.blocked = ""
        self.srv.fail_next.append(("/drop/v1/items", 507, {"ok": False, "error": "The drop box is full."}))
        self.assertEqual(self.sender.step(), "blocked")
        self.assertEqual(self.box.counts()["waiting"], 1)          # nothing was lost

    def test_a_big_text_log_goes_gzipped_and_unzips_to_the_same_bytes_and_small_ones_go_plain(self):
        import gzip
        big = (b"time,tag,value\n" + b"09:00:01,RunLamp,1\n" * 600)
        self.put("logs", "events.csv", big)
        self.put("logs", "short.csv", b"a,b\n1,2\n")
        self.assertEqual(dc.scan_visit(self.box, self.root), 2)
        self.assertEqual(dc.scan_visit(self.box, self.root), 0)                     # the plain file is known, so it is not zipped again
        self.drain()
        names = {it["meta"]["name"]: it for it in self.srv.items.values()}
        self.assertEqual(set(names), {"events.csv.gz", "short.csv"})
        self.assertEqual(gzip.decompress(names["events.csv.gz"]["data"]), big)
        self.assertLess(len(names["events.csv.gz"]["data"]), len(big) // 5)
        self.assertEqual(names["short.csv"]["data"], b"a,b\n1,2\n")
        with open(os.path.join(self.root, "logs", "events.csv"), "rb") as f:         # the original stays in the visit folder
            self.assertEqual(f.read(), big)

    def test_an_older_server_that_refuses_gzip_gets_the_plain_file(self):
        big = (b"time,tag,value\n" + b"09:00:01,RunLamp,1\n" * 600)
        self.put("logs", "events.csv", big)
        dc.scan_visit(self.box, self.root)
        self.srv.fail_next.append(("/drop/v1/items", 415, {"ok": False, "error": "That file type is not accepted here."}))
        self.drain()
        (it,) = self.srv.items.values()
        self.assertEqual(it["meta"]["name"], "events.csv")
        self.assertEqual(it["data"], big)
        self.assertEqual(self.box.counts()["failed"], 0)
        self.assertEqual(self.box.counts()["done"], 1)

    def test_a_refused_type_fails_that_item_only_and_can_be_retried(self):
        self.put("clips", "odd.avi", b"a" * 40)
        self.put("photos", "ok.jpg", b"b" * 40)
        dc.scan_visit(self.box, self.root)
        self.srv.fail_next.append(("/drop/v1/items", 415, {"ok": False, "error": "That file type is not accepted here."}))
        words = self.drain()
        self.assertEqual(words[0], "failed")
        self.assertEqual(self.sender.step() in ("sent", "idle"), True)
        self.drain()
        self.assertEqual(self.box.counts()["failed"], 1)
        self.assertEqual(self.box.counts()["done"], 1)
        self.assertEqual(self.box.failed()[0][1], "That file type is not accepted here.")
        self.box.retry_failed()
        self.assertEqual(self.box.counts()["waiting"], 1)

    def test_a_wrong_hash_on_the_server_starts_the_file_again_then_gives_up(self):
        self.put("clips", "c.mp4", b"q" * 500)
        dc.scan_visit(self.box, self.root)
        for _ in range(dc.MAX_TRIES_FAILED):
            self.srv.fail_next.append(("/drop/v1/items/", 422, {"ok": False, "error": "hash"}))
        for _ in range(60):
            if self.sender.step() in ("idle", "failed"):
                break
        self.assertEqual(self.box.counts()["failed"], 1)

    def test_a_file_changed_or_removed_after_queueing_fails_clearly(self):
        p = self.put("photos", "gone.jpg", b"g" * 30)
        dc.scan_visit(self.box, self.root)
        os.remove(p)
        self.assertEqual(self.sender.step(), "failed")
        self.assertIn("gone", self.box.failed()[0][1])


class Enrolment(Base):
    def make(self, secret=None):
        st = dc.PassStore(os.path.join(self.tmp, "prof", dc.PASS_FILE))
        st.save(laptop_url=self.srv.url, laptop_secret=secret or self.srv.laptop_secret, enabled=True)
        self.folder = [self.root]
        return st, dc.Worker(st, lambda: self.folder[0], clock=lambda: self.now[0])

    def test_the_enrolment_key_is_read_and_a_plain_text_is_not_one(self):
        key = "PPE1." + base64.urlsafe_b64encode(json.dumps({"u": "https://x.example.test:8443", "s": "lk_" + "z" * 43}).encode()).decode().rstrip("=")
        self.assertEqual(dc.parse_enrol_key(key), ("https://x.example.test:8443", "lk_" + "z" * 43))
        for bad in ("", "PPE1.", "PPE1.@@@", "lk_abc", "PPV1.xxx", "PPE1." + base64.urlsafe_b64encode(b'{"u":"a","s":"nope"}').decode()):
            self.assertIsNone(dc.parse_enrol_key(bad))

    def test_an_enrolled_laptop_opens_its_own_visit_when_a_folder_is_set_and_then_sends(self):
        st, w = self.make()
        self.put("photos", "hmi_running_101010_a.jpg", b"\xff\xd8" + b"x" * 500)
        self.now[0] = time.time()
        words = []
        for _ in range(30):
            words.append(w.work_once())
            if words[-1] in ("idle", "blocked", "offline"):
                break
            self.now[0] += 6
        self.assertEqual(len(self.srv.laptop_visits), 1)
        cfg = st.load()
        self.assertTrue(cfg["token"]); self.assertEqual(cfg["pass_root"], self.root)
        self.assertEqual(len(self.srv.items), 1)
        w.stop()

    def test_the_same_folder_keeps_its_visit_and_a_new_folder_opens_another(self):
        st, w = self.make()
        self.now[0] = time.time()
        w.work_once(); self.now[0] += 120; w.work_once()
        self.assertEqual(len(self.srv.laptop_visits), 1)
        other = os.path.join(self.tmp, "visit2")
        for sub in dc.FOLDERS:
            os.makedirs(os.path.join(other, sub))
        self.folder[0] = other
        self.now[0] += 120; w.work_once()
        self.assertEqual(len(self.srv.laptop_visits), 2)
        w.stop()

    def test_no_folder_means_no_visit_a_wrong_secret_says_so_and_it_is_not_tried_every_turn(self):
        st, w = self.make()
        self.folder[0] = ""
        self.assertEqual(w.work_once(), "off"); self.assertEqual(self.srv.laptop_visits, [])
        st2, w2 = self.make(secret="lk_" + "b" * 43)
        self.now[0] = time.time()
        w2.work_once(); self.assertIn("not enrolled", w2.status()["last_error"])
        calls = len(self.srv.calls); w2.work_once()
        self.assertEqual(len(self.srv.calls), calls, "a failed try waits a minute")
        w.stop(); w2.stop()

    def test_a_switched_off_laptop_shows_the_dashboards_words(self):
        self.srv.laptop_status = 403
        st, w = self.make()
        self.now[0] = time.time(); w.work_once()
        self.assertIn("switched off", w.status()["last_error"])
        w.stop()

    def test_the_status_line_of_an_enrolled_laptop_without_a_visit_says_nothing_to_paste(self):
        st, w = self.make()
        self.folder[0] = ""
        self.assertIn("Nothing to paste", dc.describe(w.status()))
        w.stop()


class AskForReview(Base):
    def test_asking_leaves_one_request_with_a_cut_note_and_says_so_the_second_time(self):
        said, err = dc.ask_review(self.api, "  check the HMI photos  " + "x" * 300)
        self.assertEqual(err, "")
        self.assertIn("Review asked for", said)
        self.assertEqual(len(self.srv.requests[0]["note"]), 200)
        self.assertTrue(self.srv.requests[0]["note"].startswith("check the HMI photos"))
        said2, _ = dc.ask_review(self.api, "")
        self.assertIn("already asked", said2)
        self.assertEqual(self.srv.requests[1], {})                             # no note, no empty field

    def test_the_wait_a_minute_and_other_refusals_are_said_in_words(self):
        self.srv.fail_next.append(("/drop/v1/review/request", 429, {"ok": False, "error": "slow"}))
        self.assertEqual(dc.ask_review(self.api, ""), ("", "Wait a minute and try again."))
        self.srv.fail_next.append(("/drop/v1/review/request", 403, {"ok": False, "error": "Only the laptop of this visit can ask for a review."}))
        self.assertIn("Only the laptop", dc.ask_review(self.api, "")[1])

    def test_the_state_of_the_request_comes_with_the_review_and_an_old_server_means_none(self):
        self.srv.request_state = "asked"
        self.assertEqual(dc.visit_review_state(self.api), (None, "asked", ""))
        self.srv.request_state = "weird"
        self.assertEqual(dc.visit_review_state(self.api)[1], "none")
        self.srv.request_state = "shared"
        self.srv.review = {"id": 1, "missing": ["a"], "questions": [], "facts": {"k": "v"}}
        r, st, err = dc.visit_review_state(self.api)
        self.assertEqual((st, err, r["missing"]), ("shared", "", ["a"]))
        self.assertNotIn("facts", r)


class WorkerAndStore(Base):
    def test_the_pass_file_round_trip_and_forget(self):
        st = dc.PassStore(os.path.join(self.tmp, "p", dc.PASS_FILE))
        self.assertEqual(st.load(), {"url": "", "token": "", "enabled": False, "phone_url": "", "phone_dev": "", "laptop_url": "", "laptop_secret": "", "pass_root": ""})
        self.assertTrue(st.save(url="https://x.example.test", token="tok"))
        self.assertTrue(st.save(enabled=True))
        self.assertEqual(st.load(), {"url": "https://x.example.test", "token": "tok", "enabled": True, "phone_url": "", "phone_dev": "", "laptop_url": "", "laptop_secret": "", "pass_root": ""})
        if os.name != "nt":
            self.assertEqual(os.stat(st.path).st_mode & 0o077, 0)          # owner only
        with open(st.path, "w") as f:
            f.write("{broken")
        self.assertEqual(st.load()["token"], "")
        st.forget()
        self.assertFalse(os.path.exists(st.path))

    def worker(self, enabled=True, token=None):
        st = dc.PassStore(os.path.join(self.tmp, "prof", dc.PASS_FILE))
        st.save(url=self.srv.url, token=token or TOKEN_OK, enabled=enabled)
        w = dc.Worker(st, lambda: self.root, clock=lambda: self.now[0])
        self.addCleanup(w.stop)
        return w, st

    def test_nothing_is_sent_until_the_person_presses_start(self):
        self.put("photos", "p.jpg", b"p" * 20)
        w, st = self.worker(enabled=False)
        self.now[0] = time.time()
        self.assertEqual(w.work_once(), "paused")
        self.assertEqual(self.srv.items, {})
        self.assertEqual(w.status()["counts"]["waiting"], 1)             # queued, waiting for the go
        self.assertIn("paused", dc.describe(w.status()))
        st.save(enabled=True)
        words = [w.work_once() for _ in range(10)]
        self.assertEqual(len(self.srv.items), 1)
        self.assertIn("everything sent", dc.describe(w.status()))

    def test_no_pass_or_no_folder_does_nothing(self):
        st = dc.PassStore(os.path.join(self.tmp, "none", dc.PASS_FILE))
        w = dc.Worker(st, lambda: self.root)
        self.assertEqual(w.work_once(), "off")
        self.assertIn("No visit key", dc.describe(w.status()))
        st.save(url=self.srv.url, token=TOKEN_OK, enabled=True)
        w2 = dc.Worker(st, lambda: "")
        self.assertEqual(w2.work_once(), "off")

    def test_a_blocked_sender_says_why_and_the_status_line_shows_it(self):
        self.put("photos", "p.jpg", b"p" * 20)
        w, st = self.worker(token="wrong-token")
        self.now[0] = time.time()
        for _ in range(4):
            w.work_once()
        s = w.status()
        self.assertTrue(s["blocked"])
        self.assertIn("STOPPED", dc.describe(s))
        self.assertEqual(w.work_once(), "blocked")
        st.save(token=TOKEN_OK)
        w.unblock()
        for _ in range(10):
            w.work_once()
        self.assertEqual(len(self.srv.items), 1)

    def test_the_pass_is_renewed_near_its_end_and_after_an_extension(self):
        w, st = self.worker(token=TOKEN_OK)
        self.now[0] = time.time()
        w.work_once()                                                     # builds the sender
        st.save(token=make_pass(exp=self.now[0] + 3600))
        self.srv.token = None
        w._last_renew = 0
        self.srv.fail_next.clear()
        # the fake accepts only TOKEN_OK, so make the near-end pass acceptable
        self.srv.token = st.load()["token"]
        w._maybe_renew(st.load())
        self.assertEqual(st.load()["token"], "T-new")                     # the renewed pass replaced it

    def test_the_thread_runs_and_stops(self):
        self.put("photos", "t.jpg", b"t" * 20)
        w, st = self.worker()
        w.interval = 0.05
        self.now[0] = time.time()
        w.start()
        for _ in range(100):
            if self.srv.items and list(self.srv.items.values())[0]["status"] == "complete":
                break
            time.sleep(0.05)
        w.stop()
        self.assertEqual(list(self.srv.items.values())[0]["status"], "complete")

    def test_the_token_never_appears_in_what_the_screen_shows(self):
        w, st = self.worker(token=make_pass())
        w.work_once()
        text = json.dumps(w.status()) + dc.describe(w.status())
        self.assertNotIn(make_pass().split(".")[2], text)
        self.assertNotIn(st.load()["token"], text)


    def test_the_phone_link_is_made_once_reused_and_renewed_when_nearly_over(self):
        st = dc.PassStore(os.path.join(self.root, "pass.json"))
        st.save(url=self.srv.url, token=TOKEN_OK, enabled=False)
        url, err = dc.phone_link(self.api, st)
        self.assertEqual(err, "")
        self.assertTrue(url.startswith("https://drop.example.test/m/#t="))
        self.assertEqual(st.load()["phone_url"], url)
        self.assertEqual(self.srv.phones_made, 1)
        self.assertEqual(dc.phone_link(self.api, st), (url, ""))             # reused: no second phone used up
        self.assertEqual(self.srv.phones_made, 1)
        url2, _ = dc.phone_link(self.api, st, now=time.time() + 2.5 * 86400)   # less than a day left: a new token, the same phone number
        self.assertNotEqual(url2, url)
        self.assertEqual(st.load()["phone_dev"], "PH-1")

    def test_a_server_without_a_public_host_or_with_a_bad_pass_gives_a_sentence(self):
        st = dc.PassStore(os.path.join(self.root, "pass.json"))
        self.srv.no_phone_host = True
        url, err = dc.phone_link(self.api, st)
        self.assertEqual(url, "")
        self.assertIn("phone link", err)
        self.srv.token = make_pass(vis="VIS-OTHER1")
        url, err = dc.phone_link(self.api, st)
        self.assertEqual(url, "")
        self.assertIn("pass", err.lower())


if __name__ == "__main__":
    unittest.main()
