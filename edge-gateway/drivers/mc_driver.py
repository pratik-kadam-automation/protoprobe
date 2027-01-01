"""
mc_driver.py

Mitsubishi MC Protocol (SLMP), 3E frame, binary mode, over TCP --
for the FX5U (and Q/L/iQ-R series generally).

There's no well-maintained lightweight pure-Python SLMP library that
plays nicely with a 256MB MIPS box, so this implements the 3E frame
format directly. It's ~120 lines and has zero external dependencies
beyond asyncio -- deliberately the cheapest driver in this set,
resource-wise.

Frame reference: batch read of word devices, binary communication,
QnA-compatible 3E frame, command 0401 / subcommand 0000.
"""

import asyncio
import logging
from .base_driver import BaseDriver

logger = logging.getLogger("edge_collector.mc")


class MCProtocolError(Exception):
    """A well-formed response came back with a nonzero end code -- the
    PLC understood the request and rejected it (bad address, out of
    range, etc). This means the connection itself is fine; only this
    one address is invalid. Deliberately NOT a ConnectionError/OSError
    subclass, so poll() treats it as a per-tag skip, not a fatal
    connection failure that aborts every other tag in the same batch."""
    pass


# Device code -> ASCII/binary code used in the 3E frame device field
DEVICE_CODES = {
    "D": 0xA8,   # Data register
    "M": 0x90,   # Internal relay (bit device -- word-read path not used here)
    "R": 0xAF,   # File register
    "W": 0xB4,   # Link register
    "X": 0x9C, "Y": 0x9D,                  # inputs and outputs (bits)
    "TN": 0xC2, "TS": 0xC1, "TC": 0xC0,    # timer: current value (word), contact (bit), coil (bit)
    "CN": 0xC5, "CS": 0xC4, "CC": 0xC3,    # counter: the same three
}
BIT_ONLY = ("X", "Y", "TS", "TC", "CS", "CC")       # read one by one, in bit units
BIT_DEVICES = BIT_ONLY + ("M",)                     # M can also be read 16 at a time, as a word
XY_BASES = {"octal": 8, "hex": 16}


def device_number(code, written, xy_numbers=None):
    """The number the PLC wants for a device as it is written in GX Works. X and Y are written in octal on FX and in hexadecimal on Q / L / iQ-R:
    the same X20 is another input, so it is never guessed. All other devices are typed in decimal here (W too)."""
    if code not in ("X", "Y"):
        return int(written)
    base = XY_BASES.get(str(xy_numbers or "").strip().lower())
    if base is None:
        raise ValueError(f"how {code} numbers are written is not set: edit the connection and choose octal (FX5U) or hex (Q, L, iQ-R) at X / Y numbers")
    try:
        return int(str(written).strip(), base)
    except ValueError:
        raise ValueError(f"{code}{written} is not a valid {'octal (digits 0 to 7)' if base == 8 else 'hexadecimal'} number") from None


def written_number(code, number, xy_numbers=None):
    """The reverse of device_number: how GX Works writes it."""
    if code not in ("X", "Y"):
        return number
    return format(number, "o" if XY_BASES[str(xy_numbers).strip().lower()] == 8 else "X")


class _UdpEndpoint(asyncio.DatagramProtocol):
    """Collects the replies of a connected UDP socket so a late or duplicate datagram can be told from the answer."""
    def __init__(self):
        self.replies = asyncio.Queue()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.replies.put_nowait(data)

    def error_received(self, exc):          # e.g. ICMP port unreachable: surface it on the next read
        self.replies.put_nowait(exc)


class MCProtocolDriver(BaseDriver):
    """interface keys: ip, port, transport ("tcp" default, or "udp"), local_ip (optional: the adapter to send from, for a
    laptop with more than one network card), timeout_s (default 1.0), retries (UDP only, default 1: a lost datagram is
    sent once more, a batch read is harmless to repeat)."""
    def __init__(self, group_id, group_config):
        super().__init__(group_id, group_config)
        self.reader = None
        self.writer = None
        self.udp = None

    def _transport_kind(self):
        t = str(self.config["interface"].get("transport", "tcp")).strip().lower()
        if t not in ("tcp", "udp"):
            raise ValueError(f"MC protocol transport must be tcp or udp, not {t!r}")
        return t

    async def connect(self):
        iface = self.config["interface"]
        if self._transport_kind() == "udp":
            loop = asyncio.get_running_loop()
            local = (iface["local_ip"], 0) if iface.get("local_ip") else None
            _, self.udp = await loop.create_datagram_endpoint(
                _UdpEndpoint, remote_addr=(iface["ip"], int(iface["port"])), local_addr=local)
        else:
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_connection(iface["ip"], iface["port"]),
                timeout=iface.get("timeout_s", 1.0),
            )
        self.connected = True
        logger.info("Connected: %s (%s)", self.group_id, self._transport_kind())

    async def disconnect(self):
        if self.writer:
            self.writer.close()
        if self.udp is not None and self.udp.transport is not None:
            self.udp.transport.close()
        self.udp = None
        self.connected = False

    async def poll(self) -> dict:
        if not self.connected:
            await self.connect()

        results = {}
        for tag in self.config["tags"]:
            try:
                code = tag["device_code"]
                number = device_number(code, tag["device_number"], self.config["interface"].get("xy_numbers"))
                if tag["data_type"] == "bit":
                    raw = await self._read_bit(code, number)
                elif code in BIT_ONLY:
                    raise ValueError(f"{code} is an on/off device: choose data type bit")
                else:
                    raw = self.decode_value(await self._read_words(code, number, 2 if "32" in tag["data_type"] else 1), tag["data_type"])
                scaled = self.apply_scaling(
                    raw, tag.get("multiplier", 1.0), tag.get("offset", 0.0)
                )
                results[tag["mqtt_key"]] = scaled
            except (asyncio.TimeoutError, ConnectionError, OSError):
                self.connected = False
                raise
            except Exception as e:
                logger.warning(
                    "[%s] tag %s decode error: %s", self.group_id, tag["name"], e
                )
        return results

    async def _exchange_tcp(self, frame: bytes) -> bytes:
        self.writer.write(frame)
        await self.writer.drain()

        header = await asyncio.wait_for(self.reader.readexactly(9), timeout=1.0)
        data_len = int.from_bytes(header[7:9], "little")
        return await asyncio.wait_for(self.reader.readexactly(data_len), timeout=1.0)

    async def _exchange_udp(self, frame: bytes) -> bytes:
        """One request datagram, one reply datagram (the same 3E frame as TCP). Replies left over from an earlier
        timed-out request are thrown away first, so an old answer is never taken for this one."""
        iface = self.config["interface"]
        timeout = float(iface.get("timeout_s", 1.0))
        attempts = 1 + int(iface.get("retries", 1))
        while not self.udp.replies.empty():
            self.udp.replies.get_nowait()
        for attempt in range(attempts):
            self.udp.transport.sendto(frame)
            try:
                reply = await asyncio.wait_for(self.udp.replies.get(), timeout=timeout)
            except asyncio.TimeoutError:
                if attempt == attempts - 1:
                    raise
                continue
            if isinstance(reply, Exception):
                raise ConnectionError(str(reply))
            if len(reply) < 11 or reply[0:2] != b"\xD0\x00":
                raise MCProtocolError(f"Not an MC protocol 3E reply: {reply[:12].hex()}")
            data_len = int.from_bytes(reply[7:9], "little")
            return reply[9:9 + data_len]
        raise asyncio.TimeoutError()

    async def _read_bit(self, code: str, number: int) -> int:
        """One point in bit units: the answer is one byte, the point in its high half (0x10 = on)."""
        if code not in BIT_DEVICES:
            raise ValueError(f"{code} is a number, not an on/off device: choose int16 or another number type")
        payload = await self._read(self._build_read_frame(code, number, 1, bits=True))
        if not payload:
            raise MCProtocolError("the reply holds no value")
        return payload[0] >> 4 & 1

    async def _read_words(self, device_code: str, device_number: int, count: int):
        payload = await self._read(self._build_read_frame(device_code, device_number, count))
        return [int.from_bytes(payload[i:i + 2], "little") for i in range(0, len(payload), 2)]

    async def _read(self, frame: bytes) -> bytes:
        if self._transport_kind() == "udp":
            body = await self._exchange_udp(frame)
        else:
            body = await self._exchange_tcp(frame)

        end_code = int.from_bytes(body[0:2], "little")
        if end_code != 0:
            raise MCProtocolError(f"MC protocol end code error: 0x{end_code:04X}")
        return body[2:]

    @staticmethod
    def _build_read_frame(device_code: str, device_number: int, count: int, bits: bool = False) -> bytes:
        if device_code not in DEVICE_CODES:
            raise ValueError(f"Unsupported MC device code: {device_code}")

        subheader = b"\x50\x00"          # 3E frame subheader
        network = b"\x00"
        pc = b"\xFF"
        module_io = b"\xFF\x03"
        module_station = b"\x00"

        command = b"\x01\x04"            # batch read
        subcommand = b"\x01\x00" if bits else b"\x00\x00"         # bit units / word units, binary

        device_addr = device_number.to_bytes(3, "little")
        device_code_byte = bytes([DEVICE_CODES[device_code]])
        num_points = count.to_bytes(2, "little")

        request_data = (
            command + subcommand + device_addr + device_code_byte + num_points
        )
        request_len = (len(request_data) + 2).to_bytes(2, "little")  # +2 for timer
        timer = b"\x10\x00"  # 4s CPU monitoring timer

        return (
            subheader
            + network
            + pc
            + module_io
            + module_station
            + request_len
            + timer
            + request_data
        )
