"""The gateway setup guide: one text per gateway protocol, built from the owner's screenshots (docs/m300-protocols.md)."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import gateway_guide as gg  # noqa: E402
import plc_catalog  # noqa: E402


class GuideData(unittest.TestCase):
    def test_every_gateway_protocol_has_register_text_and_a_kind(self):
        for key in plc_catalog.GATEWAY_PROTOCOLS:
            self.assertIn(key, gg.REGISTERS, key)
            self.assertTrue(gg.REGISTERS[key].strip(), key)
            self.assertTrue(gg.steps(key), key)
        self.assertEqual(gg.link_kind("Virtual Slave"), "other")

    def test_serial_and_ethernet_sets_are_disjoint_and_known(self):
        self.assertFalse(gg.ETHERNET & gg.SERIAL)
        for key in gg.ETHERNET | gg.SERIAL:
            self.assertIn(key, plc_catalog.GATEWAY_PROTOCOLS)

    def test_serial_protocols_say_to_set_the_uart_first(self):
        for key in gg.SERIAL:
            text = "\n".join(gg.steps(key))
            self.assertIn("Serial Port", text, key)
            self.assertIn("UART", text, key)
        self.assertNotIn("Serial Port", "\n".join(gg.steps("S7_1200")))

    def test_s7_400_has_frame_and_slot_the_others_do_not(self):
        self.assertIn("Frame", "\n".join(gg.steps("S7-400")))
        self.assertIn("CPU slot", "\n".join(gg.steps("S7-400")))
        for key in ("S7_1200", "S7_1500", "S7-300"):
            self.assertIn("No rack or slot field", "\n".join(gg.steps(key)), key)

    def test_s7_1200_tells_the_plc_side_first(self):
        text = "\n".join(gg.steps("S7_1200"))
        self.assertIn("PUT/GET", text)
        self.assertIn("Optimized block access", text)

    def test_unknown_protocol_raises(self):
        with self.assertRaises(KeyError):
            gg.steps("Nope")

    def test_word_order_in_the_data_type_name(self):
        self.assertEqual(gg.gateway_data_type("float", "CDAB"), ("32 Bit Float(CD AB)", True))
        self.assertEqual(gg.gateway_data_type("float", "abcd"), ("32 Bit Float(AB CD)", False))     # same pattern, not seen on a gateway
        self.assertEqual(gg.gateway_data_type("int", "DCBA")[0], "32 Bit Signed(DC BA)")
        with self.assertRaises(ValueError):
            gg.gateway_data_type("float", "XYZ")
        with self.assertRaises(ValueError):
            gg.gateway_data_type("string", "ABCD")

    def test_cloud_lines_carry_what_the_estimate_needs(self):
        text = "\n".join(gg.cloud_lines())
        for needle in ("MQTT-3.1.1", "8883", "TLS1.2", "QoS 0", "Heartbeat time 60", "reboot", "never a production gateway's ID"):
            self.assertIn(needle, text)
        self.assertIn("QoS 1", "\n".join(gg.cloud_lines(qos=1)).replace("QoS 1,", "QoS 1"))

    def test_text_has_no_address_secret_or_real_name(self):
        for key in plc_catalog.GATEWAY_PROTOCOLS:
            text = gg.guide_text(key)
            self.assertIsNone(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text), key)     # public repo: no IP address
            for bad in ("MREN", "HyperGrid", "amazonaws", "BEGIN", "AKIA", "password:"):
                self.assertNotIn(bad, text, (key, bad))

    def test_guide_never_tells_to_write_to_a_plc(self):
        for key in plc_catalog.GATEWAY_PROTOCOLS:
            text = gg.guide_text(key).lower()
            self.assertIn("read only", text)
            self.assertNotIn("write value", text)
            self.assertNotIn("set the output", text)

    def test_ip_and_port_are_echoed_only_for_ethernet(self):
        eth = "\n".join(gg.steps("S7_1200", ip="<ip>", port=102))
        self.assertIn("Port = 102", eth)
        ser = "\n".join(gg.steps("Modbus_RTU", ip="<ip>", port=102))
        self.assertNotIn("Port = 102", ser)


class GuideWindow(unittest.TestCase):
    def test_window_shows_the_chosen_protocol_and_copies(self):
        import tkinter as tk
        saved = tk._default_root
        tk._default_root = None
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            tk._default_root = saved
            self.skipTest(f"no display: {exc}")
        try:
            import gateway_guide_ui as ui
            win = ui.GatewayGuideWindow(root, "S7-400")
            self.assertIn("Gateway setup guide: S7-400", win.text.get("1.0", "end"))
            self.assertIn("CPU slot", win.text.get("1.0", "end"))
            win.choice.set("Modbus_RTU")
            win.refresh()
            self.assertIn("Serial Port", win.text.get("1.0", "end"))
            win.copy()
            self.assertIn("Modbus_RTU", root.clipboard_get())
            win2 = ui.GatewayGuideWindow(root, "not-a-key")          # unknown initial value falls back to a real protocol
            self.assertIn(win2.choice.get(), plc_catalog.GATEWAY_PROTOCOLS)
        finally:
            root.destroy()
            tk._default_root = saved


if __name__ == "__main__":
    unittest.main()
