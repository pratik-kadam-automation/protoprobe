"""The mobile-data estimate of an MQTT output (data_estimate.py) and its box on the Output screen. Figures below are worked out by hand from the packet sizes."""
import gc
import json
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import data_estimate as de  # noqa: E402

PLAIN = dict(tls=False, vpn=False, margin_pct=0, keepalive_s=30)


class Packets(unittest.TestCase):
    def test_publish_packet_size(self):
        # 1 byte fixed header + 1 length byte + 2 topic length + 1 topic + 100 payload (no packet id at QoS 0), the packet id adds 2 bytes at QoS 1
        self.assertEqual(de.publish_packet_bytes("t", 100, 0), 105)
        self.assertEqual(de.publish_packet_bytes("t", 100, 1), 107)
        self.assertEqual(de.publish_packet_bytes("t", 200, 0), 1 + 2 + 203)       # body over 127 bytes: a 2-byte length

    def test_remaining_length_field(self):
        self.assertEqual([de.remaining_length_bytes(n) for n in (0, 127, 128, 16383, 16384)], [1, 1, 2, 2, 3])


class Estimate(unittest.TestCase):
    def test_qos0_plain(self):
        e = de.estimate(100, "t", 10, qos=0, **PLAIN)
        self.assertEqual(e["per_message"], {"up": 145, "down": 40, "total": 185})       # 105 + 40 | one TCP ack of 40
        self.assertEqual(e["per_day"]["up"], 145 * 8640)
        self.assertEqual(e["per_month"]["down"], 40 * 8640 * 30)

    def test_qos1_and_qos2_exchanges(self):
        q1 = de.estimate(100, "t", 10, qos=1, **PLAIN)["per_message"]
        self.assertEqual((q1["up"], q1["down"]), (107 + 40 + 40, 4 + 40))              # PUBLISH + ack of PUBACK | PUBACK
        q2 = de.estimate(100, "t", 10, qos=2, **PLAIN)["per_message"]
        self.assertEqual((q2["up"], q2["down"]), (147 + 44 + 40, 44 + 44))             # PUBLISH, PUBREL, ack | PUBREC, PUBCOMP

    def test_tls_and_vpn_overhead_are_added_per_packet(self):
        e = de.estimate(100, "t", 10, qos=0, tls=True, tls_version="1.2", vpn=True, margin_pct=0, keepalive_s=30)
        self.assertEqual(e["per_message"]["up"], 105 + 29 + 40 + 60)                   # one segment
        self.assertEqual(e["per_message"]["down"], 40 + 60)
        e13 = de.estimate(100, "t", 10, qos=0, tls=True, tls_version="1.3", vpn=False, margin_pct=0, keepalive_s=30)
        self.assertEqual(e13["per_message"]["up"], 105 + 22 + 40)

    def test_a_big_json_takes_several_segments(self):
        e = de.estimate(3000, "t", 10, qos=0, **PLAIN)
        self.assertEqual(e["per_message"]["up"], 3006 + 3 * 40)                        # 3006 bytes in 3 segments of up to 1460

    def test_margin_makes_the_json_longer(self):
        a = de.estimate(100, "t", 10, qos=0, tls=False, vpn=False, margin_pct=0)["publish_packet_bytes"]
        b = de.estimate(100, "t", 10, qos=0, tls=False, vpn=False, margin_pct=10)["publish_packet_bytes"]
        self.assertEqual(b - a, 10)

    def test_keepalive_pings_only_when_idle_longer_than_the_keepalive(self):
        busy = de.estimate(100, "t", 10, qos=0, **PLAIN)
        self.assertEqual(busy["pings_per_day"], 0)
        idle = de.estimate(100, "t", 120, qos=0, **PLAIN)
        self.assertEqual(round(idle["pings_per_day"]), 2160)                           # 2880 keep-alives a day minus the 720 messages
        self.assertEqual(idle["per_day"]["down"], round(40 * 720 + 2160 * 42))         # acks of the messages + one PINGRESP (2 + 40) each

    def test_reconnects_add_a_handshake(self):
        base = de.estimate(100, "t", 10, qos=0, tls=True, vpn=False, margin_pct=0, keepalive_s=30)
        more = de.estimate(100, "t", 10, qos=0, tls=True, vpn=False, margin_pct=0, keepalive_s=30, reconnects_per_day=2)
        self.assertEqual(more["per_day"]["total"] - base["per_day"]["total"], 2 * sum(de.HANDSHAKE_TLS))

    def test_bad_input_is_refused_in_words(self):
        for kwargs in ({"payload_bytes": 0}, {"interval_s": 0}, {"qos": 3}):
            args = {"payload_bytes": 100, "topic": "t", "interval_s": 10, "qos": 1}
            args.update(kwargs)
            with self.assertRaises(ValueError):
                de.estimate(**args)

    def test_month_mb_is_rounded_up_and_the_report_names_it(self):
        e = de.estimate(100, "t", 10, qos=0, **PLAIN)                                  # 185 B x 8640 x 30 = 47,952,000 B
        self.assertEqual(de.month_mb(e), 48.0)
        text = de.report(e)
        self.assertIn("48.0 MB", text)
        self.assertIn("per 30 days", text)
        self.assertIn("plus or minus 20%", text)

    def test_fill_missing_replaces_null_values_only(self):
        self.assertEqual(de.fill_missing({"a": None, "b": [1, None], "c": {"d": None, "e": "x"}}, 9), {"a": 9, "b": [1, 9], "c": {"d": 9, "e": "x"}})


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
        self.conn = pp.Connection("plc", "modbus_tcp", {"ip": "192.0.2.1", "port": 502, "unit_id": 1})
        self.conn.tags = [{"name": "tag1", "address": 1, "data_type": "uint16", "output": "machine status"}]
        self.conn.latest_values = {"tag1": 1}
        self.app.connections["plc"] = self.conn
        self.out = self.app.screens["output"]
        self.out.use_commissioning_layout()

    def tearDown(self):
        self.app.destroy()
        self.tk._default_root = self._saved_root
        gc.collect()

    def text(self):
        return self.out.est_text.get("1.0", "end")

    def test_estimate_uses_the_json_and_the_settings_on_the_screen(self):
        self.out.mqtt_topic.delete(0, "end")
        self.out.mqtt_topic.insert(0, "iiot/acme/telemetry")
        self.out.merge_interval_entry.delete(0, "end")
        self.out.merge_interval_entry.insert(0, "5")
        self.out.estimate_data_use()
        est = self.out.last_estimate
        self.assertIsNotNone(est)
        size = len(json.dumps(self.out.build_payload()[0]).encode("utf-8"))
        self.assertEqual(est["payload_bytes"], size)
        self.assertEqual(est["messages_per_day"], 17280)
        self.assertIn("per message", self.text())
        self.assertIn("For the dashboard", self.text())

    def test_missing_values_are_filled_and_the_box_says_so(self):
        self.conn.latest_values = {}
        self.out.estimate_data_use()
        self.assertIsNotNone(self.out.last_estimate)
        self.assertIn("no reading yet", self.text())

    def test_no_tags_and_no_values_warns_that_the_size_is_too_small(self):
        del self.conn.tags[0]["output"]
        self.conn.latest_values = {}
        self.out.estimate_data_use()
        self.assertIn("holds no values", self.text())

    def test_bad_numbers_are_said_in_words(self):
        self.out.est_days.delete(0, "end")
        self.out.est_days.insert(0, "abc")
        self.out.estimate_data_use()
        self.assertIsNone(self.out.last_estimate)
        self.assertIn("must be numbers", self.text())

    def test_copy_gives_the_monthly_mb(self):
        self.out.estimate_data_use()
        self.out.copy_estimate("mb")
        self.assertEqual(self.out.clipboard_get(), str(de.month_mb(self.out.last_estimate)))


if __name__ == "__main__":
    unittest.main()
