"""ask.py -- answers a typed question from ProtoProbe's own help: the screens, the troubleshooting list, the PLC guide and the commands. No AI and no network: it finds the right
help text by its words, and says so when it finds nothing."""
import re

import console
import help_content
import plc_guide

SMALL = set("a an and any are as at be can do does for from get have how i if in into is it me my no not of on or our please should show so some tell that the then there this to use want what "
            "when where which who why will with you your protoprobe need we make about".split())
SAME = {"wifi": "network", "excel": "csv", "error": "fail", "failed": "fail", "failing": "fail", "disconnected": "timeout", "answering": "answer", "answers": "answer", "reading": "read", "reads": "read",
        "values": "value", "tags": "tag", "drawings": "drawing", "pictures": "picture", "photos": "photo", "scans": "scan", "connecting": "connect", "connected": "connect", "connection": "connect",
        "connections": "connect", "reports": "report", "problems": "problem", "issue": "problem", "bug": "problem", "ports": "port", "addresses": "address", "plcs": "plc"}


def words(text):
    out = []
    for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower()):
        for part in {w, *w.split("-"), w.replace("-", "")}:
            if part and part not in SMALL:
                out.append(SAME.get(part, part))
    return out


def _entries():
    """(title, strong words, other words, answer lines, screen key or "")"""
    for key, s in help_content.SCREENS.items():
        body = [s["summary"]] + [f"  {i}. {t}" for i, t in enumerate(s["steps"], 1)]
        yield s["title"], s["title"] + " " + s.get("use_when", ""), " ".join([s["summary"]] + list(s["steps"]) + list(s["watch"])), body, key
    for title, causes, fixes in help_content.TROUBLESHOOTING:
        yield title, title, " ".join(list(causes) + list(fixes)), ["Likely causes:"] + ["  - " + c for c in causes] + ["What to do:"] + ["  - " + f for f in fixes], ""
    for p in plc_guide.PLCS:
        yield p.name, p.name + " " + p.words, p.link + " " + p.setting, plc_guide.lines(p)[1:], ""
    for use, what in console.HELP:
        if use.startswith("("):
            continue
        yield "Command: " + use, use.split()[0] + " " + what, "", [what], ""


def answer(question, limit=2):
    """-> (text, screen key or ""). Every hit is scored by its rare words first, so 'port' alone does not beat 'fx5u port'."""
    asked = set(words(question))
    entries = [(t, set(words(a)), set(words(b)), body, key) for t, a, b, body, key in _entries()]
    if not asked:
        return "Type a question, for example: how do I connect an FX5U", ""
    rare = {w: 1.0 / (1 + sum(1 for e in entries if w in e[1] or w in e[2])) for w in asked}
    scored = sorted(((sum(rare[w] * (3 if w in strong else 1) for w in asked if w in strong or w in other), -i) for i, (_t, strong, other, _b, _k) in enumerate(entries)), reverse=True)
    best = [(s, entries[-i]) for s, i in scored[:limit] if s > 0]
    if not best:
        return "Nothing about that in ProtoProbe's help. Try other words, or type help for the commands.", ""
    best = [e for s, e in best if s >= best[0][0] * 0.6]
    text = "\n\n".join("\n".join([t] + body) for t, _s, _o, body, _k in best)
    key = best[0][4]
    if key:
        text += f"\n\nType  open {key}  to go there."
    return text, key
