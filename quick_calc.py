"""quick_calc.py -- sums a person types on Ask / commands: a scale between two ranges ("0-27648 to 0-10 value 13824") and plain arithmetic. Pure; no eval."""
import ast
import operator
import re

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}
NUM = r"[-+]?\d+(?:\.\d+)?"
RANGE = rf"({NUM})\s*(?:-|\.\.|to|and)\s*({NUM})\s*([^\d\s=>-][^\d\s=>]*)?"


def fmt(v):
    return f"{v:.7g}"


def scale(text):
    """'scale 4-20 mA to 0-10 bar, value 12' -> lines, or None when two ranges are not there."""
    m = re.search(RANGE + r"\s*(?:to|=|->|into|as|is)\s*" + RANGE, text, re.I)
    if not m:
        return None
    a, b, c, d = (float(m.group(i)) for i in (1, 2, 4, 5))
    if a == b:
        return ["The first range starts and ends at the same number: nothing to scale."]
    unit = (m.group(6) or "").rstrip(",.;?")
    unit = "" if unit.lower() in ("value", "for", "raw") else unit
    k = (d - c) / (b - a)
    off = c - a * k
    out = ["Scale", "value = raw x multiplier + offset", f"Multiplier: {fmt(k)}", f"Offset: {fmt(off)}"]
    rest = re.search(NUM, text[m.end():])
    x = float(rest.group()) if rest else (a + b) / 2
    out.append(f"{'Result' if rest else 'Check'}: raw {fmt(x)} = {fmt(x * k + off)} {unit}".rstrip())
    return out + ["Type both into the tag (Connections > Manage Tags), then compare with the HMI."]


def arithmetic(text):
    """'1.732*415*20*0.8/1000' -> lines, or None when it is not only a sum."""
    t = re.sub(r"^\s*(calc|calculate|what is)\b|[=?]\s*$", "", text, flags=re.I).strip()
    if len(t) > 200 or not re.search(r"\d\s*[-+*/x]\s*[-(\d.]", t) or not re.fullmatch(r"[\d\s.+\-*/()x]+", t) or "//" in t or "**" in t or re.fullmatch(r"\d{1,4}-\d{1,2}-\d{1,4}", t):
        return None

    def value(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](value(n.left), value(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](value(n.operand))
        raise ValueError
    try:
        return [f"= {fmt(value(ast.parse(t.replace('x', '*'), mode='eval').body))}"]
    except ZeroDivisionError:
        return ["Division by zero."]
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        return None


def answer(text):
    got = scale(text) or arithmetic(text)
    return "\n".join(got) if got else None
