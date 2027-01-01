"""gx_logic.py -- what turns each device on, read from a GX Works3 program listing (the CSV export: Step No. / Line Statement / Instruction / I/O (Device)).

The instruction list is replayed on a small stack, the way the PLC evaluates it, but with words instead of values. Nothing here talks to a PLC. A device inside a
function block or a protected program is not in the listing and is not shown."""
import re

_CONTACT = re.compile(r"^(LD|AND|OR|AN|OR)(I|P|F)?$")
_COMPARE = re.compile(r"^(LD|AND|OR)([DE]{0,2}\$?)(=|<>|>=|<=|>|<)(_U)?$")
_FIRST = {"OUT", "OUTH", "SET", "RST", "PLS", "PLF", "INC", "INCP", "DINC", "DINCP", "DEC", "DECP", "DDEC", "DDECP", "FF", "ALT", "ALTP"}
_LAST = re.compile(r"^(D|E|B|F|W)?(MOV|ADD|SUB|MUL|DIV|SQRT|\+|-|\*|/)(P|_U|P_U)?$|^\w+2\w+$|^D?(BCD|BIN|CML|XCH|SWAP|FLT|INT)P?$|^FMOVP?$|^BMOVP?$")
_IGNORED = {"END", "FEND", "NOP", "NOPLF", "RET", "SRET", "IRET", "MEP", "MEF"}
_DEVICE = re.compile(r"^(SM|SD|ST|LC|LT|X|Y|M|D|C|T|S|B|W|R|F|V|L)\d{1,5}$")


def is_device(text):
    return bool(_DEVICE.match((text or "").upper()))


class Expr:
    """A condition in words. kind says whether it needs brackets when it is combined."""

    def __init__(self, text, kind="one", devices=()):
        self.text, self.kind, self.devices = text, kind, tuple(devices)

    def join(self, other, word):
        if not self.text:
            return other
        if not other.text:
            return self
        def part(e):
            return f"({e.text})" if e.kind not in ("one", word) else e.text
        return Expr(f"{part(self)} {word} {part(other)}", word, self.devices + other.devices)

    def inverted(self):
        return Expr(f"NOT ({self.text})", "one", self.devices)


def rows_to_steps(rows):
    """[(step, section, instruction, [operands])]. A row without an instruction carries one more operand of the instruction above it."""
    head = next(i for i, r in enumerate(rows[:15]) if "instruction" in [c.strip().lower() for c in r])
    low = [c.strip().lower() for c in rows[head]]
    ci, di = low.index("instruction"), next(i for i, c in enumerate(low) if c.startswith("i/o"))
    li = next((i for i, c in enumerate(low) if c.startswith("line statement")), None)
    si = next((i for i, c in enumerate(low) if c.startswith("step")), None)
    out, section = [], ""
    for row in rows[head + 1:]:
        cell = lambda k: row[k].strip() if k is not None and k < len(row) else ""
        section = cell(li) or section
        if cell(ci):
            out.append((cell(si), section, cell(ci), [cell(di)] if cell(di) else []))
        elif cell(di) and out:
            out[-1][3].append(cell(di))
    return out


def _writes(name, args):
    """The operands an instruction writes to; None when this module does not know the instruction."""
    up = name.upper()
    if up in _FIRST:
        return args[:1]
    if up in ("ZRST", "ZRSTP"):
        return args[:2]
    if _LAST.match(up):
        return args[-1:]
    return None


def analyse(rows, source="program"):
    """{"writes": {device: [{"op", "with", "when", "devices", "section", "step", "source"}]}, "reads": {device: times}, "copies": {device: [device]}, "unknown": {instruction: times}}"""
    result = {"writes": {}, "reads": {}, "copies": {}, "unknown": {}}
    stack, branches, blocks = [], [], []

    def read(args):
        for a in args:
            if is_device(a):
                result["reads"][a.upper()] = result["reads"].get(a.upper(), 0) + 1

    def wrote(device, op, extra, expr, section, step):
        for block in blocks:
            expr = block[1].join(expr, "AND")
        result["writes"].setdefault(device.upper(), []).append(
            {"op": op, "with": extra, "when": expr.text or "always", "devices": tuple(dict.fromkeys(expr.devices)), "section": section, "step": step, "source": source})

    for step, section, name, args in rows_to_steps(rows):
        up = name.upper()
        m = _CONTACT.match(up) if args else None
        c = _COMPARE.match(up)
        if ":=" in name or up.startswith(("IF ", "ELSIF ", "END_IF", "AND ", "OR ")):                 # one line of structured text
            for part in re.finditer(r"([A-Za-z_]\w*)\s*:=\s*([^;]+)", name):
                devices = [d for d in re.findall(r"\b[A-Z]{1,2}\d{1,5}\b", part.group(2)) if is_device(d)]
                cond = re.search(r"\bIF\s+(.+?)\s+THEN", name[:part.start()])
                read(devices)
                if is_device(part.group(1)):
                    wrote(part.group(1), ":=", part.group(2).strip(), Expr(cond.group(1) if cond else "see the structured text", "one", devices), section, step)
            continue
        if m or c:
            word = up[:2] if up.startswith(("LD", "OR")) else "AN"
            if c:
                expr = Expr(f"{args[0] if args else '?'} {c.group(3)} {args[1] if len(args) > 1 else '?'}", "one", [a.upper() for a in args if is_device(a)])
            else:
                tail = m.group(2) or ("I" if up in ("ANI", "ORI") else "")
                text = {"I": f"NOT {args[0]}", "P": f"{args[0]} rising", "F": f"{args[0]} falling"}.get(tail, args[0])
                expr = Expr(text, "one", [a.upper() for a in args if is_device(a)])
            read(args)
            if word == "LD" or not stack:
                stack.append(expr)
            else:
                stack[-1] = stack[-1].join(expr, "OR" if word == "OR" else "AND")
        elif up in ("ANB", "ORB") and len(stack) > 1:
            top = stack.pop()
            stack[-1] = stack[-1].join(top, "AND" if up == "ANB" else "OR")
        elif up == "INV" and stack:
            stack[-1] = stack[-1].inverted()
        elif up == "MPS":
            branches.append(stack[-1] if stack else Expr(""))
        elif up in ("MRD", "MPP") and branches:
            stack = [branches[-1] if up == "MRD" else branches.pop()]
        elif up == "MC":
            blocks.append((args[0] if args else "", stack[-1] if stack else Expr("")))
        elif up == "MCR":
            number = args[0] if args else ""
            while blocks and (not number or blocks[-1][0] >= number):
                blocks.pop()
        elif up in _IGNORED or re.match(r"^STB\d*$", up):
            continue
        else:
            now = stack[-1] if stack else Expr("")
            targets = _writes(name, args)
            if targets is None:
                result["unknown"][up] = result["unknown"].get(up, 0) + 1
                read(args)
                continue
            extra = " ".join(a for a in args if a not in targets)
            read([a for a in args if a not in targets])
            for t in targets:
                if is_device(t):
                    wrote(t, up, extra, now, section, step)
            if re.match(r"^D?MOVP?$", up) and len(args) == 2 and is_device(args[0]) and is_device(args[1]):
                copies = result["copies"].setdefault(args[0].upper(), [])
                if args[1].upper() not in copies:
                    copies.append(args[1].upper())
    return result
