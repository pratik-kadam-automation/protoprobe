"""Check tags on step 3: only HMI readings verify, the sent text holds no address or name, and the AI notes are advice. The dashboard is a stand-in."""
import gc
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import drop_client
import tag_check


class FakeApi:
    built = True
    sent = None

    def __init__(self, base, token_fn):
        pass

    def laptop_visit(self, secret):
        return {"token": "t"}

    def ping(self):
        return {"ok": True}

    def me(self):
        return {}

    def send_tag_check(self, body):
        if not FakeApi.built:
            raise drop_client.DropError(404, "Not found.")
        FakeApi.sent = body

    answer = None

    def tag_check_notes(self, ref):
        FakeApi.asked = ref
        return FakeApi.answer


ROWS = [{"signal": "Line speed of site-a", "role": "measurement", "type": "instantaneous", "unit": "m/min", "address": "D100", "datatype": "int16",
         "scale": 1, "pairs": [], "read": None, "hmi": None, "verdict": "unverified"}]


class Rules(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = drop_client.PassStore(os.path.join(self.dir.name, "drop-pass.json"))
        FakeApi.built, FakeApi.sent = True, None

    def tearDown(self):
        self.dir.cleanup()

    def test_nothing_identifying_is_in_the_sent_text(self):
        body, aliases = tag_check.payload(ROWS, {"client": "site-a", "plc_ip": "192.168.1.50", "hmi": "yes"})
        text = tag_check.text_of(body)
        for hidden in ("site-a", "192.168.1.50", "D100"):
            self.assertNotIn(hidden, text)
        self.assertEqual(aliases, {"T001": "Line speed of site-a"})

    def test_a_laptop_that_is_not_enrolled_sends_nothing(self):
        ok, why = tag_check.send(self.store, {}, FakeApi)
        self.assertFalse(ok)
        self.assertIn("not enrolled", why)
        self.assertIsNone(FakeApi.sent)

    def test_send_notes_and_an_old_dashboard(self):
        self.store.save(laptop_url="https://example.invalid", laptop_secret="lk_x")
        self.assertTrue(tag_check.send(self.store, {"tags": []}, FakeApi)[0])
        ref = tag_check.machine_ref("job-1")
        # since it was sent, a tag was put in front: T001 is another signal now
        body, aliases = tag_check.payload([{**ROWS[0], "signal": "New"}, {**ROWS[0], "signal": "Speed"}], {}, ref)
        FakeApi.answer = {"state": "shared", "notes": [{"tag": "T001", "signal": "Speed", "note": "Scale looks wrong."}, {"tag": "T009", "signal": "Gone", "note": "x"}]}
        notes, said = tag_check.fetch_notes(self.store, body, aliases, FakeApi)
        self.assertEqual(notes, {"Speed": "Scale looks wrong."})
        self.assertIn("1 did not match", said)
        self.assertEqual(FakeApi.asked, ref)
        self.assertNotEqual(ref, tag_check.machine_ref("job-2"))
        FakeApi.answer = {"state": "waiting", "notes": []}
        self.assertEqual(tag_check.fetch_notes(self.store, body, aliases, FakeApi), ({}, tag_check.STATES["waiting"]))
        FakeApi.built = False
        self.assertEqual(tag_check.send(self.store, {}, FakeApi), (False, tag_check.NOT_BUILT))


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.tk = tk
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")
        self.screen = self.app.screens["commission"]
        self.screen.sync = True

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def test_two_different_hmi_readings_verify_and_send_needs_the_tick(self):
        import commissioning as cm
        s = self.screen
        self.app.show_screen("commission")
        import commissioning_screen as cs
        said = []
        saved, cs.messagebox = cs.messagebox, type("Quiet", (), {n: staticmethod(lambda *a, **k: said.append(a)) for n in ("showinfo", "showerror", "showwarning", "askyesno")})
        self.addCleanup(setattr, cs, "messagebox", saved)
        for k, v in {"client": "acme", "machine_id": "MC_CCM_001", "machine_name": "CCM strand 1", "machine_type": "ccm", "plc_make": "mitsubishi", "plc_ip": "192.168.1.50",
                     "gateway_id": "GW_ACME_001_000001", "deployment_id": "DP_ACME_001", "prefix": "S1_", "counters_reset": "Billet_Count"}.items():
            s.answer_vars[k].set(v)
        s.practice_var.set(True)
        s._practice_toggled()
        s._questions_done()
        for n in range(4):
            if n == 2:
                s.find_tags()
            for key, value in s.practice_next_values().items():
                if key in s.hmi_vars:
                    s.hmi_vars[key].set(value)
            s.record_reading()
            s.moments[-1].at = 1000 + n * cm.MIN_GAP_S
        s.show_tag_check()
        self.assertEqual(said, [])
        view = s.check
        verdicts = [r["verdict"] for r in view.rows]
        self.assertIn("confirmed", verdicts)
        self.assertEqual(str(view.btn_send["state"]), "disabled")
        self.app.geometry("1366x728")
        view.show_text()
        self.app.update()
        bar = view.btn_send.master
        self.assertLessEqual(bar.winfo_y() + bar.winfo_height(), view.winfo_height(), "the buttons stay on screen with the text open")
        self.assertTrue(bar.winfo_ismapped())
        view.agree.set(True)
        view._buttons()
        self.assertEqual(str(view.btn_send["state"]), "normal")
        s.hide_tag_check()


if __name__ == "__main__":
    unittest.main()
