"""A ModScan-style Modbus TCP master for testing a device on site: read coils / discrete inputs / holding / input registers, see every
value in decimal, hex, binary and as 32-bit numbers, see the raw request and response bytes, the PLC's exception in words, the response
time and counters, and find which unit IDs answer.

READ ONLY: only function codes 1 to 4 exist here. There is no function that writes (standing rule 5). Modbus TCP (Ethernet) and Modbus RTU over a serial
port (RS-485 / RS-232, needs the pyserial package). Written from the Modbus specification; OpenModScan (MIT, C++/Qt) was used as a feature reference only, no code was copied.
"""
import re
import socket
import struct
import time

FUNCTIONS = {1: "Coils (01)", 2: "Discrete inputs (02)", 3: "Holding registers (03)", 4: "Input registers (04)"}
MAX_COUNT = {1: 2000, 2: 2000, 3: 125, 4: 125}
EXCEPTIONS = {
    1: "Illegal function: the device does not support this function code.",
    2: "Illegal data address: the device has no register at that address (try the other address base 0/1, or a smaller count).",
    3: "Illegal data value: the count or a value is not accepted.",
    4: "Device failure: the device could not do it (it is faulty or busy).",
    5: "Acknowledge: the device accepted but is still working on it.",
    6: "Device busy: try again in a moment.",
    8: "Memory parity error in the device.",
    10: "Gateway path unavailable: the gateway cannot reach the device behind it.",
    11: "Gateway target did not answer: the device behind the gateway is off or the unit ID is wrong.",
}
WORD_ORDERS = {"ABCD": "ABCD (big-endian)", "CDAB": "CDAB (words swapped)", "BADC": "BADC (bytes swapped)", "DCBA": "DCBA (little-endian)"}


class ModbusError(Exception):
    """A problem in words: the PLC's exception, a timeout, a refused connection, a damaged answer."""


def exception_text(code):
    return EXCEPTIONS.get(code, f"Exception code {code}.")


def build_request(tid, unit, fn, start, count):
    """The Modbus TCP frame for a READ (functions 1 to 4 only)."""
    if fn not in FUNCTIONS:
        raise ValueError("only the read functions 1 to 4 exist in this tool")
    if not 0 <= start <= 65535 or not 1 <= count <= MAX_COUNT[fn] or not 0 <= unit <= 255:
        raise ValueError(f"address 0-65535, unit 0-255 and count 1-{MAX_COUNT[fn]} for function {fn}")
    pdu = struct.pack(">BHH", fn, start, count)
    return struct.pack(">HHHB", tid & 0xFFFF, 0, len(pdu) + 1, unit) + pdu


def parse_response(frame, fn, count):
    """-> list of values: bits (0/1) for functions 1 and 2, unsigned 16-bit words for 3 and 4. Raises ModbusError in words."""
    if len(frame) < 9:
        raise ModbusError(f"the answer is too short ({len(frame)} bytes): not a Modbus TCP answer")
    rfn = frame[7]
    if rfn == fn | 0x80:
        raise ModbusError(f"the device answered with an exception: {exception_text(frame[8])}")
    if rfn != fn:
        raise ModbusError(f"the answer is for function {rfn}, not {fn}")
    n = frame[8]
    data = frame[9:9 + n]
    if len(data) != n:
        raise ModbusError("the answer is cut short")
    if fn in (1, 2):
        return [(data[i // 8] >> (i % 8)) & 1 for i in range(count) if i // 8 < len(data)]
    return list(struct.unpack(">" + "H" * (n // 2), data[:n - n % 2]))


class Stats:
    def __init__(self):
        self.sent = self.ok = self.exceptions = self.timeouts = self.errors = 0
        self.last_ms = None

    def line(self):
        return (f"sent {self.sent}   ok {self.ok}   exceptions {self.exceptions}   timeouts {self.timeouts}   other errors {self.errors}"
                + (f"   last answer {self.last_ms:.0f} ms" if self.last_ms is not None else ""))


def read(host, port, unit, fn, start, count, timeout=2.0, stats=None, tid=1):
    """One read. -> {"values", "request", "response", "ms"}; raises ModbusError in words. `stats` (a Stats) is updated."""
    req = build_request(tid, unit, fn, start, count)
    if stats:
        stats.sent += 1
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(req)
            head = _recv(s, 7)
            length = struct.unpack(">H", head[4:6])[0]
            body = _recv(s, max(length - 1, 0))
    except socket.timeout:
        if stats:
            stats.timeouts += 1
        raise ModbusError(f"no answer within {timeout:g} s: wrong IP or port, a firewall, or the unit ID is not served (some devices stay silent)")
    except ConnectionRefusedError:
        if stats:
            stats.errors += 1
        raise ModbusError("connection refused: nothing listens on that port (Modbus is usually 502)")
    except OSError as exc:
        if stats:
            stats.errors += 1
        raise ModbusError(f"network error: {exc}")
    ms = (time.perf_counter() - t0) * 1000
    frame = head + body
    if stats:
        stats.last_ms = ms
    try:
        values = parse_response(frame, fn, count)
    except ModbusError as exc:
        if stats:
            if "exception" in str(exc):
                stats.exceptions += 1
            else:
                stats.errors += 1
        exc.request, exc.response = req, frame
        raise
    if stats:
        stats.ok += 1
    return {"values": values, "request": req, "response": frame, "ms": ms}


def _recv(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ModbusError("the device closed the connection before it answered")
        buf += chunk
    return buf


def hexdump(b):
    return " ".join(f"{x:02X}" for x in b)


# --- showing the registers ---------------------------------------------------------------------------------------
def _pair(hi, lo, order):
    """Four bytes from two words in the given word/byte order, returned as big-endian bytes ready for struct."""
    a, b = hi >> 8, hi & 255
    c, d = lo >> 8, lo & 255
    return {"ABCD": bytes((a, b, c, d)), "CDAB": bytes((c, d, a, b)), "BADC": bytes((b, a, d, c)), "DCBA": bytes((d, c, b, a))}[order]


def describe_words(values, start, base=0, order="ABCD"):
    """One row per register: address (shown in the chosen base), unsigned, signed, hex, binary, and the 32-bit readings of this word with the next."""
    rows = []
    for i, w in enumerate(values):
        row = {"address": start + i + base, "unsigned": w, "signed": w - 65536 if w >= 32768 else w, "hex": f"0x{w:04X}", "binary": f"{w:016b}"}
        if i + 1 < len(values):
            raw = _pair(w, values[i + 1], order)
            row["uint32"] = struct.unpack(">I", raw)[0]
            row["int32"] = struct.unpack(">i", raw)[0]
            f = struct.unpack(">f", raw)[0]
            row["float32"] = f if f == f and abs(f) < 3.4e38 else None
        else:
            row["uint32"] = row["int32"] = row["float32"] = None
        rows.append(row)
    return rows


def describe_bits(values, start, base=0):
    return [{"address": start + i + base, "value": v} for i, v in enumerate(values)]


# --- which unit IDs answer ---------------------------------------------------------------------------------------
def sweep_units(host, port, units, fn=3, address=0, timeout=0.6, stop=lambda: False, progress=None, reader=None):
    """Ask a one-register read of every unit ID. A device that answers with an EXCEPTION is alive too (it just has no such register).
    -> [(unit, "answers" | "exception: ...")]; silence is not listed."""
    found = []
    for n, u in enumerate(units):
        if stop():
            break
        try:
            if reader:
                reader(u, fn, address, 1, timeout)                 # e.g. a Modbus RTU read on a serial port
            else:
                read(host, port, u, fn, address, 1, timeout=timeout, tid=u + 1)
            found.append((u, "answers"))
        except ModbusError as exc:
            if "exception" in str(exc):
                found.append((u, str(exc)))
        if progress:
            progress(n + 1, len(units))
    return found


# --- Modbus RTU over a serial port ---------------------------------------------------------------------------------
def crc16(data):
    """The Modbus CRC-16 (polynomial 0xA001, start 0xFFFF) of the bytes, as an int; it is sent low byte first."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_rtu_request(unit, fn, start, count):
    """The RTU frame for a READ (functions 1 to 4 only): unit, function, address, count, CRC (low byte first)."""
    if fn not in FUNCTIONS:
        raise ValueError("only the read functions 1 to 4 exist in this tool")
    if not 0 <= start <= 65535 or not 1 <= count <= MAX_COUNT[fn] or not 0 <= unit <= 255:
        raise ValueError(f"address 0-65535, unit 0-255 and count 1-{MAX_COUNT[fn]} for function {fn}")
    body = struct.pack(">BBHH", unit, fn, start, count)
    return body + struct.pack("<H", crc16(body))


def parse_rtu_response(frame, unit, fn, count):
    """Like parse_response, for an RTU frame: checks the CRC and the unit first. Raises ModbusError in words."""
    if len(frame) < 5:
        raise ModbusError(f"the answer is too short ({len(frame)} bytes)")
    if struct.unpack("<H", frame[-2:])[0] != crc16(frame[:-2]):
        raise ModbusError("the answer has a wrong CRC: noise on the line, a wrong baud rate or parity, or A and B swapped")
    if frame[0] != unit:
        raise ModbusError(f"the answer is from unit {frame[0]}, not {unit}")
    return parse_response(b"\x00\x00\x00\x00\x00\x00" + frame[:-2], fn, count)


PARITIES = {"N": "None", "E": "Even", "O": "Odd"}


def list_ports():
    """[(device, description)] of the serial ports this computer has, or [] when pyserial is missing. USB adapters first, then built-in ports, Bluetooth last; COM5 before COM11."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    return order_ports([(p.device, p.description or "", p.hwid or "") for p in lp.comports()])


def order_ports(found):
    """[(device, description, hardware id)] -> [(device, description)]: USB, built-in, Bluetooth, each by number."""
    def key(port):
        number = re.search(r"\d+$", port[0])
        kind = 2 if is_bluetooth(port[1]) or "BTHENUM" in port[2].upper() else 0 if "USB" in port[2].upper() else 1
        return kind, int(number[0]) if number else 0, port[0]
    return [(device, "Bluetooth" if key((device, text, hwid))[0] == 2 else " ".join(text.replace(f"({device})", "").split())) for device, text, hwid in sorted(found, key=key)]


def is_bluetooth(text):
    return "bluetooth" in text.lower()


def port_label(device, text):
    """What a list shows: 'COM5  USB-SERIAL CH340'."""
    return f"{device}  {text}".strip() if text and text != "n/a" else device


def port_of(label):
    """The port in a list entry: 'COM5  USB-SERIAL CH340' -> 'COM5'. A typed port or address stays as it is."""
    return (label or "").strip().split("  ")[0].strip()


def first_wired(ports):
    """The port to offer: the first one that is not Bluetooth, or ''. A Bluetooth port is never an RS485 adapter."""
    return next((device for device, text in ports if not is_bluetooth(text)), "")


REST_S = 0.1                            # a Selec MFM384 drops a request that comes right after its own answer (seen 2027-01-01: 0 ms every second read lost, 100 ms none)
_answered = {}                          # port -> when a device on it last answered


def _rest(port):
    """Wait until the line has been quiet for REST_S since the last answer. Not for a network address (socket://)."""
    left = _answered.get(port, 0) + REST_S - time.perf_counter() if "://" not in str(port) else 0
    if left > 0:
        time.sleep(left)


def read_rtu(port, baud, parity, stopbits, unit, fn, start, count, timeout=1.0, stats=None, bytesize=8, flow="none", dtr=None, rts=None, gap_us=0):
    """One read over a serial port (or any pyserial URL such as socket://host:port). -> like read(); raises ModbusError in words."""
    try:
        import serial
    except ImportError:
        raise ModbusError("Modbus RTU needs the pyserial package: python -m pip install pyserial")
    req = build_rtu_request(unit, fn, start, count)
    _rest(port)
    if stats:
        stats.sent += 1
    t0 = time.perf_counter()
    try:
        ser = serial.serial_for_url(port, baudrate=int(baud), parity=parity, stopbits=int(stopbits), bytesize=int(bytesize), timeout=timeout,
                                    rtscts=flow == "rts/cts", xonxoff=flow == "xon/xoff")
        if dtr is not None:
            ser.dtr = dtr
        if rts is not None and flow != "rts/cts":
            ser.rts = rts
    except (serial.SerialException, ValueError, OSError) as exc:
        if stats:
            stats.errors += 1
        raise ModbusError(f"cannot open {port}: {exc} (is it in use by another program, or unplugged?)")
    try:
        with ser:
            ser.reset_input_buffer()
            until = time.perf_counter() + gap_us / 1e6             # inter-frame delay: too short for sleep(), so wait in a loop
            while time.perf_counter() < until:
                pass
            ser.write(req)
            head = ser.read(3)
            if len(head) < 3:
                if stats:
                    stats.timeouts += 1
                raise ModbusError(f"no answer within {timeout:g} s: wrong unit ID, baud rate or parity, A and B swapped, or the device is off")
            more = 2 if head[1] & 0x80 else head[2] + 2
            rest = ser.read(more)
            _answered[port] = time.perf_counter()
            frame = head + rest
            if len(rest) < more:
                if stats:
                    stats.errors += 1
                err = ModbusError("the answer is cut short: noise on the line or a wrong baud rate")
                err.request, err.response = req, frame
                raise err
    except serial.SerialException as exc:
        if stats:
            stats.errors += 1
        raise ModbusError(f"serial port error: {exc}")
    ms = (time.perf_counter() - t0) * 1000
    if stats:
        stats.last_ms = ms
    try:
        values = parse_rtu_response(frame, unit, fn, count)
    except ModbusError as exc:
        if stats:
            if "exception" in str(exc):
                stats.exceptions += 1
            else:
                stats.errors += 1
        exc.request, exc.response = req, frame
        raise
    if stats:
        stats.ok += 1
    return {"values": values, "request": req, "response": frame, "ms": ms}


# --- value formats ------------------------------------------------------------------------------------------------
FORMATS = ("int16", "uint16", "hex", "binary", "text", "float16", "int32", "uint32", "float32", "int64", "uint64", "float64")
WIDE = {"int32": (2, ">i"), "uint32": (2, ">I"), "float32": (2, ">f"), "int64": (4, ">q"), "uint64": (4, ">Q"), "float64": (4, ">d")}


def _join(words, order):
    """The registers of one value as big-endian bytes. CDAB and DCBA take the registers last first; BADC and DCBA swap the two bytes of each."""
    words = list(words)[::-1] if order in ("CDAB", "DCBA") else list(words)
    swap = order in ("BADC", "DCBA")
    return b"".join(struct.pack("<H" if swap else ">H", w) for w in words)


def format_values(values, start, base=0, fmt="int16", order="ABCD"):
    """-> [(address, text)] in one format. A 32-bit value takes two registers and a 64-bit one four, so the address steps by that.
    16-bit formats follow the byte order only (BADC and DCBA swap the two bytes)."""
    if fmt in WIDE:
        step, code = WIDE[fmt]
        out = []
        for i in range(0, len(values), step):
            words = values[i:i + step]
            if len(words) < step:
                out.append((start + i + base, "--"))                       # not enough registers were read for a whole value
                continue
            v = struct.unpack(code, _join(words, order))[0]
            out.append((start + i + base, f"{v:.6g}" if fmt == "float32" else f"{v:.15g}" if fmt == "float64" else str(v)))
        return out
    out = []
    for i, w in enumerate(values):
        if order in ("BADC", "DCBA"):
            w = ((w & 255) << 8) | (w >> 8)
        if fmt == "int16":
            text = str(w - 65536 if w >= 32768 else w)
        elif fmt == "uint16":
            text = str(w)
        elif fmt == "hex":
            text = f"0x{w:04X}"
        elif fmt == "binary":
            text = f"{w:016b}"
        elif fmt == "float16":
            text = f"{struct.unpack('>e', struct.pack('>H', w))[0]:.5g}"
        else:                                                              # text: two characters a register
            text = "".join(chr(c) if 32 <= c < 127 else "." for c in (w >> 8, w & 255))
        out.append((start + i + base, text))
    return out


# --- reading pasted bytes (ModScan's "message parser") ------------------------------------------------------------
def decode_message(text, rtu=False, kind=None):
    """Explain a request or answer pasted as hex bytes. -> list of lines. Nothing is sent. Raises ModbusError in words."""
    cleaned = text.replace("0x", " ").replace("0X", " ").replace(",", " ").replace(":", " ").replace("-", " ")
    try:
        data = bytes.fromhex("".join(p.zfill(2) if len(p) == 1 else p for p in cleaned.split()))
    except ValueError:
        raise ModbusError("type the bytes as hex, for example 01 03 00 00 00 02")
    lines = []
    if rtu:
        if len(data) < 4:
            raise ModbusError("an RTU message has at least 4 bytes")
        good = struct.unpack("<H", data[-2:])[0] == crc16(data[:-2])
        lines.append("CRC: correct" if good else f"CRC: WRONG (should be {hexdump(struct.pack('<H', crc16(data[:-2])))})")
        unit, pdu = data[0], data[1:-2]
    else:
        if len(data) < 8:
            raise ModbusError("a TCP message has at least 8 bytes")
        tid, proto, length = struct.unpack(">HHH", data[:6])
        lines.append(f"Transaction {tid}, protocol {proto}, length {length}" + ("" if length == len(data) - 6 else f" (but {len(data) - 6} bytes follow)"))
        unit, pdu = data[6], data[7:]
    lines.append(f"Device ID {unit}")
    fn = pdu[0]
    if fn & 0x80:
        lines.append(f"Exception to function {fn & 0x7F}: {exception_text(pdu[1]) if len(pdu) > 1 else 'no code'}")
        return lines
    lines.append(f"Function {FUNCTIONS.get(fn, f'{fn:02d} (not a read function)')}")
    if fn not in FUNCTIONS:
        return lines
    body = pdu[1:]
    looks_answer = bool(body) and body[0] == len(body) - 1
    looks_request = len(body) == 4
    if looks_answer and kind != "request":
        payload = body[1:]
        if fn in (1, 2):
            lines.append("Answer, bits: " + " ".join(str((b >> i) & 1) for b in payload for i in range(8)))
        else:
            lines.append("Answer, registers: " + " ".join(str(w) for w, in struct.iter_unpack(">H", payload[:len(payload) // 2 * 2])))
    if looks_request and kind != "answer":
        start, count = struct.unpack(">HH", body)
        lines.append(("Or a request" if looks_answer and kind is None else "Request") + f": start address {start}, count {count}")
    if not (looks_answer and kind != "request") and not (looks_request and kind != "answer"):
        lines.append("Data: " + hexdump(body))
    return lines


# --- finding devices on a range of addresses ----------------------------------------------------------------------
MAX_SEARCH_HOSTS = 1024


def ip_range(first, last):
    """['192.168.1.1', ...] from first to last. ValueError in words."""
    try:
        a, b = (struct.unpack(">I", socket.inet_aton(x))[0] for x in (first.strip(), last.strip()) if x.count(".") == 3)
    except (OSError, ValueError):
        raise ValueError("type both addresses in full, for example 192.168.1.1")
    if b < a:
        raise ValueError("the second address is lower than the first")
    if b - a + 1 > MAX_SEARCH_HOSTS:
        raise ValueError(f"at most {MAX_SEARCH_HOSTS} addresses at a time")
    return [socket.inet_ntoa(struct.pack(">I", n)) for n in range(a, b + 1)]


def id_range(text):
    """'1-10' or '1,3,5' -> [1, ..]. ValueError in words."""
    ids = []
    try:
        for part in text.split(","):
            lo, _, hi = part.partition("-")
            ids.extend(range(int(lo), int(hi or lo) + 1))
    except ValueError:
        raise ValueError("device IDs look like 1-10 or 1,2,5")
    if not ids or min(ids) < 0 or max(ids) > 255:
        raise ValueError("device IDs are 0 to 255")
    return sorted(set(ids))


def port_range(text):
    """'502' or '502-505' or '502,1502' -> [502, ..]. ValueError in words."""
    ports = []
    try:
        for part in text.split(","):
            lo, _, hi = part.partition("-")
            ports.extend(range(int(lo), int(hi or lo) + 1))
    except ValueError:
        raise ValueError("ports look like 502 or 502-505")
    if not ports or min(ports) < 1 or max(ports) > 65535 or len(set(ports)) > 16:
        raise ValueError("ports are 1 to 65535, at most 16 at a time")
    return sorted(set(ports))


def _ask(reader, ids, fn, address, count, timeout, retries, stop, found):
    """Ask every ID once (and again `retries` times if silent). found(unit, note). -> how many answered."""
    answered = 0
    for unit in ids:
        for _ in range(retries + 1):
            if stop():
                return answered
            try:
                reader(unit, fn, address, count, timeout)
                note = "answers"
            except ModbusError as exc:
                if "exception" not in str(exc):
                    continue
                note = str(exc)
            answered += 1
            found(unit, note)
            break
    return answered


def search_ips(hosts, ports, ids, timeout=0.5, stop=lambda: False, progress=None, found=None, workers=16, fn=3, address=0, count=1, retries=0, rtu=False):
    """For each address and port: is it open, and which device IDs answer a read? Read only.
    `found(ip, port, unit_or_None, note)` is called for each result; unit None = the port is open but no ID answered."""
    from concurrent.futures import ThreadPoolExecutor
    found = found or (lambda *a: None)

    def one(target):
        ip, port = target
        if stop():
            return
        try:
            socket.create_connection((ip, port), timeout=timeout).close()
        except OSError:
            return
        if rtu:
            def reader(u, f, a, c, t):
                return read_rtu(f"socket://{ip}:{port}", 9600, "N", 1, u, f, a, c, t)
        else:
            def reader(u, f, a, c, t):
                return read(ip, port, u, f, a, c, timeout=t)
        answered = _ask(reader, ids, fn, address, count, timeout, retries, stop,
                        lambda unit, note: found(ip, port, unit, note))
        if not answered and not stop():
            found(ip, port, None, "port open, no device ID answered")

    targets = [(ip, port) for ip in hosts for port in ports]
    workers = 1 if rtu else workers                   # a serial gateway carries one request at a time
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 64))) as pool:
        for n, _ in enumerate(pool.map(one, targets), 1):
            if progress:
                progress(n, len(targets))


def search_serial(port, bauds, parities, stopbits, ids, timeout=0.5, stop=lambda: False, progress=None, found=None, fn=3, address=0, count=1,
                  retries=0, bytesizes=(8,)):
    """Try every baud rate / parity / stop bits on a serial line and ask every device ID. Read only.
    `found(baud, bytesize, parity, stopbits, unit, note)`. A port that cannot be opened raises ModbusError."""
    found = found or (lambda *a: None)
    combos = [(b, d, p, s) for b in bauds for d in bytesizes for p in parities for s in stopbits]
    try:
        import serial
        serial.serial_for_url(port).close()
    except ImportError:
        raise ModbusError("Modbus RTU needs the pyserial package: python -m pip install pyserial")
    except (serial.SerialException, ValueError, OSError) as exc:
        raise ModbusError(f"cannot open {port}: {exc} (is it in use by another program, or unplugged?)")
    for n, (baud, bits, parity, stop_bits) in enumerate(combos, 1):
        if stop():
            return
        _ask(lambda u, f, a, c, t: read_rtu(port, baud, parity, stop_bits, u, f, a, c, t, bytesize=bits), ids, fn, address, count, timeout,
             retries, stop, lambda unit, note: found(baud, bits, parity, stop_bits, unit, note))
        if progress:
            progress(n, len(combos))


# --- reading a whole range in blocks ("address scan") -------------------------------------------------------------
def read_range(reader, unit, fn, start, length, per_query, timeout, stop=lambda: False):
    """Yield (address, count, result, error) block by block. reader(unit, fn, start, count, timeout) -> like read().
    A block that fails is reported and the scan goes on."""
    if not (0 <= start <= 65535 and 1 <= length <= 65536 - start):
        raise ValueError("the range must stay within addresses 0 to 65535")
    if not 1 <= per_query <= MAX_COUNT[fn]:
        raise ValueError(f"registers per query: 1 to {MAX_COUNT[fn]}")
    for first in range(start, start + length, per_query):
        if stop():
            return
        count = min(per_query, start + length - first)
        try:
            yield first, count, reader(unit, fn, first, count, timeout), None
        except ModbusError as exc:
            yield first, count, None, exc


def format_sparse(words, start, base=0, fmt="int16", order="ABCD"):
    """Like format_values, for a list in which an unread register is None: a value that needs one is shown as '--'."""
    step = WIDE[fmt][0] if fmt in WIDE else 1
    out = []
    for i in range(0, len(words), step):
        chunk = words[i:i + step]
        if len(chunk) < step or None in chunk:
            out.append((start + i + base, "--"))
        else:
            out.append(format_values(chunk, start + i, base, fmt, order)[0])
    return out
