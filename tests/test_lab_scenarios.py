"""The simulated PLC's scenarios: exact values at exact times, one register layout, and a silent server while offline. Headless, loopback only."""
import os
import socket
import struct
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import lab  # noqa: E402
from drivers.base_driver import BaseDriver  # noqa: E402


def decode(name, t):
    h, i = lab.scenario_registers(name, t)
    return {"speed": BaseDriver.decode_value([h[0]], "uint16"), "temp": BaseDriver.decode_value([h[1]], "int16"),
            "count": BaseDriver.decode_value([h[2], h[3]], "uint32"), "flow": BaseDriver.decode_value([h[4], h[5]], "float32_le"), "running": i[0]}


class Scenarios(unittest.TestCase):
    def test_basic_is_what_it_was(self):
        for t in (0, 10, 45.5, 1000):
            self.assertEqual(lab.scenario_registers("basic", t), lab.sim_registers(t))

    def test_same_registers_in_every_scenario(self):
        want = (set(range(6)), {0})
        for name in lab.SCENARIOS:
            for t in range(0, 200, 7):
                h, i = lab.scenario_registers(name, t)
                self.assertEqual((set(h), set(i)), want, (name, t))
                self.assertTrue(all(0 <= w <= 0xFFFF for w in list(h.values()) + list(i.values())))

    def test_furnace_heats_holds_cools_and_counts_heats(self):
        self.assertEqual(decode("furnace", 5), {"speed": 20, "temp": 40, "count": 0, "flow": 2.0, "running": 0})
        self.assertEqual((decode("furnace", 30)["temp"], decode("furnace", 30)["running"]), (745, 1))
        self.assertEqual((decode("furnace", 60)["temp"], decode("furnace", 60)["speed"]), (1450, 400))
        self.assertEqual((decode("furnace", 69)["count"], decode("furnace", 70)["count"], decode("furnace", 160)["count"]), (0, 1, 2))
        self.assertEqual((decode("furnace", 80)["temp"], decode("furnace", 80)["running"]), (745, 0))

    def test_counter_resets_every_30_s(self):
        self.assertEqual([decode("counter_reset", t)["count"] for t in (0, 1, 29, 30, 31, 61)], [0, 1, 29, 0, 1, 1])

    def test_line_stops_and_counts_only_while_running(self):
        self.assertEqual((decode("line_stops", 2)["speed"], decode("line_stops", 20)["speed"]), (240, 600))
        stopped = decode("line_stops", 50)
        self.assertEqual((stopped["speed"], stopped["flow"], stopped["running"]), (0, 0.0, 0))
        self.assertEqual(decode("line_stops", 46)["count"], decode("line_stops", 59)["count"])
        self.assertGreater(decode("line_stops", 70)["count"], decode("line_stops", 59)["count"])

    def test_offline_window(self):
        self.assertEqual([lab.scenario_online("offline", t) for t in (0, 39, 40, 59, 60)], [True, True, False, False, True])
        self.assertTrue(all(lab.scenario_online("furnace", t) for t in range(100)))

    def test_unknown_scenario_is_refused(self):
        self.assertRaises(ValueError, lab.scenario_registers, "nope", 0)
        self.assertRaises(ValueError, lab.SimPLC(0).set_scenario, "nope")


class Server(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.sim = lab.SimPLC(0, clock=lambda: self.now)
        self.port = self.sim.start()
        self.addCleanup(self.sim.stop)

    def ask(self, fn=3, start=0, count=6):
        with socket.create_connection(("127.0.0.1", self.port), 2) as s:
            s.settimeout(0.5)
            s.sendall(struct.pack(">HHHBBHH", 7, 0, 6, 1, fn, start, count))
            try:
                return s.recv(300)
            except socket.timeout:
                return b""

    def test_scenario_time_starts_when_chosen(self):
        self.now += 500
        self.sim.set_scenario("counter_reset")
        self.now += 7
        self.assertEqual(struct.unpack(">H", self.ask()[15:17])[0], 7)

    def test_offline_means_no_answer_then_it_comes_back(self):
        self.sim.set_scenario("offline")
        self.assertTrue(self.ask())
        self.now += 45
        self.assertEqual(self.ask(), b"")
        self.assertEqual(self.ask(fn=6, count=1), b"")          # silent for everything, as a dead PLC is
        self.now += 20
        self.assertTrue(self.ask())

    def test_writes_stay_refused_in_every_scenario(self):
        for name in lab.SCENARIOS:
            self.sim.set_scenario(name)
            for fn in (5, 6, 15, 16):
                self.assertEqual(self.ask(fn=fn, count=1)[7], fn | 0x80, (name, fn))


if __name__ == "__main__":
    unittest.main()
