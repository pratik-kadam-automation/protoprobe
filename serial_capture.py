"""serial_capture.py -- a passive Modbus RTU / RS-485 sniffer: given a buffer of raw bytes already read off a serial
line, recover frame boundaries by brute force instead of trusting the standard 3.5-character silent-gap timing rule
(a USB-serial adapter, a busy line, or simple buffering in the reading code usually blurs that gap past use). Every
byte offset is tried; a frame is accepted only once its CRC-16 checks out, so garbage and partial frames are skipped
rather than misread. Reuses `modbus_scan.crc16` and `modbus_scan.EXCEPTIONS` so "what does this frame mean" is not
duplicated, and pairs with `capture.hexdump` for a raw view of one frame.

READ-ONLY and passive: this only classifies bytes already on the wire. Nothing here opens a serial port for writing
and nothing is ever sent. A write request from ANOTHER device on the bus (an HMI writing to a PLC, say) is reported
like any other traffic seen -- observing it is not the same as this tool performing one; ProtoProbe itself still
never writes to a PLC (standing rule 5).
"""
import struct

import modbus_scan

READ_FUNCTIONS = (1, 2, 3, 4)


def _crc_ok(frame):
    return len(frame) >= 4 and struct.unpack("<H", frame[-2:])[0] == modbus_scan.crc16(frame[:-2])


def classify_at(buf, start):
    """Every frame shape this library understands that could start at `buf[start:]` and has a correct CRC. More than
    one can match the same start (a short frame can share a CRC with noise inside a longer, correct one by chance):
    the caller keeps the longest."""
    if start + 2 > len(buf):
        return []
    unit, raw_fn = buf[start], buf[start + 1]
    base_fn, is_exception = raw_fn & 0x7F, bool(raw_fn & 0x80)
    out = []
    if is_exception and start + 5 <= len(buf):
        frame = buf[start:start + 5]
        if _crc_ok(frame):
            out.append({"start": start, "end": start + 5, "kind": "exception", "unit": unit, "function": base_fn,
                        "exception_code": frame[2], "frame": frame})
        return out                                          # the high bit means this can only be an exception reply
    if base_fn in READ_FUNCTIONS and start + 3 <= len(buf):            # read response: unit, fn, bytecount, data, crc
        byte_count = buf[start + 2]
        end = start + 3 + byte_count + 2
        if end <= len(buf) and _crc_ok(buf[start:end]):
            out.append({"start": start, "end": end, "kind": "response", "unit": unit, "function": base_fn,
                        "byte_count": byte_count, "frame": buf[start:end]})
    if base_fn in READ_FUNCTIONS and start + 8 <= len(buf):            # read request: unit, fn, addr(2), count(2), crc
        frame = buf[start:start + 8]
        if _crc_ok(frame):
            addr, count = struct.unpack(">HH", frame[2:6])
            out.append({"start": start, "end": start + 8, "kind": "request", "unit": unit, "function": base_fn,
                        "address": addr, "count": count, "frame": frame})
    if base_fn in (5, 6) and start + 8 <= len(buf):                    # write single coil/register: unit, fn, addr(2), value(2), crc
        frame = buf[start:start + 8]
        if _crc_ok(frame):
            addr, value = struct.unpack(">HH", frame[2:6])
            out.append({"start": start, "end": start + 8, "kind": "write_single", "unit": unit, "function": base_fn,
                        "address": addr, "value": value, "frame": frame})
    if base_fn == 16 and start + 9 <= len(buf):                        # write multiple registers: unit, fn, addr(2), count(2), bytecount(1), data, crc
        byte_count = buf[start + 6]
        end = start + 7 + byte_count + 2
        if end <= len(buf) and _crc_ok(buf[start:end]):
            addr, count = struct.unpack(">HH", buf[start + 2:start + 6])
            out.append({"start": start, "end": end, "kind": "write_multiple", "unit": unit, "function": base_fn,
                        "address": addr, "count": count, "byte_count": byte_count, "frame": buf[start:end]})
    return out


def find_frames(buf):
    """Scan every byte offset for a frame whose CRC checks out. Frames never overlap: once one is accepted, the scan
    continues right after it; a byte that starts no valid frame is simply skipped (noise, or the tail of a frame that
    was already consumed). When several shapes match the same start, the longest is kept."""
    frames, i = [], 0
    while i < len(buf):
        candidates = classify_at(buf, i)
        if candidates:
            best = max(candidates, key=lambda c: c["end"])
            frames.append(best)
            i = best["end"]
        else:
            i += 1
    return frames


def pair_requests_and_responses(frames):
    """Walk the frames in order and decode each read response (functions 1-4) into values: `registers` (a list of
    ints) for 3/4, `bits` (a list of 0/1) for 1/2. A response right after a request for the same unit and function
    also gets the request's `address`; a response with no matching request is still decoded, just without an address."""
    last_req, out = {}, []
    for f in frames:
        f = dict(f)
        if f["kind"] == "request":
            last_req[(f["unit"], f["function"])] = f
        elif f["kind"] == "response":
            req = last_req.pop((f["unit"], f["function"]), None)
            data = f["frame"][3:3 + f["byte_count"]]
            if f["function"] in (3, 4):
                f["registers"] = list(struct.unpack(f">{len(data) // 2}H", data)) if len(data) % 2 == 0 else []
            else:
                count = req["count"] if req else f["byte_count"] * 8
                f["bits"] = [(data[b // 8] >> (b % 8)) & 1 for b in range(min(count, len(data) * 8))]
            if req is not None:
                f["address"] = req["address"]
        out.append(f)
    return out


def describe(frame):
    """One short line for a frame, in the spirit of capture.annotate()."""
    kind, unit, fn = frame["kind"], frame["unit"], frame["function"]
    if kind == "exception":
        return f"unit {unit}: exception on function {fn}: {modbus_scan.exception_text(frame['exception_code'])}"
    if kind == "request":
        return f"unit {unit}: request, function {fn}, address {frame['address']}, count {frame['count']}"
    if kind in ("write_single", "write_multiple"):
        extra = f"value {frame['value']}" if kind == "write_single" else f"count {frame['count']}"
        return f"unit {unit}: write seen on the bus (not from this tool), function {fn}, address {frame['address']}, {extra}"
    if kind == "response":
        if "registers" in frame:
            nonzero = [(i, v) for i, v in enumerate(frame["registers"]) if v]
            return f"unit {unit}: response, function {fn}, {len(frame['registers'])} register(s)" + (f", non-zero: {nonzero}" if nonzero else "")
        if "bits" in frame:
            on = [i for i, b in enumerate(frame["bits"]) if b]
            return f"unit {unit}: response, function {fn}, {len(frame['bits'])} bit(s)" + (f", on: {on}" if on else "")
        return f"unit {unit}: response, function {fn}, {frame['byte_count']} byte(s) (no matching request seen)"
    return "unknown frame"
