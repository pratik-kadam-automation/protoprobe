"""logic_ai.py -- ask an AI for a change in a flow's logic, and take the answer back. ProtoProbe calls no AI: the engineer reads the request, pastes it into the AI of his choice
and pastes the answer here. Whether the answer is right is then measured with logic_replay on an old log; an answer is never used untested and never goes to a gateway from here."""
import copy
import difflib
import json
import os
import re
import time

import logic_replay as lr

IDS = re.compile(r"\b(?:DP|GW)_[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*\b")
OTHER = ((re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "MAIL"), (re.compile(r"\b(?:https?|mqtts?|wss?|tcp|ssl)://[^\s'\"<>]+"), "URL"), (re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])"), "IP"),
         (re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|in|io)\b"), "HOST"))
MARK = re.compile(r"^[ \t]*//[ \t]*NODE:[ \t]*([A-Z]+(?: \d+)?)[ \t]*$", re.M)

SHORTENED = re.compile(r"^\s*(//|/\*)?\s*(\.\.\.|\u2026)(?![\w\[(])|^\s*(//|/\*).*\b((rest|remainder) of|existing|remaining|unchanged|same as before)\b.*", re.I)


class AnswerError(ValueError):
    pass


def labels(flow):
    """{label: node id} of the nodes the AI may change: CONFIG and CALC (numbered when there are several)."""
    parts = lr.parts_of(flow)
    out = {}
    for word, ids in (("CONFIG", parts["config"]), ("CALC", [c["id"] for c in parts["calc"]])):
        for n, i in enumerate(ids, 1):
            out[word if len(ids) == 1 else f"{word} {n}"] = i
    return out


def hide(text, words=()):
    """(text without IDs, addresses and the given words, {stand-in: original}). Names in comments that nobody gave are not found: the engineer reads the text."""
    back, seen = {}, {}

    def stand_in(original, kind):
        if original not in seen:
            seen[original] = f"HIDDEN_{kind}_{sum(1 for v in back if v.startswith(f'HIDDEN_{kind}_')) + 1}"
            back[seen[original]] = original
        return seen[original]
    codes = {part for m in IDS.findall(text) for part in m.split("_")[1:-1] if len(part) >= 3 and not part.isdigit()}            # DP_ACME_001: ACME may stand elsewhere too
    codes |= {part for m in re.findall(r"['\"]([\w./-]+?)/(?:DP|GW)_", text) for part in m.split("/") if len(part) >= 3}                # the start of a topic: often a company's name
    codes |= set(re.findall(r"\bsite\s*=\s*\{\s*name\s*:\s*['\"]([^'\"]{3,})['\"]", text))
    text = IDS.sub(lambda m: stand_in(m[0], "ID"), text)
    for rx, kind in OTHER:
        text = rx.sub(lambda m, kind=kind: stand_in(m[0], kind), text)
    for word in sorted({w.strip() for w in [*words, *codes] if len(w.strip()) >= 2}, key=len, reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", lambda m: stand_in(m[0], "NAME"), text, flags=re.I)
    return text, back


def show_again(text, back):
    for token in sorted(back, key=len, reverse=True):
        text = re.sub(re.escape(token) + r"(?!\d)", lambda _m, t=token: back[t], text)
    left = re.search(r"HIDDEN_[A-Z]+_\d+", text)
    if left:
        raise AnswerError(f"the answer holds {left[0]}, which was not in the request")
    return text


RULES = """Rules for your answer
- Change only what the rule needs. Keep the message, its keys and every other calculation as they are.
- A limit or a time goes into CONFIG with its unit in a comment, not into CALC as a bare number.
- Use only the points in the list below. When the rule needs one that is not there, or the rule can be read in two ways, do not write code: ask me.
- CALC runs every {tick:g} s. A point that is not read must never count as 0.
- Plain JavaScript of a Node-RED function node. Keep state in the flow's own store, as now. No setTimeout, setInterval, require, files or network.
- Words that start with HIDDEN_ stand for names I took out: keep them exactly.
- Give each changed node in full, in its own code block. Its first line must be exactly:  // NODE: {names}
- After the code: what you changed, and every assumption you made."""


def request(rule, flow, points, columns, result="", details=""):
    """The text for the AI. points: {flow point: log column}; columns: [(name, lowest, highest, seconds between readings)]; result: the comparison with the logbook so far."""
    rule = " ".join(rule.split())
    if not rule:
        raise AnswerError("write the rule first, for example: a batch starts when the current is above 500 A for 10 s")
    by_id, names, tick = {n.get("id"): n for n in flow}, labels(flow), lr.parts_of(flow)["tick"]
    ranges = {c[0]: c for c in columns}
    out = ["Change the logic of a Node-RED flow on an industrial gateway. I will test your answer on an old log of the machine.", "", "The rule I want", rule, "",
           RULES.format(tick=tick, names="   or   // NODE: ".join(names)), "", "Points the logic can read (range seen in the log)"]
    for p, c in points.items():
        r = ranges.get(c)
        out.append(f"- {p}" + (f": {r[1]} to {r[2]}, one reading every {r[3]:g} s in the log" if r else ""))
    if result:
        out += ["", "Result of the logic as it is now, against the operator's logbook", result]
    if details:
        out += [details]
    for label, i in names.items():
        out += ["", f"The node {label} as it is now", "```javascript", f"// NODE: {label}", (by_id[i].get("func") or "").rstrip(), "```"]
    return "\n".join(out) + "\n"


def read_answer(text, allowed):
    """{label: code} from a pasted answer: every part that begins with a // NODE: line. The whole reply, or only the code blocks."""
    marks = list(MARK.finditer(text.replace("\r\n", "\n")))
    text = text.replace("\r\n", "\n")
    if not marks:
        raise AnswerError("no code found. Each code block must begin with a line such as:  // NODE: CALC\nPaste the whole answer. If the AI asked a question, answer it there first.")
    out = {}
    for m, after in zip(marks, marks[1:] + [None]):
        code = text[m.end():after.start() if after else len(text)]
        code = re.split(r"^[ \t]*```", code, maxsplit=1, flags=re.M)[0].strip("\n").rstrip()
        if m[1] not in allowed:
            raise AnswerError(f"the answer changes a node '{m[1]}' that was not in the request")
        if m[1] in out:
            raise AnswerError(f"the node {m[1]} is in the answer twice. Paste only the last version.")
        if not code.strip():
            raise AnswerError(f"the node {m[1]} is empty in the answer")
        out[m[1]] = code + "\n"
    return out


def apply(flow, codes):
    """-> (a copy of the flow with the new code, [(label, '-' or '+', line)] what is different)."""
    new, names, changes = copy.deepcopy(flow), labels(flow), []
    by_id = {n.get("id"): n for n in new}
    for label, code in codes.items():
        node = by_id[names[label]]
        old = (node.get("func") or "").rstrip().splitlines()
        changes += [(label, d[0], d[2:]) for d in difflib.ndiff(old, code.rstrip().splitlines()) if d[0] in "+-" and d[2:].strip()]
        if any(c[0] == label and c[1] == "+" and SHORTENED.search(c[2]) for c in changes):
            raise AnswerError(f"the node {label} is shortened ('...' or 'rest of the code'). Ask the AI for the complete node.")
        node["func"] = code.rstrip() + "\n"
    if not changes:
        raise AnswerError("the answer is the same as the logic you already have")
    return new, changes


def save(flow, folder, beside):
    """A new file for the changed flow; the file it came from is never touched. beside: that file's path, for the name."""
    os.makedirs(folder, exist_ok=True)
    stem = re.sub(r" AI \d{8}-\d{6}(-\d+)?$", "", os.path.splitext(os.path.basename(beside))[0])
    name, n = f"{stem} AI {time.strftime('%Y%m%d-%H%M%S')}", 1
    path = os.path.join(folder, name + ".json")
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{name}-{n}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(flow, f, indent=1, ensure_ascii=False)
    return path
