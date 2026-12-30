"""The Test lab's Siemens and Mitsubishi stand-ins, read with the app's real drivers over real loopback sockets."""
import asyncio
import gc
import os
import socket
import struct
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "edge-gateway"))
import lab_sims
import protoprobe
from drivers.mc_driver import MCProtocolDriver

try:
    import snap7
except ImportError:
    snap7 = None


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def read(kind, port, **interface):
    protocol, plc_type, iface, tags = lab_sims.connection_spec(kind, port)
    iface.update(interface)
    return protoprobe.read_tags_once(protoprobe.Connection("t", protocol, iface, plc_type), tags)


def check_values(test, got):
    """t = 15 s of the basic scenario."""
    want = {"Sim_Speed": 500, "Sim_Temp": 67, "Sim_PartCount": 7, "Sim_Running": 1}
    for name, value in want.items():
        test.assertEqual(got[name], (value, None), name)
    test.assertAlmostEqual(got["Sim_Flow"][0], 5 + 5 * 0.7071068, places=3)


class Mitsubishi(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.stand = lab_sims.McStandIn(0, clock=self.clock)
        self.port = self.stand.start()
        self.addCleanup(self.stand.stop)
        self.clock.now += 15

    def test_the_real_driver_reads_it_over_tcp(self):
        check_values(self, read("mc", self.port))

    def test_the_real_driver_reads_it_over_udp(self):
        check_values(self, read("mc", self.port, transport="udp"))

    def test_writes_and_other_commands_are_refused_and_change_nothing(self):
        frame = bytearray(MCProtocolDriver._build_read_frame("D", 0, 1))
        for command in (b"\x01\x14", b"\x01\x10", b"\x02\x10"):              # batch write, remote run, remote stop
            frame[11:13] = command
            reply = self.stand.answer(bytes(frame))
            self.assertEqual(struct.unpack("<H", reply[9:11])[0], 0xC059)
            self.assertEqual(len(reply), 11)
        self.assertEqual(self.stand.words("D", 0, 1), [500])

    def test_offline_part_of_the_scenario_gives_no_answer(self):
        self.stand.set_scenario("offline")
        self.clock.now += 45
        self.assertIsNone(self.stand.answer(MCProtocolDriver._build_read_frame("D", 0, 1)))

    def test_a_port_that_is_taken_is_reported(self):
        with self.assertRaises(OSError):
            lab_sims.McStandIn(self.port).start()


@unittest.skipIf(snap7 is None, "python-snap7 is not installed")
class Siemens(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.stand = lab_sims.S7StandIn(0, clock=self.clock)
        self.port = self.stand.start()
        self.addCleanup(self.stand.stop)
        self.clock.now += 15

    def client(self):
        client = snap7.client.Client()
        client.connect("127.0.0.1", 0, 1, self.port)
        self.addCleanup(client.disconnect)
        return client

    def test_the_real_driver_reads_it(self):
        check_values(self, read("s7", self.port))

    def test_a_write_is_refused_and_changes_nothing(self):
        client = self.client()
        before = bytes(client.db_read(1, 0, 2))
        with self.assertRaises(Exception):
            client.db_write(1, 0, bytearray(b"\x12\x34"))
        with self.assertRaises(Exception):
            client.write_area(snap7.type.Area.MK, 0, 0, bytearray(b"\x00"))
        self.assertEqual(bytes(self.client().db_read(1, 0, 2)), before)
        self.assertEqual(self.stand.m[0], 1)

    def test_stop_command_is_refused(self):
        with self.assertRaises(Exception):
            self.client().plc_stop()
        self.assertTrue(self.stand.running())

    def test_a_port_that_is_taken_is_reported(self):
        with self.assertRaises(OSError):
            lab_sims.S7StandIn(self.port).start()

    def test_the_default_port_adds_no_port_to_the_connection(self):
        self.assertNotIn("port", lab_sims.connection_spec("s7", 102)[2])


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.app = protoprobe.App()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.app.withdraw()
        self.screen = self.app.screens["lab"]

    def tearDown(self):
        self.screen.stop_all()
        self.app.destroy()
        gc.collect()

    def test_start_add_read_and_stop(self):
        kinds = ["mc"] + (["s7"] if snap7 else [])
        for kind in kinds:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                free = s.getsockname()[1]
            self.screen.standin_rows[kind]["port"].set(str(free))
            self.assertIsNone(self.screen.toggle_standin(kind))
            name = self.screen.add_standin_connection(kind)
            conn = self.app.connections[name]
            got = protoprobe.read_tags_once(conn, conn.tags)
            self.assertEqual([e for _, e in got.values() if e], [], got)
        self.screen.stop_all()
        self.assertEqual(self.screen.standins, {})


if __name__ == "__main__":
    unittest.main()
