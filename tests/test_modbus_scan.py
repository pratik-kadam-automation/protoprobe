"""The ModScan-style Modbus TCP reader (modbus_scan.py) against a small fake device. Read only: there is no write function to test."""
import os
import socket
import struct
import sys
import threading
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, "..")]
import modbus_scan as ms  # noqa: E402


class FakeDevice:
    """Unit 1 serves holding registers 0..9 (value = 1000 + address) and coils; any other unit is silent; address >= 10 is an illegal address."""
    def __init__(self, silent_units=()):
        self.srv = socket.socket(); self.srv.bind(("127.0.0.1", 0)); self.srv.listen(5)
        self.port = self.srv.getsockname()[1]; self.stop = False; self.silent = set(silent_units)
        self.t = threading.Thread(target=self.run, daemon=True); self.t.start()

    def run(self):
        self.srv.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.srv.accept()
            except OSError:
                continue
            try:
                req = c.recv(64)
                tid, _, _, unit, fn, start, count = struct.unpack(">HHHBBHH", req[:12])
                if unit != 1 or unit in self.silent:
                    c.close(); continue
                if start + count > 10:
                    pdu = bytes((fn | 0x80, 2))
                elif fn in (3, 4):
                    pdu = bytes((fn, count * 2)) + b"".join(struct.pack(">H", 1000 + start + i) for i in range(count))
                else:
                    bits = bytearray((count + 7) // 8)
                    for i in range(count):
                        if (start + i) % 2 == 0:
                            bits[i // 8] |= 1 << (i % 8)
                    pdu = bytes((fn, len(bits))) + bytes(bits)
                c.sendall(struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu)
            except (OSError, struct.error):
                pass
            finally:
                c.close()

    def close(self):
        self.stop = True; self.t.join(2); self.srv.close()


class Frames(unittest.TestCase):
    def test_request_bytes_are_the_specification(self):
        self.assertEqual(ms.hexdump(ms.build_request(1, 1, 3, 0, 2)), "00 01 00 00 00 06 01 03 00 00 00 02")

    def test_only_reads_exist_and_ranges_are_checked(self):
        for fn in (5, 6, 15, 16):
            with self.assertRaises(ValueError):
                ms.build_request(1, 1, fn, 0, 1)
        with self.assertRaises(ValueError):
            ms.build_request(1, 1, 3, 0, 126)
        self.assertFalse(any(name.startswith("write") for name in dir(ms)))

    def test_exception_and_short_answers_in_words(self):
        with self.assertRaises(ms.ModbusError) as cm:
            ms.parse_response(bytes.fromhex("0001 0000 0003 01 83 02"), 3, 1)
        self.assertIn("Illegal data address", str(cm.exception))
        with self.assertRaises(ms.ModbusError):
            ms.parse_response(b"\x00\x01", 3, 1)


class Decode(unittest.TestCase):
    def test_words_in_every_format_and_word_order(self):
        # 100.5 as float32 is 0x42C90000: high word first (ABCD), or swapped (CDAB)
        rows = ms.describe_words([0x42C9, 0x0000, 0xFFFF], start=10, base=1, order="ABCD")
        self.assertEqual(rows[0]["address"], 11)
        self.assertEqual(rows[0]["float32"], 100.5)
        self.assertEqual(rows[2]["signed"], -1)
        self.assertEqual(rows[2]["hex"], "0xFFFF")
        self.assertIsNone(rows[2]["uint32"])                       # no next word
        swapped = ms.describe_words([0x0000, 0x42C9], 0, order="CDAB")
        self.assertEqual(swapped[0]["float32"], 100.5)

    def test_bits(self):
        self.assertEqual(ms.describe_bits([1, 0], 5, base=1)[1], {"address": 7, "value": 0})


class Live(unittest.TestCase):
    def setUp(self):
        self.dev = FakeDevice()

    def tearDown(self):
        self.dev.close()

    def test_holding_registers_and_stats(self):
        st = ms.Stats()
        r = ms.read("127.0.0.1", self.dev.port, 1, 3, 2, 3, stats=st)
        self.assertEqual(r["values"], [1002, 1003, 1004])
        self.assertEqual(ms.hexdump(r["request"])[:11], "00 01 00 00")
        self.assertGreaterEqual(r["ms"], 0)
        self.assertEqual((st.sent, st.ok), (1, 1))

    def test_coils(self):
        self.assertEqual(ms.read("127.0.0.1", self.dev.port, 1, 1, 0, 4)["values"], [1, 0, 1, 0])

    def test_illegal_address_is_explained_and_counted(self):
        st = ms.Stats()
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read("127.0.0.1", self.dev.port, 1, 3, 9, 5, stats=st)
        self.assertIn("Illegal data address", str(cm.exception))
        self.assertEqual((st.exceptions, st.ok), (1, 0))
        self.assertTrue(cm.exception.response)                       # the raw bytes are kept for the screen

    def test_silent_unit_times_out_in_words(self):
        st = ms.Stats()
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read("127.0.0.1", self.dev.port, 7, 3, 0, 1, timeout=0.4, stats=st)
        self.assertTrue("closed" in str(cm.exception) or "no answer" in str(cm.exception))

    def test_refused_port(self):
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read("127.0.0.1", port, 1, 3, 0, 1)
        # Linux says "refused" at once; Windows keeps retrying the connect and runs into the timeout first: both are plain-words answers
        self.assertTrue("refused" in str(cm.exception) or "no answer" in str(cm.exception), str(cm.exception))

    def test_unit_sweep_finds_the_one_that_answers(self):
        found = ms.sweep_units("127.0.0.1", self.dev.port, range(0, 5), timeout=0.4)
        self.assertEqual([u for u, _ in found], [1])


class FakeRtuDevice:
    """Modbus RTU framing over a TCP socket (pyserial reads it through the socket:// URL). Unit 1: holding register n = 2000 + n for n < 10, exception 2 beyond.
    `bad_crc` corrupts the CRC; other units are silent."""
    def __init__(self, bad_crc=False):
        self.srv = socket.socket(); self.srv.bind(("127.0.0.1", 0)); self.srv.listen(5)
        self.port = self.srv.getsockname()[1]; self.stop = False; self.bad_crc = bad_crc
        self.t = threading.Thread(target=self.run, daemon=True); self.t.start()

    def run(self):
        self.srv.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.srv.accept()
            except OSError:
                continue
            try:
                c.settimeout(1.0)
                req = c.recv(8)
                if len(req) == 8 and req[0] == 1 and struct.unpack("<H", req[6:8])[0] == ms.crc16(req[:6]):
                    unit, fn, start, count = struct.unpack(">BBHH", req[:6])
                    body = bytes((unit, fn | 0x80, 2)) if start + count > 10 else bytes((unit, fn, count * 2)) + b"".join(struct.pack(">H", 2000 + start + i) for i in range(count))
                    crc = ms.crc16(body) ^ (0x1234 if self.bad_crc else 0)
                    c.sendall(body + struct.pack("<H", crc))
                    time.sleep(0.05)
                else:
                    time.sleep(0.8)              # silence, like a real line with nobody answering (the client times out first)
            except (OSError, struct.error):
                pass
            finally:
                c.close()

    def close(self):
        self.stop = True; self.t.join(2); self.srv.close()


class Rtu(unittest.TestCase):
    def setUp(self):
        try:
            import serial  # noqa: F401
        except ImportError:
            self.skipTest("pyserial is not installed")
        self.dev = FakeRtuDevice()
        self.url = f"socket://127.0.0.1:{self.dev.port}"

    def tearDown(self):
        self.dev.close()

    def test_crc_and_frame_are_the_textbook_ones(self):
        self.assertEqual(ms.crc16(bytes.fromhex("01030000000A")), 0xCDC5)
        self.assertEqual(ms.hexdump(ms.build_rtu_request(1, 3, 0, 10)), "01 03 00 00 00 0A C5 CD")
        for fn in (5, 6, 15, 16):
            with self.assertRaises(ValueError):
                ms.build_rtu_request(1, fn, 0, 1)

    def test_read_registers_and_stats(self):
        st = ms.Stats()
        r = ms.read_rtu(self.url, 9600, "N", 1, 1, 3, 2, 3, timeout=1.0, stats=st)
        self.assertEqual(r["values"], [2002, 2003, 2004])
        self.assertEqual(ms.hexdump(r["request"])[:11], "01 03 00 02")
        self.assertEqual((st.sent, st.ok), (1, 1))

    def test_exception_in_words(self):
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read_rtu(self.url, 9600, "N", 1, 1, 3, 9, 5, timeout=1.0)
        self.assertIn("Illegal data address", str(cm.exception))

    def test_a_wrong_crc_is_named(self):
        self.dev.close()
        self.dev = FakeRtuDevice(bad_crc=True)
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read_rtu(f"socket://127.0.0.1:{self.dev.port}", 9600, "N", 1, 1, 3, 0, 2, timeout=1.0)
        self.assertIn("wrong CRC", str(cm.exception))

    def test_silent_unit_and_an_unopenable_port(self):
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read_rtu(self.url, 9600, "N", 1, 7, 3, 0, 1, timeout=0.4)
        self.assertIn("no answer", str(cm.exception))
        with self.assertRaises(ms.ModbusError) as cm:
            ms.read_rtu("/dev/definitely-not-a-port", 9600, "N", 1, 1, 3, 0, 1)
        self.assertIn("cannot open", str(cm.exception))

    def test_unit_sweep_over_rtu(self):
        found = ms.sweep_units(None, None, range(0, 4), reader=lambda u, fn, a, c, t: ms.read_rtu(self.url, 9600, "N", 1, u, fn, a, c, timeout=0.3))
        self.assertEqual([u for u, _ in found], [1])

    def test_ports_list_does_not_fail(self):
        self.assertIsInstance(ms.list_ports(), list)

    def test_the_usb_adapter_comes_before_bluetooth_and_by_number(self):
        """From a real laptop: COM11 (Bluetooth) was offered and the CH340 on COM5 had to be looked up in Device Manager."""
        blue = ("Standard Serial over Bluetooth link (%s)", "BTHENUM\\{0000}")
        found = [("COM11", blue[0] % "COM11", blue[1]), ("COM5", "USB-SERIAL CH340 (COM5)", "USB VID:PID=1A86:7523"), ("COM1", "Communications Port (COM1)", "ACPI\\PNP0501"), ("COM12", "USB Serial Port (COM12)", "USB VID:PID=0403:6001"),
                 ("COM7", blue[0] % "COM7", blue[1])]
        ports = ms.order_ports(found)
        self.assertEqual([p for p, _t in ports], ["COM5", "COM12", "COM1", "COM7", "COM11"])
        self.assertEqual(ports[0][1], "USB-SERIAL CH340")
        self.assertEqual(ms.first_wired(ports), "COM5")
        self.assertEqual(ms.first_wired(ports[3:]), "")
        self.assertEqual(ms.port_label(*ports[0]), "COM5  USB-SERIAL CH340")
        for text, port in (("COM5  USB-SERIAL CH340", "COM5"), ("COM5", "COM5"), (" socket://127.0.0.1:5000 ", "socket://127.0.0.1:5000"), ("/dev/ttyUSB0  USB2.0-Ser!", "/dev/ttyUSB0"), ("", "")):
            self.assertEqual(ms.port_of(text), port)

    def test_a_pause_is_kept_after_an_answer(self):
        import time
        ms._answered["COM99"] = time.perf_counter()
        t0 = time.perf_counter()
        ms._rest("COM99")
        self.assertGreater(time.perf_counter() - t0, 0.08)
        t0 = time.perf_counter()
        ms._rest("COM99")
        ms._rest("COM98")
        self.assertLess(time.perf_counter() - t0, 0.05)


def modbus_port(screen):
    return ms.port_of(screen.com.get())


class Screen(unittest.TestCase):
    def test_a_plugged_in_adapter_is_chosen_by_itself(self):
        s, real, now = self.app.screens["modbus_test"], ms.list_ports, [("COM11", "Bluetooth")]
        ms.list_ports = lambda: list(now)
        try:
            s._known_ports = None
            s.com.set("")
            s.mode.current(1)
            s._mode_changed()
            self.assertEqual(s.com.get(), "")                                   # never a Bluetooth port
            self.assertIn("No USB-RS485 adapter", s.status.cget("text"))
            now.insert(0, ("COM5", "USB-SERIAL CH340"))
            s.refresh_ports()
            self.assertEqual(s.com.get(), "COM5  USB-SERIAL CH340")
            self.assertIn("Found COM5", s.status.cget("text"))
            self.assertEqual(s._params()["port"], "COM5")
            self.assertEqual(s.setup()["com"], "COM5")
            now[0] = ("COM6", "USB-SERIAL CH340")                                # another socket: another number
            s.refresh_ports()
            self.assertEqual(modbus_port(s), "COM6")
            now.append(("COM9", "USB Serial Port"))                              # a second adapter does not take over
            s.refresh_ports()
            self.assertEqual(modbus_port(s), "COM6")
            s.com.set("socket://127.0.0.1:1")
            s.refresh_ports()
            self.assertEqual(s.com.get(), "socket://127.0.0.1:1")
            del now[:]
            s.com.set("COM6")
            s.refresh_ports()
            self.assertEqual(s.com.get(), "")
        finally:
            ms.list_ports = real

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
        self.dev = FakeDevice()

    def tearDown(self):
        self.dev.close()
        self.app.destroy()
        self.tk._default_root = self._saved_root

    def _wait(self, screen, text):
        import time
        for _ in range(60):
            self.app.update()
            if text in screen.status.cget("text"):
                return True
            time.sleep(0.05)
        return False

    def test_read_and_error_on_the_screen(self):
        s = self.app.screens["modbus_test"]
        s.host.insert(0, "127.0.0.1"); s.port.delete(0, "end"); s.port.insert(0, str(self.dev.port))
        s.count.delete(0, "end"); s.count.insert(0, "3")
        s.read_once()
        self.assertTrue(self._wait(s, "OK: 3 value(s)"))
        rows = [s.tree.item(i)["values"] for i in s.tree.get_children()]
        self.assertEqual([r[1] for r in rows], [1000, 1001, 1002])
        self.assertIn("Request :", s.raw.get("1.0", "end"))
        s.start.delete(0, "end"); s.start.insert(0, "9")
        s.read_once()
        self.assertTrue(self._wait(s, "Illegal data address"))
        self.assertIn("exceptions 1", s.stats_label.cget("text"))
        self.assertEqual([k for k in self.app.screens if k == "modbus_test"], ["modbus_test"])

    def test_rtu_mode_shows_the_serial_fields_and_reads(self):
        try:
            import serial  # noqa: F401
        except ImportError:
            self.skipTest("pyserial is not installed")
        dev = FakeRtuDevice()
        try:
            s = self.app.screens["modbus_test"]
            self.app.show_screen("modbus_test")                     # only the visible screen is mapped
            s.mode.current(1); s._mode_changed(); self.app.update()
            self.assertTrue(s.ser.winfo_ismapped())
            self.assertFalse(s.net.winfo_ismapped())
            s.com.set(f"socket://127.0.0.1:{dev.port}")
            s.count.delete(0, "end"); s.count.insert(0, "3")
            s.read_once()
            self.assertTrue(self._wait(s, "OK: 3 value(s)"))
            rows = [s.tree.item(i)["values"] for i in s.tree.get_children()]
            self.assertEqual([r[1] for r in rows], [2000, 2001, 2002])
            self.assertIn("01 03 00 00 00 03", s.raw.get("1.0", "end"))
            s.mode.current(0); s._mode_changed(); self.app.update()
            self.assertTrue(s.net.winfo_ismapped())
        finally:
            dev.close()

    def test_polling_keeps_reading_until_stop(self):
        import time
        s = self.app.screens["modbus_test"]
        s.host.insert(0, "127.0.0.1"); s.port.delete(0, "end"); s.port.insert(0, str(self.dev.port))
        s.count.delete(0, "end"); s.count.insert(0, "3")
        s.every.delete(0, "end"); s.every.insert(0, "0.2")
        s.toggle_poll()
        end = time.time() + 4
        while time.time() < end and s.stats.ok < 3:
            self.app.update()
            time.sleep(0.05)
        self.assertGreaterEqual(s.stats.ok, 3)
        s.stop_all()
        self.assertEqual(str(s.poll_btn.cget("text")), "Start polling")
        s.fmt.current(list(ms.FORMATS).index("float64"))
        with self.assertRaises(ValueError):
            s.tags()                                        # no tag type can read it: refused, not saved as something else

    def test_search_finds_the_device_and_fills_it_in(self):
        import time
        s = self.app.screens["modbus_test"]
        s.port.delete(0, "end"); s.port.insert(0, str(self.dev.port))
        s.toggle_search()
        for entry, value in ((s.ip_from, "127.0.0.1"), (s.ip_to, "127.0.0.1"), (s.ids, "1"), (s.ports, str(self.dev.port))):
            entry.delete(0, "end"); entry.insert(0, value)
        s.start_search()
        for _ in range(80):
            self.app.update()
            if not s._searching:
                break
            time.sleep(0.05)
        self.assertEqual(len(s.found.get_children()), 1)
        s.use_selected()
        self.assertEqual((s.host.get(), s.unit.get()), ("127.0.0.1", "1"))

    def test_display_definition_and_serial_scan(self):
        import time
        s = self.app.screens["modbus_test"]
        s._last = ({"mode": 0, "fn": 3, "start": 10}, [1, 2])
        s.hex_address.set(True); s.zeros.set(True); s._redraw()
        self.assertEqual(s.tree.item(s.tree.get_children()[0])["values"][0], "0x000A")
        s.columns.current(0); s._redraw()
        self.assertEqual(len(s.tree.cget("displaycolumns")), 2)
        dev = FakeRtuDevice()
        try:
            s.mode.current(1); s._mode_changed()
            s.com.set(f"socket://127.0.0.1:{dev.port}")
            s.toggle_search()
            for name, on in s.scan_bauds.items():
                on.set(name == "9600")
            for name, on in s.scan_parities.items():
                on.set(name == "Even")
            s.ids.delete(0, "end"); s.ids.insert(0, "1")
            s.start_search()
            for _ in range(80):
                self.app.update()
                if not s._searching:
                    break
                time.sleep(0.05)
            self.assertEqual(s.results()[0][:3], [f"socket://127.0.0.1:{dev.port}", "9600 8E1", "1"])
            s.use_selected()
            self.assertEqual((s.baud.get(), s.parity.get()), ("9600", "Even"))
        finally:
            dev.close()

    def _finish(self, flag):
        import time
        for _ in range(100):
            self.app.update()
            if not flag():
                return
            time.sleep(0.05)

    def test_address_scan_find_and_export(self):
        import os
        import tempfile
        s = self.app.screens["modbus_test"]
        s.host.insert(0, "127.0.0.1"); s.port.delete(0, "end"); s.port.insert(0, str(self.dev.port))
        s.toggle_address()
        s.range_length.delete(0, "end"); s.range_length.insert(0, "9")
        s.per_query.delete(0, "end"); s.per_query.insert(0, "3")
        s.start_address_scan()
        self._finish(lambda: s._address_scanning)
        rows = s.scan_rows()
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[0], (0, "1000"))
        s.find_value.insert(0, rows[1][1]); s.find_next()
        self.assertEqual(s.range_tree.item(s.range_tree.selection()[0])["values"][0], 1)
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "scan.csv")
            s.export_scan(out)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(len(f.read().split()), 10)

    def test_descriptions_colours_and_traffic_click(self):
        import os
        import tempfile
        s = self.app.screens["modbus_test"]
        self.app.show_screen("modbus_test")
        s._last = ({"mode": 0, "unit": 1, "fn": 3, "start": 0}, [10, 20])
        s._redraw()
        s.set_note((1, 3, 1), description="temperature", colour="Yellow")
        self.assertEqual(s.columns.current(), 0)
        second = s.tree.item(s.tree.get_children()[1])
        self.assertEqual((second["values"][1], list(second["tags"])), ("20  ; temperature", ["Yellow"]))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "s.json")
            s.save_setup(path)
            s.notes = {}
            s.open_setup(path)
        self.assertEqual(s.notes, {(1, 3, 1): ["temperature", "Yellow"]})
        s.show_traffic.set(True); s._traffic_toggled()
        s._traffic(ms.build_request(1, 1, 3, 768, 2), b"")
        self.app.update()
        x, y, _, height = s.raw.bbox("1.0")

        class Click:
            pass
        click = Click(); click.x, click.y = x + 2, y + height // 2
        s._explain_line(click)
        self.assertIn("Request: start address 768, count 2", s.explain.cget("text"))

    def test_rtu_over_tcp_scan(self):
        dev = FakeRtuDevice()
        try:
            found = []
            ms.search_ips(["127.0.0.1"], [dev.port], [1], timeout=2.0, rtu=True, found=lambda *a: found.append(a))
            self.assertEqual(found[0][:3], ("127.0.0.1", dev.port, 1))
        finally:
            dev.close()

    def test_add_to_tags_export_and_setup(self):
        import os
        import tempfile
        s = self.app.screens["modbus_test"]
        s.host.insert(0, "127.0.0.1"); s.port.delete(0, "end"); s.port.insert(0, str(self.dev.port))
        s.count.delete(0, "end"); s.count.insert(0, "3")
        s.read_once()
        self.assertTrue(self._wait(s, "OK: 3 value(s)"))
        s.add_to_tags()
        conn = next(c for c in self.app.connections.values() if c.protocol == "modbus_tcp")
        self.assertEqual([t["name"] for t in conn.tags], ["holding_0", "holding_1", "holding_2"])
        s.add_to_tags()                                     # again: nothing is doubled
        self.assertEqual(len(conn.tags), 3)
        with tempfile.TemporaryDirectory() as folder:
            out, setup = os.path.join(folder, "v.csv"), os.path.join(folder, "s.json")
            s.export_csv(out)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read().split()[:2], ["address,value", "0,1000"])
            s.save_setup(setup)
            s.host.delete(0, "end")
            s.open_setup(setup)
            self.assertEqual(s.host.get(), "127.0.0.1")

    def test_reference_and_hex_addresses(self):
        screen = self.app.screens["modbus_test"]
        self.assertEqual(screen._parse_address("0x1F", 3), 31)
        self.assertEqual(screen._parse_address("1Fh", 3), 31)
        screen.style.current(1)
        self.assertEqual(screen._parse_address("40101", 3), 100)
        self.assertEqual(screen._parse_address("100", 3), 100)           # a short number is still a plain address
        with self.assertRaises(ValueError):
            screen._parse_address("30001", 3)                             # that is an input register
        self.assertEqual(screen._address(0, 3), "40001")
        self.assertEqual(screen._address(0, 4), "30001")
        self.assertEqual(screen._address(20000, 3), "420001")             # too large for five digits
        screen.style.current(2)
        self.assertEqual(screen._address(0, 1), "000001")

    def test_a_failed_answer_is_red_and_a_line_can_be_copied(self):
        screen = self.app.screens["modbus_test"]
        screen._traffic(b"\x01\x02", b"", "no answer")
        ranges = screen.raw.tag_ranges("bad")
        self.assertIn("no answer", screen.raw.get(ranges[0], ranges[1]))
        screen.copy_traffic("1", True)
        self.assertEqual(screen.clipboard_get(), "01 02")


class Helpers(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(ms.format_values([65535, 1], 10, 0, "int16"), [(10, "-1"), (11, "1")])
        self.assertEqual(ms.format_values([0x3F80, 0], 0, 1, "float32"), [(1, "1")])
        self.assertEqual(ms.format_values([1, 2, 3], 0, 0, "uint32")[-1], (2, "--"))

    def test_wide_and_text_formats(self):
        one = lambda words, fmt, order="ABCD": ms.format_values(words, 0, 0, fmt, order)[0][1]
        self.assertEqual(one([0, 0, 0, 5], "int64"), "5")
        self.assertEqual(one([5, 0, 0, 0], "uint64", "CDAB"), "5")
        self.assertEqual(one([0x3FF0, 0, 0, 0], "float64"), "1")
        self.assertEqual(one([0x3C00], "float16"), "1")
        self.assertEqual(one([0x4142], "text"), "AB")
        self.assertEqual(one([0x4142], "text", "BADC"), "BA")
        self.assertEqual(one([1, 2], "int64"), "--")

    def test_decode_message(self):
        self.assertIn("Request: start address 0, count 2", ms.decode_message("00 01 00 00 00 06 01 03 00 00 00 02"))
        self.assertIn("Answer, registers: 1000", ms.decode_message("00 01 00 00 00 05 01 03 02 03 E8"))
        frame = ms.hexdump(ms.build_rtu_request(1, 3, 0, 2))
        self.assertIn("CRC: correct", ms.decode_message(frame, rtu=True))
        with self.assertRaises(ms.ModbusError):
            ms.decode_message("zz")

    def test_ranges(self):
        self.assertEqual(ms.ip_range("10.0.0.254", "10.0.1.1"), ["10.0.0.254", "10.0.0.255", "10.0.1.0", "10.0.1.1"])
        self.assertEqual(ms.id_range("1-3,7"), [1, 2, 3, 7])
        for bad in (("10.0.0.2", "10.0.0.1"), ("10.0.0.1", "10.1.0.1"), ("10", "11")):
            with self.assertRaises(ValueError):
                ms.ip_range(*bad)


if __name__ == "__main__":
    unittest.main()
