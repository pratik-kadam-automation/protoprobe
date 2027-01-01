"""
lab_sims.py -- Ethernet stand-ins for a Siemens PLC (S7) and a Mitsubishi PLC (MC protocol / SLMP, 3E binary) for the Test lab.

SIMULATION on 127.0.0.1 only. Both follow the Test lab's scenarios (lab.SCENARIOS) and ONLY answer reads: every write, stop, download
or other command is refused. They let a ProtoProbe connection, its tags and the real drivers be practised without hardware. They are
NOT a PLC: PUT/GET permission, optimized DB access, rack/slot mistakes, ports opened in GX Works and real timing are not simulated.
Serial links (PPI, MC over RS-232/485, programming cables) are not covered.
"""
from __future__ import annotations

import os
import socket
import struct
import threading
import time

import lab

S7_PORT = 102
MC_PORT = 5007
S7_DB = 1
S7_SIZE = 16

# name, area, DB number, start byte, bit, data type. Siemens byte order (big-endian).
S7_TAGS = [
    ("Sim_Speed", "DB", S7_DB, 0, 0, "uint16"),
    ("Sim_Temp", "DB", S7_DB, 2, 0, "int16"),
    ("Sim_PartCount", "DB", S7_DB, 4, 0, "uint32"),
    ("Sim_Flow", "DB", S7_DB, 8, 0, "float32_be"),
    ("Sim_Running", "M", 0, 0, 0, "bit"),
]

# name, device, number, data type. 32-bit values are low word first, as a Mitsubishi PLC stores them. ProtoProbe has no 32-bit
# whole-number type with that order, so the part count is offered as its low 16 bits (D2).
MC_TAGS = [
    ("Sim_Speed", "D", 0, "uint16"),
    ("Sim_Temp", "D", 1, "int16"),
    ("Sim_PartCount", "D", 2, "uint16"),
    ("Sim_Flow", "D", 4, "float32_le"),
    ("Sim_Running", "M", 0, "uint16"),
    ("Sim_Sensor", "X", "20", "bit"),            # octal, as on an FX5U: input number 16
    ("Sim_Counter", "CN", 0, "uint16"),
]

_MC_DEVICES = {0xA8: "D", 0x90: "M", 0xAF: "R", 0xB4: "W", 0x9C: "X", 0x9D: "Y", 0xC2: "TN", 0xC1: "TS", 0xC0: "TC", 0xC5: "CN", 0xC4: "CS", 0xC3: "CC"}
_MC_BITS = ("M", "X", "Y", "TS", "TC", "CS", "CC")
_MC_BAD_COMMAND, _MC_BAD_POINTS, _MC_BAD_DEVICE = 0xC059, 0xC051, 0xC05B


def values(scenario, t):
    """(speed, temp, count, flow, running) of a scenario `t` seconds after it was chosen, from the Modbus stand-in's registers."""
    holding, inp = lab.scenario_registers(scenario, t)
    temp = holding[1] - 0x10000 if holding[1] >= 0x8000 else holding[1]
    flow = struct.unpack(">f", struct.pack(">HH", holding[5], holding[4]))[0]
    return holding[0], temp, (holding[2] << 16) | holding[3], flow, inp[0]


class _Stand:
    """What both stand-ins share: the scenario, its clock and whether the PLC is answering."""
    def __init__(self, port, clock=time.time):
        self.port, self.clock = port, clock
        self.scenario, self.t0 = "basic", clock()
        self.requests = 0

    def set_scenario(self, name):
        if name not in lab.SCENARIOS:
            raise ValueError(f"unknown scenario {name!r}")
        self.scenario, self.t0 = name, self.clock()

    def online(self):
        return lab.scenario_online(self.scenario, self.clock() - self.t0)

    def current(self):
        return values(self.scenario, self.clock() - self.t0)

    def _check_free(self):
        # Windows lets a second program take a port that is already listening, so ask first.
        if self.port and lab.port_open("127.0.0.1", self.port):
            raise OSError(f"port {self.port} is already in use on this laptop")


# ---- Mitsubishi ------------------------------------------------------------------------------------------------------------------

class McStandIn(_Stand):
    """SLMP 3E binary on one port number, TCP and UDP. Answers batch read (command 0401) in word units and, for on/off devices, in bit units."""
    def __init__(self, port=MC_PORT, clock=time.time):
        super().__init__(port, clock)
        self.tcp = self.udp = None
        self.stop_flag = False
        self.threads = []

    def running(self):
        return self.tcp is not None and not self.stop_flag

    def start(self):
        self._check_free()
        wanted = self.port
        for tries_left in range(19, -1, -1):
            try:
                return self._start()
            except OSError:
                self.port = wanted
                if wanted or not tries_left:                        # any port was asked for (0): the free TCP number can be taken or reserved for UDP on Windows, so take another
                    raise

    def _start(self):
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if os.name != "nt":
                tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.bind(("127.0.0.1", self.port))                      # this laptop only
            tcp.listen(5)
            self.port = tcp.getsockname()[1]
            udp.bind(("127.0.0.1", self.port))
            udp.settimeout(0.2)
            tcp.settimeout(0.2)
        except OSError:
            tcp.close()
            udp.close()
            raise
        self.tcp, self.udp, self.stop_flag = tcp, udp, False
        self.threads = [threading.Thread(target=f, daemon=True) for f in (self._accept, self._datagrams)]
        for th in self.threads:
            th.start()
        return self.port

    def stop(self):
        self.stop_flag = True
        for th in self.threads:
            th.join(2)
        for s in (self.tcp, self.udp):
            if s is not None:
                s.close()
        self.tcp = self.udp = None
        self.threads = []

    def words(self, device, start, count):
        speed, temp, count_value, flow, running = self.current()
        if device == "D":
            fhi, flo = struct.unpack(">HH", struct.pack(">f", flow))
            table = {0: speed, 1: temp & 0xFFFF, 2: count_value & 0xFFFF, 3: (count_value >> 16) & 0xFFFF, 4: flo, 5: fhi}
        elif device == "M":
            table = {0: 1 if running else 0}                         # word read of M0: bit 0 is M0
        elif device in ("TN", "CN"):
            table = {0: count_value & 0xFFFF}
        else:
            table = {}
        return [table.get(start + i, 0) for i in range(count)]

    def bits(self, device, start, count):
        """X16 (written X20 on an FX5U), and number 0 of the others, follow the machine running."""
        on = 1 if self.current()[4] else 0
        return [on if start + i == (16 if device == "X" else 0) else 0 for i in range(count)]

    def answer(self, frame):
        """One 3E request -> the reply bytes, or None to stay silent (not a 3E request, or the scenario is offline)."""
        if len(frame) < 15 or frame[0:2] != b"\x50\x00" or not self.online():
            return None
        self.requests += 1
        command, sub = struct.unpack("<HH", frame[11:15])
        data = b""
        if command != 0x0401 or sub not in (0, 1) or len(frame) < 21:
            end = _MC_BAD_COMMAND                                    # writes (1401), bit reads, remote run/stop ...
        else:
            start = int.from_bytes(frame[15:18], "little")
            device = _MC_DEVICES.get(frame[18])
            count = int.from_bytes(frame[19:21], "little")
            if device is None or (sub == 1 and device not in _MC_BITS):
                end = _MC_BAD_DEVICE
            elif not 1 <= count <= 960:
                end = _MC_BAD_POINTS
            elif sub == 1:                                               # two points in a byte, the first in the high half
                end = 0
                points = self.bits(device, start, count) + [0]
                data = bytes(points[i] << 4 | points[i + 1] for i in range(0, count, 2))
            else:
                end = 0
                data = b"".join(struct.pack("<H", w) for w in self.words(device, start, count))
        body = struct.pack("<H", end) + data
        return b"\xD0\x00" + frame[2:7] + struct.pack("<H", len(body)) + body

    def _datagrams(self):
        while not self.stop_flag:
            try:
                frame, addr = self.udp.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:                                          # Windows reports a vanished client here
                continue
            reply = self.answer(frame)
            if reply:
                try:
                    self.udp.sendto(reply, addr)
                except OSError:
                    pass

    def _accept(self):
        while not self.stop_flag:
            try:
                c, _ = self.tcp.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        c.settimeout(0.2)
        buf = b""
        try:
            while not self.stop_flag:
                try:
                    chunk = c.recv(512)
                except socket.timeout:
                    continue
                if not chunk:
                    return
                buf += chunk
                while len(buf) >= 9:
                    total = 9 + int.from_bytes(buf[7:9], "little")
                    if len(buf) < total:
                        break
                    frame, buf = buf[:total], buf[total:]
                    reply = self.answer(frame)
                    if reply:
                        c.sendall(reply)
        except OSError:
            pass
        finally:
            c.close()


# ---- Siemens ---------------------------------------------------------------------------------------------------------------------

def _read_only_server(stand):
    """python-snap7's server, narrowed to 'set up communication' and 'read'. It accepts writes and stop commands on its own, so
    every other request is refused here. Relies on internals of the pinned python-snap7 3.3.1; the tests prove the refusals."""
    from snap7.server import Server
    from snap7.s7protocol import S7Function, S7PDUType
    from snap7.type import SrvArea

    class ReadOnlyServer(Server):
        def _process_request(self, request_data, client_address):
            if len(request_data) >= 2 and request_data[1] == S7PDUType.ACK_DATA:
                return None
            try:
                request = self._parse_request(request_data)
            except Exception:
                return None
            if not stand.online():
                return None
            stand.requests += 1
            function = (request.get("parameters") or {}).get("function_code")
            if request.get("pdu_type", S7PDUType.REQUEST) != S7PDUType.USERDATA:
                if function == S7Function.SETUP_COMMUNICATION:
                    return self._handle_setup_communication(request)
                if function == S7Function.READ_AREA:
                    stand.refresh()
                    return self._handle_read_area(request, client_address)
            return self._build_error_response(request, 0x8104)      # function not available

    server = ReadOnlyServer(log=False)
    server.register_area(SrvArea.DB, S7_DB, stand.db)
    server.register_area(SrvArea.MK, 0, stand.m)
    server.register_area(SrvArea.PE, 0, bytearray(S7_SIZE))
    server.register_area(SrvArea.PA, 0, bytearray(S7_SIZE))
    return server


class S7StandIn(_Stand):
    """DB1, M, I and Q over S7 communication (ISO-on-TCP), reads only. I and Q are always 0."""
    def __init__(self, port=S7_PORT, clock=time.time):
        super().__init__(port, clock)
        self.db, self.m = bytearray(S7_SIZE), bytearray(S7_SIZE)
        self.server = None

    def running(self):
        return self.server is not None

    def refresh(self):
        speed, temp, count, flow, running = self.current()
        self.db[0:12] = struct.pack(">HhIf", speed, temp, count, flow)
        self.db[12] = self.m[0] = 1 if running else 0

    def start(self):
        self._check_free()
        try:
            server = _read_only_server(self)
        except ImportError as exc:
            raise OSError(f"python-snap7 is not installed ({exc})")
        server.host = "127.0.0.1"                                    # this laptop only
        try:
            server.start(self.port)
        except Exception as exc:
            raise OSError(str(exc))
        self.port = server.server_socket.getsockname()[1]
        self.server = server
        return self.port

    def stop(self):
        if self.server is not None:
            self.server.stop()
            self.server = None


KINDS = {
    "s7": ("Siemens S7", S7StandIn, S7_PORT),
    "mc": ("Mitsubishi MC (SLMP)", McStandIn, MC_PORT),
}


def connection_spec(kind, port):
    """(protocol, PLC type, interface, tags) of a ProtoProbe connection to the stand-in."""
    if kind == "s7":
        interface = {"ip": "127.0.0.1", "rack": 0, "slot": 1}
        if port != S7_PORT:
            interface["port"] = port
        tags = [{"name": n, "area": area, "db_number": db, "start_byte": byte, "bit_offset": bit, "data_type": dt,
                 "multiplier": 1.0, "offset": 0.0, "mqtt_key": n} for n, area, db, byte, bit, dt in S7_TAGS]
        return "s7comm", "S7_1200", interface, tags
    tags = [{"name": n, "device_code": dev, "device_number": num, "data_type": dt, "multiplier": 1.0, "offset": 0.0, "mqtt_key": n}
            for n, dev, num, dt in MC_TAGS]
    return "mc_protocol_3e", "FX5U_TCP", {"ip": "127.0.0.1", "port": port, "transport": "tcp", "xy_numbers": "octal"}, tags
