import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import modbus_scan  # noqa: E402
import serial_capture as sc  # noqa: E402


def framed(body):
    """unit+fn+... body, CRC appended low-byte-first (the wire format)."""
    return body + struct.pack("<H", modbus_scan.crc16(body))


def read_request(unit, fn, addr, count):
    return modbus_scan.build_rtu_request(unit, fn, addr, count)


def read_response(unit, fn, registers):
    data = b"".join(struct.pack(">H", v) for v in registers)
    return framed(struct.pack(">BBB", unit, fn, len(data)) + data)


def exception_frame(unit, fn, code):
    return framed(struct.pack(">BBB", unit, fn | 0x80, code))


class FindFrames(unittest.TestCase):
    def test_a_request_and_response_back_to_back(self):
        buf = read_request(5, 3, 100, 2) + read_response(5, 3, [70, 0])
        frames = sc.find_frames(buf)
        self.assertEqual([f["kind"] for f in frames], ["request", "response"])
        self.assertEqual(frames[1]["end"], len(buf))                 # the whole buffer was consumed

    def test_noise_between_frames_is_skipped(self):
        buf = b"\x00\xff\xaa" + read_request(1, 4, 0, 1) + b"\x11\x22" + read_response(1, 4, [42])
        frames = sc.find_frames(buf)
        self.assertEqual([f["kind"] for f in frames], ["request", "response"])

    def test_exception_reply(self):
        buf = exception_frame(9, 3, 2)
        frames = sc.find_frames(buf)
        self.assertEqual(len(frames), 1)
        self.assertEqual((frames[0]["kind"], frames[0]["exception_code"]), ("exception", 2))

    def test_write_single_register_is_seen_not_acted_on(self):
        body = struct.pack(">BBHH", 2, 6, 10, 777)
        buf = framed(body)
        frames = sc.find_frames(buf)
        self.assertEqual(frames[0]["kind"], "write_single")
        self.assertEqual((frames[0]["address"], frames[0]["value"]), (10, 777))

    def test_write_multiple_registers(self):
        data = struct.pack(">HH", 11, 22)
        body = struct.pack(">BBHHB", 3, 16, 50, 2, len(data)) + data
        buf = framed(body)
        frames = sc.find_frames(buf)
        self.assertEqual(frames[0]["kind"], "write_multiple")
        self.assertEqual((frames[0]["address"], frames[0]["count"]), (50, 2))

    def test_garbage_only_finds_nothing(self):
        self.assertEqual(sc.find_frames(bytes(range(20))), [])

    def test_empty_buffer(self):
        self.assertEqual(sc.find_frames(b""), [])


class PairRequestsAndResponses(unittest.TestCase):
    def test_response_gets_registers_and_address_from_its_request(self):
        buf = read_request(5, 3, 100, 2) + read_response(5, 3, [70, 0])
        frames = sc.pair_requests_and_responses(sc.find_frames(buf))
        resp = frames[1]
        self.assertEqual(resp["registers"], [70, 0])
        self.assertEqual(resp["address"], 100)

    def test_bits_response_for_coils(self):
        data = bytes([0b00000101])                                     # bits 0 and 2 on
        buf = read_request(1, 1, 0, 3) + framed(struct.pack(">BBB", 1, 1, 1) + data)
        frames = sc.pair_requests_and_responses(sc.find_frames(buf))
        self.assertEqual(frames[1]["bits"], [1, 0, 1])

    def test_response_with_no_preceding_request_still_decodes(self):
        buf = read_response(7, 4, [1, 2, 3])
        frames = sc.pair_requests_and_responses(sc.find_frames(buf))
        self.assertEqual(frames[0]["registers"], [1, 2, 3])
        self.assertNotIn("address", frames[0])


class Describe(unittest.TestCase):
    def test_response_names_nonzero_registers(self):
        buf = read_response(5, 3, [0, 70])
        frame = sc.pair_requests_and_responses(sc.find_frames(buf))[0]
        text = sc.describe(frame)
        self.assertIn("non-zero: [(1, 70)]", text)

    def test_exception_uses_modbus_scan_wording(self):
        frame = sc.find_frames(exception_frame(1, 3, 2))[0]
        self.assertIn(modbus_scan.exception_text(2), sc.describe(frame))

    def test_write_is_labelled_as_seen_not_sent(self):
        body = struct.pack(">BBHH", 2, 6, 10, 777)
        frame = sc.find_frames(framed(body))[0]
        self.assertIn("not from this tool", sc.describe(frame))


if __name__ == "__main__":
    unittest.main()
