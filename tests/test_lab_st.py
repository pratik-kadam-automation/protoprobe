"""The Test lab's Structured Text runtime: exact scan-by-scan behaviour, errors in words, and the registers read back over real Modbus on loopback. Headless."""
import os
import socket
import struct
import sys
import time
import unittest

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway")]
import lab  # noqa: E402
import lab_st  # noqa: E402
from drivers.base_driver import BaseDriver  # noqa: E402


def machine(decls, body=""):
    return lab_st.Machine(lab_st.compile_program(f"VAR {decls} END_VAR\n{body}"))


def val(m, name):
    return m.values[name.upper()]


class Language(unittest.TestCase):
    def test_if_elsif_else_and_comparisons(self):
        m = machine("x : INT; y : INT;", "IF x < 0 THEN y := 1; ELSIF x = 0 THEN y := 2; ELSIF x >= 10 THEN y := 3; ELSE y := 4; END_IF;")
        for x, want in ((-1, 1), (0, 2), (10, 3), (5, 4)):
            m.values["X"] = x
            m.scan()
            self.assertEqual(val(m, "y"), want, x)

    def test_arithmetic_types(self):
        m = machine("a, b, c, d : INT; r, s : REAL; f : BOOL;",
                    "a := 7 / 2; b := -7 / 2; c := -7 MOD 2; d := 32767; d := d + 1; r := 7 / 2.0; s := 2 + 3 * 4; f := (1 < 2) AND NOT (3 <> 3) OR FALSE XOR FALSE;")
        m.scan()
        self.assertEqual([val(m, n) for n in "abcdrsf"], [3, -3, -1, -32768, 3.5, 14.0, True])

    def test_real_stored_in_int_rounds_and_time_literals(self):
        m = machine("a : INT;", "a := 2.6;")
        m.scan()
        self.assertEqual(val(m, "a"), 3)
        self.assertEqual([lab_st.time_ms(t) for t in ("T#500ms", "T#5s", "T#1m30s", "TIME#1h", "T#1.5s")], [500, 5000, 90000, 3600000, 1500])

    def test_ton_delays_and_resets(self):
        m = machine("go : BOOL; t : TON; q : BOOL; et : INT;", "t(IN := go, PT := T#1s); q := t.Q; et := t.ET;")
        m.values["GO"] = True
        seen = []
        for _ in range(6):
            m.scan(250)
            seen.append((val(m, "et"), val(m, "q")))
        self.assertEqual(seen, [(0, False), (250, False), (500, False), (750, False), (1000, True), (1000, True)])
        m.values["GO"] = False
        m.scan(250)
        self.assertEqual((val(m, "et"), val(m, "q")), (0, False))

    def test_timer_called_twice_in_a_scan_counts_time_once(self):
        m = machine("t : TON;", "t(IN := TRUE, PT := T#10s); t(IN := TRUE);")
        m.scan(100)
        m.scan(100)
        self.assertEqual(m.blocks["T"]["ET"], 100)

    def test_ctu_counts_rising_edges_and_resets(self):
        m = machine("p, clr, q : BOOL; c : CTU; n : INT;", "c(CU := p, RESET := clr, PV := 3); q := c.Q; n := c.CV;")
        for p in (True, True, False, True, False, True):
            m.values["P"] = p
            m.scan()
        self.assertEqual((val(m, "n"), val(m, "q")), (3, True))
        m.values["CLR"] = True
        m.scan()
        self.assertEqual((val(m, "n"), val(m, "q")), (0, False))

    def test_names_are_not_case_sensitive_and_program_wrapper(self):
        p = lab_st.compile_program("PROGRAM demo VAR Speed : INT := -5; END_VAR speed := SPEED + 1; // note\nEND_PROGRAM")
        m = lab_st.Machine(p)
        m.scan()
        self.assertEqual(val(m, "Speed"), -4)

    def test_mistakes_are_said_in_words_with_the_line(self):
        bad = {"x := 1;": "not declared", "VAR x : INT; END_VAR\n\nx := TRUE;": "line 3: cannot store a BOOL",
               "VAR x : INT; END_VAR IF x THEN END_IF;": "BOOL condition", "VAR x : INT; END_VAR IF x > 0 THEN x := 1;": "END_IF",
               "VAR x : FOO; END_VAR": "unknown type", "VAR x, X : INT; END_VAR": "declared twice", "VAR x : INT; END_VAR x := 40000;": "does not fit",
               "VAR a AT %MW4 : REAL; b AT %MW5 : INT; END_VAR": "same register", "VAR a AT %QX0 : BOOL; END_VAR": "not an address",
               "VAR t : TON; END_VAR t(CU := TRUE);": "takes IN, PT", "VAR t : TON; x : INT; END_VAR x := t;": "expected '.'",
               "(* open": "never closed", "VAR x : INT; END_VAR x := 1 ? 2;": "unexpected character", "VAR x : BOOL; END_VAR x := x + 1;": "needs numbers",
               "VAR IF : INT; END_VAR": "cannot be used as a name", "VAR x : INT; END_VAR x := " + "(" * 5000 + "1;": "nested too deeply"}
        for source, words in bad.items():
            with self.assertRaises(lab_st.STError, msg=source[:60]) as ctx:
                lab_st.compile_program(source)
            self.assertIn(words, str(ctx.exception), source[:60])

    def test_runtime_errors_stop_the_program_and_keep_the_last_registers(self):
        r = lab_st.Runner(lab_st.compile_program("VAR a AT %MW0 : INT := 9; d : INT := 1; END_VAR a := 10 / d; d := d - 1;"))
        self.assertTrue(r.step(100))
        self.assertFalse(r.step(100))
        self.assertIn("division by zero", r.error)
        self.assertEqual(r.registers()[0][0], 10)

    def test_real_overflow_is_an_error_not_a_crash(self):
        r = lab_st.Runner(lab_st.compile_program("VAR a : REAL := 30000.0; END_VAR a := a * a; a := a * a; a := a * a; a := a * a;"))
        self.assertFalse(r.step(100))
        self.assertIn("too large", r.error)


class Registers(unittest.TestCase):
    def test_types_map_to_registers(self):
        m = machine("i AT %MW1 : INT := -2; r AT %MW4 : REAL := 1.5; b AT %IW0 : BOOL := TRUE; hidden : INT := 7;")
        holding, inp = m.registers()
        self.assertEqual(holding[1], 0xFFFE)
        self.assertEqual(BaseDriver.decode_value([holding[4], holding[5]], "float32_le"), 1.5)
        self.assertEqual(inp, {0: 1})
        self.assertEqual(set(holding), {1, 4, 5})
        self.assertEqual(lab_st.tag_list(m.program)[0], ("Sim_i", "holding", 1, "int16", "program variable"))

    def test_sample_program_runs_stops_and_fits_the_default_layout(self):
        m = lab_st.Machine(lab_st.compile_program(lab_st.SAMPLE))
        states = []
        for _ in range(600):                        # 60 s of 100 ms scans
            m.scan(100)
            states.append(val(m, "Running"))
        self.assertTrue(states[0] and not states[250] and states[350])
        self.assertGreater(val(m, "Count"), 20)
        self.assertLess(val(m, "Count"), 45)
        holding, inp = m.registers()
        self.assertEqual(BaseDriver.decode_value([holding.get(2, 0), holding[3]], "uint32"), val(m, "Count"))
        self.assertEqual(set(inp), {0})


class Served(unittest.TestCase):
    def ask(self, port, fn, start, count):
        with socket.create_connection(("127.0.0.1", port), 2) as s:
            s.settimeout(1.0)
            s.sendall(struct.pack(">HHHBBHH", 7, 0, 6, 1, fn, start, count))
            return s.recv(300)

    def test_running_program_is_read_over_modbus_and_cannot_be_written(self):
        sim = lab.SimPLC(0)
        port = sim.start()
        self.addCleanup(sim.stop)
        runner = lab_st.Runner(lab_st.compile_program("VAR n AT %MW0 : INT := 100; END_VAR n := n + 1;"), period_ms=20)
        sim.use_program(runner)
        self.addCleanup(sim.use_program, None)
        read = lambda: struct.unpack(">H", self.ask(port, 3, 0, 1)[9:11])[0]
        self.assertEqual(read(), 100)               # before Run: the start values
        runner.start()
        deadline = time.time() + 5
        while read() < 103 and time.time() < deadline:
            time.sleep(0.02)
        self.assertGreaterEqual(read(), 103)
        self.assertEqual(self.ask(port, 6, 0, 0)[7], 0x86)          # write refused
        runner.stop()
        self.assertFalse(runner.running())
        held = read()
        time.sleep(0.1)
        self.assertEqual(read(), held)              # stopped: the values hold
        sim.set_scenario("basic")
        self.assertIsNone(sim.program)


if __name__ == "__main__":
    unittest.main()
