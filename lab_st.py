"""lab_st.py -- a small Structured Text runtime for the Test lab's simulated PLC. Pure Python (no screens). SIMULATION only: nothing here talks to a machine; the only
way out is lab.SimPLC on 127.0.0.1, which answers reads and refuses writes.

It is a practice subset of IEC 61131-3, not a PLC and not a compliant compiler:
  VAR ... END_VAR     name [AT %MWn | %IWn] : BOOL | INT | REAL [:= value];      name, name : TON | CTU;
  statements          x := expression;   IF ... THEN ... ELSIF ... THEN ... ELSE ... END_IF;   timer(IN := cond, PT := T#5s);   counter(CU := cond, R := cond, PV := 10);
  expressions         + - * / MOD    = <> < > <= >=    AND & OR XOR NOT    TRUE FALSE    T#1m30s    timer.Q timer.ET counter.Q counter.CV
  not there           loops, CASE, arrays, strings, functions, user function blocks

Registers: %MWn is HOLDING register n (read with function 3). %IWn is INPUT register n (function 4): here it is simply a second table the program writes, not a physical
input. BOOL = 0/1, INT = one register (16-bit signed), REAL = two registers, low word first. A variable with no AT is internal.

INT results are cut to 16 bits when stored (they wrap, as most PLCs do); INT / INT drops the fraction; storing a REAL into an INT rounds it."""
import math
import re
import struct
import threading
import time

MAX_SOURCE = 20000
MAX_ADDRESS = 999
SCAN_MS = 100

SAMPLE = """(* SIMULATION. A line that runs 20 s, then stops 10 s. %MW = holding register, %IW = input register. *)
VAR
  Speed   AT %MW0 : INT;
  Temp    AT %MW1 : INT := 30;
  Count   AT %MW3 : INT;          (* low word of the 32-bit part count in registers 2 and 3 *)
  Flow    AT %MW4 : REAL;         (* registers 4 and 5 *)
  Running AT %IW0 : BOOL;
  RunTime, StopTime, Pulse : TON;
  Parts : CTU;
END_VAR

RunTime(IN := NOT StopTime.Q, PT := T#20s);
StopTime(IN := RunTime.Q, PT := T#10s);
Running := NOT RunTime.Q;

IF Running THEN
  IF Speed < 600 THEN Speed := Speed + 10; END_IF;
ELSE
  Speed := 0;
END_IF;
Flow := Speed / 60.0;

Pulse(IN := NOT Pulse.Q, PT := T#1s);      (* true for one scan about once a second *)
Parts(CU := Pulse.Q AND Running, R := Parts.CV >= 9999, PV := 100);
Count := Parts.CV;

IF Pulse.Q THEN
  IF Running AND Temp < 70 THEN
    Temp := Temp + 1;
  ELSIF NOT Running AND Temp > 30 THEN
    Temp := Temp - 1;
  END_IF;
END_IF;
"""


class STError(ValueError):
    """A problem in the program, in words, with the line number."""


FB_PINS = {"TON": ({"IN": "BOOL", "PT": "TIME"}, {"Q": "BOOL", "ET": "TIME"}),
           "CTU": ({"CU": "BOOL", "R": "BOOL", "PV": "INT"}, {"Q": "BOOL", "CV": "INT"})}
TYPES = ("BOOL", "INT", "REAL")
RESERVED = {"VAR", "END_VAR", "IF", "THEN", "ELSIF", "ELSE", "END_IF", "AND", "OR", "XOR", "NOT", "MOD", "TRUE", "FALSE", "AT", "PROGRAM", "END_PROGRAM", "TON", "CTU", *TYPES}

TOKEN = re.compile(r"""
    (?P<space>\s+|//[^\n]*|\(\*.*?\*\))
  | (?P<open>\(\*)
  | (?P<time>(?:T|TIME)\#[0-9A-Za-z_.]+)
  | (?P<addr>%[A-Za-z]+[0-9.]*)
  | (?P<real>\d+\.\d+(?:[eE][+-]?\d+)?)
  | (?P<int>\d+)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>:=|<>|<=|>=|[-+*/=<>&();:,.])
""", re.VERBOSE | re.DOTALL | re.IGNORECASE)


def tokenize(source):
    """-> [(kind, text, line)], ending with an 'end' token."""
    out, pos, line = [], 0, 1
    while pos < len(source):
        m = TOKEN.match(source, pos)
        if not m:
            raise STError(f"line {line}: unexpected character {source[pos]!r}")
        kind, text = m.lastgroup, m.group()
        if kind == "open":
            raise STError(f"line {line}: a comment that starts with (* is never closed")
        if kind != "space":
            out.append((kind, text, line))
        line += text.count("\n")
        pos = m.end()
    out.append(("end", "", line))
    return out


def time_ms(text, line=0):
    body = text.split("#", 1)[1].replace("_", "").lower()
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|d|h|m|s)", body)
    if not parts or "".join(n + u for n, u in parts) != body:
        raise STError(f"line {line}: {text!r} is not a time (write it like T#500ms, T#5s or T#1m30s)")
    scale = {"d": 86400000, "h": 3600000, "m": 60000, "s": 1000, "ms": 1}
    return int(round(sum(float(n) * scale[u] for n, u in parts)))


class Var:
    def __init__(self, name, vtype, table, address, init, line):
        self.name, self.type, self.table, self.address, self.init, self.line = name, vtype, table, address, init, line

    @property
    def size(self):
        return 2 if self.type == "REAL" else 1

    @property
    def where(self):
        if self.table is None:
            return "(internal)"
        span = f"{self.address}-{self.address + 1}" if self.size == 2 else str(self.address)
        return f"%{self.table}{self.address} = {'holding' if self.table == 'MW' else 'input'} register {span}"


class Program:
    def __init__(self):
        self.vars = {}          # upper-case name -> Var, in declaration order
        self.blocks = {}        # upper-case name -> (name as written, "TON" | "CTU")
        self.body = []


class Parser:
    """Recursive descent. Names and types are checked here, so mistakes show before the program runs. An expression is (type, function(machine) -> value)."""
    def __init__(self, source):
        self.tokens, self.i, self.p = tokenize(source), 0, Program()

    # ---- token helpers
    @property
    def line(self):
        return self.tokens[self.i][2]

    def peek(self):
        kind, text, _ = self.tokens[self.i]
        return text.upper() if kind in ("name", "op") else kind

    def take(self):
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def accept(self, *words):
        if self.peek() in words:
            return self.take()[1].upper()
        return None

    def expect(self, word):
        if not self.accept(word):
            found = self.tokens[self.i][1] or "the end of the program"
            raise STError(f"line {self.line}: expected '{word}' but found '{found}'")

    def fail(self, text, line=None):
        raise STError(f"line {line or self.line}: {text}")

    # ---- declarations
    def program(self):
        if self.accept("PROGRAM"):
            self.new_name()
            wrapped = True
        else:
            wrapped = False
        while self.accept("VAR"):
            while not self.accept("END_VAR"):
                self.declaration()
        self.p.body = self.statements(("END_PROGRAM", "end"))
        if wrapped:
            self.expect("END_PROGRAM")
        if self.peek() != "end":
            self.fail(f"nothing may follow here, found '{self.tokens[self.i][1]}'")
        return self.p

    def new_name(self):
        kind, text, line = self.take()
        if kind != "name" or text.upper() in RESERVED:
            self.fail(f"'{text}' cannot be used as a name", line)
        return text

    def declaration(self):
        line = self.line
        names = [self.new_name()]
        while self.accept(","):
            names.append(self.new_name())
        table = address = None
        if self.accept("AT"):
            kind, text, _ = self.take()
            m = re.fullmatch(r"%(MW|IW)(\d+)", text, re.IGNORECASE) if kind == "addr" else None
            if not m:
                self.fail(f"'{text}' is not an address: use %MW<n> (holding register) or %IW<n> (input register)", line)
            if len(names) > 1:
                self.fail("an address can be given to one name only", line)
            table, address = m.group(1).upper(), int(m.group(2))
            if address > MAX_ADDRESS:
                self.fail(f"register numbers go up to {MAX_ADDRESS}", line)
        self.expect(":")
        vtype = self.take()[1].upper()
        if vtype not in TYPES and vtype not in FB_PINS:
            self.fail(f"unknown type '{vtype}' (BOOL, INT, REAL, TON or CTU)", line)
        init = False if vtype == "BOOL" else 0.0 if vtype == "REAL" else 0
        if self.accept(":="):
            if vtype in FB_PINS:
                self.fail("a timer or counter has no start value", line)
            sign = -1 if self.accept("-") else 1
            etype, fn = self.primary(constant=True)
            if (vtype == "BOOL") != (etype == "BOOL") or (etype == "BOOL" and sign < 0):
                self.fail(f"the start value does not fit a {vtype}", line)
            init = fn(None) if vtype == "BOOL" else store(vtype, sign * fn(None))
        self.expect(";")
        for name in names:
            key = name.upper()
            if key in self.p.vars or key in self.p.blocks:
                self.fail(f"'{name}' is declared twice", line)
            if vtype in FB_PINS:
                if table:
                    self.fail("a timer or counter cannot have an address: copy its value into a variable that has one", line)
                self.p.blocks[key] = (name, vtype)
                continue
            var = Var(name, vtype, table, address, init, line)
            if table:
                if address + var.size - 1 > MAX_ADDRESS:
                    self.fail(f"register numbers go up to {MAX_ADDRESS}", line)
                for other in self.p.vars.values():
                    if other.table == table and address < other.address + other.size and other.address < address + var.size:
                        self.fail(f"'{name}' uses the same register as '{other.name}'", line)
            self.p.vars[key] = var

    # ---- statements
    def statements(self, stop):
        out = []
        while self.peek() not in stop:
            if self.peek() == "end":
                self.fail("the program ends too early (is an END_IF missing?)")
            if self.accept(";"):
                continue
            out.append(self.statement())
        return out

    def statement(self):
        line = self.line
        if self.accept("IF"):
            branches, other = [], []
            while True:
                cond = self.condition()
                self.expect("THEN")
                branches.append((cond, self.statements(("ELSIF", "ELSE", "END_IF"))))
                if not self.accept("ELSIF"):
                    break
            if self.accept("ELSE"):
                other = self.statements(("END_IF",))
            self.expect("END_IF")
            return ("if", branches, other, line)
        kind, text, _ = self.take()
        if kind != "name" or text.upper() in RESERVED:
            self.fail(f"a statement cannot start with '{text}'", line)
        key = text.upper()
        if key in self.p.blocks:
            return self.call(key, line)
        var = self.p.vars.get(key)
        if var is None:
            self.fail(f"'{text}' is not declared in VAR", line)
        self.expect(":=")
        etype, fn = self.expression()
        if (var.type == "BOOL") != (etype == "BOOL"):
            self.fail(f"cannot store a {etype} in {var.name}, which is {var.type}", line)
        self.expect(";")
        return ("set", key, fn, line)

    def call(self, key, line):
        name, kind = self.p.blocks[key]
        pins = FB_PINS[kind][0]
        self.expect("(")
        args = {}
        while not self.accept(")"):
            pin = self.take()[1].upper()
            if kind == "CTU" and pin == "RESET":
                pin = "R"
            if pin not in pins or pin in args:
                self.fail(f"{kind} {name} takes {', '.join(pins)} (each once), not '{pin}'", line)
            self.expect(":=")
            etype, fn = self.expression()
            if (pins[pin] == "BOOL") != (etype == "BOOL"):
                self.fail(f"{name}.{pin} needs a {pins[pin]}, not a {etype}", line)
            args[pin] = fn
            if not self.accept(","):
                self.expect(")")
                break
        self.expect(";")
        return ("call", key, args, line)

    def condition(self):
        line = self.line
        etype, fn = self.expression()
        if etype != "BOOL":
            self.fail(f"IF needs a BOOL condition, not a {etype}", line)
        return fn

    # ---- expressions, loosest binding first
    def expression(self):
        return self.chain(self.xor_, {"OR": lambda a, b: a or b})

    def xor_(self):
        return self.chain(self.and_, {"XOR": lambda a, b: a != b})

    def and_(self):
        return self.chain(self.equality, {"AND": lambda a, b: a and b, "&": lambda a, b: a and b})

    def chain(self, lower, ops):
        left = lower()
        while self.peek() in ops:
            line, op = self.line, self.take()[1].upper()
            right = lower()
            if left[0] != "BOOL" or right[0] != "BOOL":
                self.fail(f"{op} needs BOOL on both sides", line)
            left = ("BOOL", lambda m, f=ops[op], a=left[1], b=right[1]: f(a(m), b(m)))
        return left

    def equality(self):
        left = self.relation()
        while self.peek() in ("=", "<>"):
            line, op = self.line, self.take()[1]
            right = self.relation()
            if (left[0] == "BOOL") != (right[0] == "BOOL"):
                self.fail(f"cannot compare a {left[0]} with a {right[0]}", line)
            same = op == "="
            left = ("BOOL", lambda m, a=left[1], b=right[1], s=same: (a(m) == b(m)) == s)
        return left

    def relation(self):
        ops = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}
        left = self.sum_()
        while self.peek() in ops:
            line, op = self.line, self.take()[1]
            right = self.sum_()
            if "BOOL" in (left[0], right[0]):
                self.fail(f"'{op}' compares numbers, not BOOL", line)
            left = ("BOOL", lambda m, f=ops[op], a=left[1], b=right[1]: f(a(m), b(m)))
        return left

    def sum_(self):
        return self.arithmetic(self.product, ("+", "-"))

    def product(self):
        return self.arithmetic(self.unary, ("*", "/", "MOD"))

    def arithmetic(self, lower, ops):
        left = lower()
        while self.peek() in ops:
            line, op = self.line, self.take()[1].upper()
            right = lower()
            if "BOOL" in (left[0], right[0]):
                self.fail(f"'{op}' needs numbers, not BOOL", line)
            etype = "REAL" if "REAL" in (left[0], right[0]) else "TIME" if "TIME" in (left[0], right[0]) else "INT"
            if op == "MOD" and etype == "REAL":
                self.fail("MOD needs whole numbers", line)
            left = (etype, lambda m, a=left[1], b=right[1], o=op, t=etype, n=line: apply(o, t, a(m), b(m), n))
        return left

    def unary(self):
        line = self.line
        if self.accept("NOT"):
            etype, fn = self.unary()
            if etype != "BOOL":
                self.fail("NOT needs a BOOL", line)
            return "BOOL", lambda m, a=fn: not a(m)
        if self.accept("-"):
            etype, fn = self.unary()
            if etype == "BOOL":
                self.fail("a BOOL cannot be negative", line)
            return etype, lambda m, a=fn: -a(m)
        return self.primary()

    def primary(self, constant=False):
        kind, text, line = self.take()
        up = text.upper()
        if kind == "int":
            value = int(text)
            if value > 32767:
                self.fail(f"{text} does not fit an INT (-32768..32767); write {text}.0 for a REAL", line)
            return "INT", lambda m, v=value: v
        if kind == "real":
            return "REAL", lambda m, v=float(text): v
        if kind == "time":
            return "TIME", lambda m, v=time_ms(text, line): v
        if up in ("TRUE", "FALSE"):
            return "BOOL", lambda m, v=up == "TRUE": v
        if constant:
            self.fail(f"a start value must be a number or TRUE / FALSE, not '{text}'", line)
        if up == "(":
            inner = self.expression()
            self.expect(")")
            return inner
        if kind == "name" and up in self.p.blocks:
            name, block = self.p.blocks[up]
            self.expect(".")
            pin = self.take()[1].upper()
            outputs = FB_PINS[block][1]
            if pin not in outputs:
                self.fail(f"{name} is a {block}: it has {', '.join(name + '.' + o for o in outputs)}", line)
            return outputs[pin], lambda m, k=up, p=pin: m.blocks[k][p]
        if kind == "name" and up in self.p.vars:
            return self.p.vars[up].type, lambda m, k=up: m.values[k]
        self.fail(f"'{text}' is not declared in VAR" if kind == "name" and up not in RESERVED else f"a value is expected, found '{text or 'the end'}'", line)


def apply(op, etype, a, b, line):
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        raise STError(f"line {line}: division by zero")
    if etype == "REAL":
        return a / b
    q = abs(a) // abs(b) * (1 if (a >= 0) == (b >= 0) else -1)          # towards zero, as a PLC does
    return q if op == "/" else a - b * q


def store(vtype, value):
    """A computed value cut to what a variable of this type holds."""
    if vtype == "BOOL":
        return bool(value)
    if vtype == "REAL":
        if not math.isfinite(value):
            raise OverflowError("not a finite number")
        return struct.unpack(">f", struct.pack(">f", value))[0]
    return ((int(round(value)) + 0x8000) & 0xFFFF) - 0x8000


def compile_program(source):
    """-> Program. Raises STError in words."""
    if len(source) > MAX_SOURCE:
        raise STError(f"the program is longer than {MAX_SOURCE} characters")
    try:
        return Parser(source).program()
    except RecursionError:
        raise STError("the program is nested too deeply") from None


class Machine:
    """A program and its memory. scan(dt_ms) runs it once; nothing here uses the clock, so tests are exact."""
    def __init__(self, program):
        self.program = program
        self.values = {k: v.init for k, v in program.vars.items()}
        self.blocks = {k: ({"IN": False, "PT": 0, "Q": False, "ET": 0} if t == "TON" else {"CU": False, "R": False, "PV": 0, "Q": False, "CV": 0, "prev": False})
                       for k, (_, t) in program.blocks.items()}

    def scan(self, dt_ms=SCAN_MS):
        self._run(self.program.body, dt_ms, set())

    def _run(self, statements, dt, timed):
        for st in statements:
            line = st[-1]
            try:
                if st[0] == "set":
                    var = self.program.vars[st[1]]
                    self.values[st[1]] = store(var.type, st[2](self))
                elif st[0] == "if":
                    for cond, body in st[1]:
                        if cond(self):
                            self._run(body, dt, timed)
                            break
                    else:
                        self._run(st[2], dt, timed)
                else:
                    self._call(st[1], st[2], dt, timed)
            except STError:
                raise
            except (ArithmeticError, ValueError) as exc:
                raise STError(f"line {line}: the result is too large ({exc})") from None

    def _call(self, key, args, dt, timed):
        fb, kind = self.blocks[key], self.program.blocks[key][1]
        was_in = fb.get("IN")
        for pin, fn in args.items():                # a pin that is not given keeps its last value
            value = fn(self)
            fb[pin] = bool(value) if pin in ("IN", "CU", "R") else int(round(value))
        if kind == "TON":
            if not fb["IN"]:
                fb["ET"], fb["Q"] = 0, False
                return
            if was_in and key not in timed:          # time passes once per scan, however often the timer is called
                fb["ET"] += dt
            timed.add(key)
            fb["ET"] = max(0, min(fb["ET"], fb["PT"]))
            fb["Q"] = fb["ET"] >= fb["PT"]
        else:
            if fb["R"]:
                fb["CV"] = 0
            elif fb["CU"] and not fb["prev"]:
                fb["CV"] = min(fb["CV"] + 1, 32767)
            fb["prev"] = fb["CU"]
            fb["Q"] = fb["CV"] >= fb["PV"]

    def registers(self):
        """-> ({holding address: word}, {input address: word}), the same shape lab.SimPLC serves."""
        holding, inp = {}, {}
        for key, var in self.program.vars.items():
            if var.table is None:
                continue
            table, value = holding if var.table == "MW" else inp, self.values[key]
            if var.type == "REAL":
                hi, lo = struct.unpack(">HH", struct.pack(">f", value))
                table[var.address], table[var.address + 1] = lo, hi
            else:
                table[var.address] = int(value) & 0xFFFF
        return holding, inp

    def table(self):
        """[(name, type, where, value as text)] for the screen: variables, then timers and counters."""
        rows = []
        for key, var in self.program.vars.items():
            v = self.values[key]
            rows.append((var.name, var.type, var.where, ("TRUE" if v else "FALSE") if var.type == "BOOL" else f"{v:.3f}" if var.type == "REAL" else str(v)))
        for key, (name, kind) in self.program.blocks.items():
            fb = self.blocks[key]
            detail = f"ET={fb['ET'] / 1000:.1f}s PT={fb['PT'] / 1000:g}s" if kind == "TON" else f"CV={fb['CV']} PV={fb['PV']}"
            rows.append((name, kind, "(internal)", f"Q={'TRUE' if fb['Q'] else 'FALSE'} {detail}"))
        return rows


def tag_list(program):
    """The mapped variables in the shape of lab.SIM_TAGS, so a ProtoProbe connection can read them. Names start with Sim_: never mistaken for a real tag."""
    types = {"BOOL": "uint16", "INT": "int16", "REAL": "float32_le"}
    return [("Sim_" + v.name, "holding" if v.table == "MW" else "input", v.address, types[v.type], "program variable") for v in program.vars.values() if v.table]


class Runner:
    """Runs a program every SCAN_MS in a background thread. registers() and table() return the last finished scan, never a half-done one. Each Runner is a cold start."""
    def __init__(self, program, clock=time.monotonic, period_ms=SCAN_MS):
        self.machine, self.clock, self.period = Machine(program), clock, period_ms
        self.program = program
        self.error = ""
        self.scans = 0
        self._stop = threading.Event()
        self._thread = None
        self._publish()

    def _publish(self):
        self._registers, self._table = self.machine.registers(), self.machine.table()

    def registers(self):
        return self._registers

    def table(self):
        return self._table

    def step(self, dt_ms):
        """One scan. False (and .error set) when the program failed; the registers then keep the last good scan."""
        try:
            self.machine.scan(dt_ms)
        except STError as exc:
            self.error = str(exc)
            return False
        self.scans += 1
        self._publish()
        return True

    def start(self):
        if self.running() or self._stop.is_set():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        last = self.clock()
        while not self._stop.is_set():
            now = self.clock()
            if not self.step(int(round((now - last) * 1000))):
                return
            last = now
            self._stop.wait(self.period / 1000)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(2)

    def running(self):
        return self._thread is not None and self._thread.is_alive()
