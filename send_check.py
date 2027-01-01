"""send_check.py -- "Check sent data": the messages a gateway sends, held against what the receiver expects. Pure functions: nothing is sent, changed or read from a PLC.

messages: [Message(when, topic, body)], body is the decoded JSON object. expected: {"ids": {...}, "tags": {name: {"type", "unit", "min", "max"}}} from a commissioning pack or a tag list.
In the standard format the type (instantaneous, cumulative ...) is not in the message but set at the receiver, so how a value BEHAVES is compared with its type.
A finding says what was seen; "check" means it can also be right, so the person decides."""
import csv
import difflib
import io
import json
import os
import re
import time
from collections import namedtuple

import log_data

Message = namedtuple("Message", "when topic body")
Finding = namedtuple("Finding", "level tag text fix gateway", defaults=("",))             # level: wrong / check / ok; gateway: only when more than one is checked
IDS = ("deployment_id", "gateway_id", "machine_id")
TYPES = {"inst": "instantaneous", "instantaneous": "instantaneous", "gauge": "instantaneous", "cum": "cumulative", "cumulative": "cumulative", "commulative": "cumulative", "cumm": "cumulative", "total": "cumulative",
         "delta": "delta", "inc": "delta", "increment": "delta", "bool": "boolean", "boolean": "boolean", "string": "string", "text": "string", "str": "string"}
TOTAL_NAME = re.compile(r"kwh|kvah|kvarh|energy|total|count|cumul|runhour|run_hour|odometer", re.I)
DELTA_NAME = re.compile(r"delta|(?:^|_)d_?k(wh|vah)|_inc$|increment", re.I)
PER_BATCH = re.compile(r"\b(last|previous|batch|heat|cycle)\b|\bcurrent (heat|batch|cycle|shift|job)\b", re.I)            # the energy of one batch is no running total
MAX_MESSAGES = 50000
FAILED = {"error", "err", "null", "none", "nan", "undefined", "timeout", "bad", "#ref!", "#n/a", "inf", "infinity"}          # no operator's text: a reading that failed
MANY = 4                                # so many tags with the same finding become one line; so many make a meter
FEW = 10                                # fewer readings than this cannot show how a value behaves


class BadJson(ValueError):
    def __init__(self, text, line, column):
        super().__init__(text)
        self.line, self.column = line, column


# --- reading what was pasted or opened ------------------------------------------------------------------------------------------
def _json(text, offset=0):
    try:
        return json.loads(text)
    except RecursionError:
        raise BadJson("This JSON is nested too deep.", 1 + offset, 1)
    except ValueError as exc:
        line, column = getattr(exc, "lineno", 1), getattr(exc, "colno", 1)
        raise BadJson(f"Line {line + offset}, character {column}: this is not correct JSON ({getattr(exc, 'msg', exc)}).", line + offset, column)


def _bodies(item, when=None, topic=""):
    """One decoded item -> messages. Opens lists, a Node-RED {payload, topic} and JSON kept as text inside it."""
    if isinstance(item, list):
        for one in item:
            yield from _bodies(one, when, topic)
    elif isinstance(item, dict) and isinstance(item.get("data"), list) and item["data"] and all(isinstance(x, dict) for x in item["data"]):
        shared = {k: v for k, v in item.items() if k != "data"}                              # {ids, data: [{parameter, value}, ...]}
        for one in item["data"]:
            yield Message(when, topic, {**shared, **one})
    elif isinstance(item, dict):
        inner = item.get("payload", item.get("body"))
        if isinstance(inner, str) and inner.strip()[:1] in "{[" and inner.strip():
            try:
                inner = json.loads(inner)
            except ValueError:
                pass
        if isinstance(inner, (dict, list)) and not isinstance(item.get("data"), dict):
            yield from _bodies(inner, when, str(item.get("topic") or topic))
        else:
            yield Message(when, topic, item)


def parse(text):
    """Pasted text -> [Message]: one JSON message, a list of them, one per line, or a webhook request with its headers. BadJson says the line that is wrong."""
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise BadJson("Nothing to check: paste a message, open a file or listen to MQTT.", 1, 1)
    offset = 0
    if re.match(r"\s*(POST|PUT|PATCH) \S+|\s*[A-Za-z][A-Za-z0-9-]{2,}: ", text):                # request line and headers, an empty line, then the body
        parts = re.split(r"\r?\n[ \t]*\r?\n", text, maxsplit=1)
        if len(parts) == 2:
            offset = text[:len(text) - len(parts[1])].count("\n")
            text = parts[1]
    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if line.strip()]
    if len(lines) > 1 and all(line.strip()[0] == "{" for _n, line in lines[:3]) and lines[0][1].strip()[-1] in "},":     # one message per line
        items = [_json(line.strip().rstrip(","), n - 1 + offset) for n, line in lines[:MAX_MESSAGES]]
    else:
        items = _json(text, offset)
    out = [m for m in _bodies(items)][:MAX_MESSAGES]
    if not out:
        raise BadJson("There is no message in it: a message is JSON with names and values, such as {\"data\": {\"Speed\": 12.5}}.", 1 + offset, 1)
    return out


def load(path):
    """A file -> ([Message], text to show)."""
    if os.path.splitext(path)[1].lower() == ".csv":
        rows = [Message(when, "", {"data": values}) for when, _group, values in log_data._rows_csv(path)][:MAX_MESSAGES]
        rows = [Message(m.when, "", {"data": {k: _cell(v) for k, v in m.body["data"].items() if v != ""}}) for m in rows]
        if not rows:
            raise ValueError("no rows in this file")
        return rows, "\n".join(json.dumps(m.body, ensure_ascii=False) for m in rows[:300])
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    return parse(text), text


def _cell(text):
    v = log_data.number(text)
    return text if v is None else v


def time_of(message):
    """When the message says it was made, in seconds, or None; else when it arrived is not used here."""
    for key in log_data.TIME_NAMES:
        for name, value in message.body.items():
            if name.lower() == key and not isinstance(value, (dict, list)):
                return log_data.moment(value)
    return None


def values_of(message):
    """{name: (value, type or '', unit or '')}. Reads {data: {name: value}}, {data: {name: {value, type, unit}}} and one event per message {parameter, value, type, unit}."""
    body = message.body
    name = next((body[k] for k in ("parameter", "tag", "param", "parameter_name", "tag_name") if isinstance(body.get(k), str)), None)
    if name and "value" in body:
        return {name: (body["value"], _type(body), str(body.get("unit") or ""))}
    out = {}
    for key, value in log_data.values_of(body).items() if isinstance(body.get("data"), dict) else [(k, v) for k, v in body.items() if k.lower() not in log_data.NOT_SIGNALS and k.lower() not in log_data.TIME_NAMES and k not in IDS]:
        if isinstance(value, dict):
            if "value" in value:
                out[key] = (value["value"], _type(value), str(value.get("unit") or ""))
        elif not isinstance(value, list):
            out[key] = (value, "", "")
    return out


def _type(item):
    return next((TYPES[str(item[k]).lower()] for k in ("type", "mode", "calculation", "calc_type", "calculation_type") if str(item.get(k, "")).lower() in TYPES), "")


# --- what the receiver expects --------------------------------------------------------------------------------------------------
def from_pack(pack):
    """A commissioning pack -> expected."""
    site, machines = pack.get("site") or {}, pack.get("machines") or []
    tags = {}
    for m in machines:
        prefix = (m.get("plc") or {}).get("prefix") or ""
        for t in m.get("tags") or []:
            tags[prefix + t["name"]] = {"type": TYPES.get(str(t.get("type", "")).lower(), ""), "unit": t.get("unit") or "", "min": t.get("min"), "max": t.get("max")}
    ids = {"deployment_id": site.get("deployment_id") or "", "gateway_id": site.get("gateway_id") or "", "machine_id": [m["machine_id"] for m in machines if m.get("machine_id")]}
    if not tags:
        raise ValueError("this pack has no tags")
    return {"ids": ids, "tags": tags}


HEADS = {"name": ("name", "parameter", "parameter name", "parameter reference", "reference name", "tag", "tag name", "signal"), "type": ("type", "calculation", "calculation type", "calc type", "mode", "kind", "data type"),
         "unit": ("unit", "units", "uom"), "min": ("min", "minimum", "low"), "max": ("max", "maximum", "high"), "machine_id": ("machine_id", "machine id", "machine")}


def from_list(text):
    """The receiver's own tag list (CSV, or pasted from Excel): a heading line with at least a name column; type, unit, min, max and machine ID when it has them."""
    head = text.lstrip("\ufeff").split("\n", 1)[0]
    rows = [r for r in csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=max(",;\t", key=head.count)) if any(c.strip() for c in r)]
    low = [re.sub(r"[_\s]+", " ", c.strip().lower()) for c in rows[0]] if rows else []
    at = {key: next((low.index(n.replace("_", " ")) for n in names if n.replace("_", " ") in low), None) for key, names in HEADS.items()}
    if at["name"] is None:
        raise ValueError("no name column. The first line needs headings, for example: name, type, unit")
    tags, machines = {}, []
    for row in rows[1:]:
        cell = lambda key: row[at[key]].strip() if at[key] is not None and at[key] < len(row) else ""
        if cell("name"):
            tags[cell("name")] = {"type": TYPES.get(cell("type").lower(), ""), "unit": cell("unit"), "min": log_data.number(cell("min")), "max": log_data.number(cell("max"))}
        if cell("machine_id") and cell("machine_id") not in machines:
            machines.append(cell("machine_id"))
    if not tags:
        raise ValueError("no tags under the heading line")
    return {"ids": {"machine_id": machines}, "tags": tags}


def load_expected(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    if text.lstrip()[:1] in ("{", "["):
        import receiver_export                                            # it uses this module
        export = receiver_export.read(text)
        if export and export.lists:
            return receiver_export.expected(export)
        return from_pack(json.loads(text))
    return from_list(text)


# --- the checks -----------------------------------------------------------------------------------------------------------------
def behaviour(values):
    """How a row of numbers moves: 'rises' (a running total, with at most a few resets), 'falls and rises', 'constant', or '' when there are too few."""
    if len(values) < FEW:
        return ""
    ups = downs = resets = 0
    for a, b in zip(values, values[1:]):
        if b > a:
            ups += 1
        elif b < a:
            downs += 1
            resets += a > 0 and 0 <= b <= 0.1 * a                                        # back to (almost) zero: a counter reset
    if not ups and not downs:
        return "constant"
    if downs == resets and ups >= 5 and resets <= max(1, ups // 5):
        return "rises"
    return "falls and rises"


def back_again(numbers):
    """Places where a running total falls to (almost) zero and is back at its old level a few readings later: a failed reading sent as 0, not a reset."""
    top = 0
    if behaviour([top := n for n in numbers if n > 0.1 * top]) == "falls and rises":                # a power or a speed: falling is normal there
        return []
    return [i for i in range(1, len(numbers) - 1) if numbers[i - 1] >= 20 and 0 <= numbers[i] <= 0.1 * numbers[i - 1] and any(0.99 * numbers[i - 1] <= x <= 1.5 * numbers[i - 1] for x in numbers[i + 1:i + 6])]


def _units(names):
    """{tag: its meter or machine, by the start of its name (F3_M1_kWh: F3_M1, else F3)}; only where at least MANY tags start the same."""
    starts = lambda n: ["_".join(n.split("_")[:k]) for k in (2, 1)] if "_" in n else []
    size = {}
    for name in names:
        for s in starts(name):
            size[s] = size.get(s, 0) + 1
    return {n: next((s for s in starts(n) if size[s] >= MANY), "") for n in names}


def _failed(value):
    return isinstance(value, str) and value.strip().lower() in FAILED


def _all_failed(values, units):
    """The meters of which (almost) all values of one message failed: switched off, or no answer at all. One value alone is another matter."""
    some = {}
    for name, (value, _t, _u) in values.items():
        if units.get(name):
            some.setdefault(units[name], []).append(_failed(value))
    return {u for u, bad in some.items() if sum(bad) >= MANY and sum(bad) >= 0.8 * len(bad)}


def _clock(times):
    """Times -> ', 21:15 to 22:11', or '' when they are not known."""
    known = [t for t in times if t is not None]
    if not known:
        return ""
    form = "%H:%M" if time.localtime(known[0])[:3] == time.localtime(known[-1])[:3] else "%d %b %H:%M"
    first, last = (time.strftime(form, time.localtime(t)) for t in (known[0], known[-1]))
    return f", {first}" + (f" to {last}" if last != first else "")


def _same(a, b):
    return re.sub(r"[\s_.-]+", "", str(a)).lower() == re.sub(r"[\s_.-]+", "", str(b)).lower()


def _how_differs(sent, wanted):
    if str(sent).strip() == str(wanted).strip():
        return "a space before or after it"
    return "only capitals, spaces or - _ differ" if _same(sent, wanted) else ""


def _check_ids(messages, expected):
    for key in IDS:
        wanted = expected["ids"].get(key) or []
        wanted = [wanted] if isinstance(wanted, str) else wanted
        sent = list(dict.fromkeys(str(m.body[key]) for m in messages if m.body.get(key) not in (None, "")))
        if not sent:
            if key != "machine_id" and wanted:
                yield Finding("wrong", key, f"{key} is not in the message. Expected: {wanted[0]}", "Fill it in at the gateway.")
            elif key == "machine_id" and wanted:
                yield Finding("check", key, f"No machine_id in the message. Expected machine: {', '.join(wanted)}", "Right if the receiver knows the machine by the gateway or by the tag names. If not, it must be sent.")
            continue
        missing = sum(m.body.get(key) in (None, "") for m in messages)
        if missing:
            yield Finding("check", key, f"{key} is empty or missing in {missing} of {len(messages)} messages.", "")
        for one in sent:
            if wanted and one not in wanted:
                near = next((w for w in wanted if _how_differs(one, w)), None)
                yield Finding("wrong", key, f'Sent "{one}", expected "{near or ", ".join(wanted)}"' + (f": {_how_differs(one, near)}." if near else "."), "They must be exactly equal, or the receiver stores it under another name or drops it.")
            elif one != one.strip():
                yield Finding("wrong", key, f'"{one}" has a space before or after it.', "Remove the space.")
            elif wanted:
                yield Finding("ok", key, one, "")


def _check_names(seen, expected):
    tags = expected["tags"]
    missing, extra = [n for n in tags if n not in seen], [n for n in seen if n not in tags]
    almost = {}                                                          # the sure ones first, for all names: Total_kwh is Total_kWh, not its neighbour Total_kW
    for name in missing:
        near = next((x for x in extra if x not in almost.values() and _how_differs(x, name)), None)
        if near is not None:
            almost[name] = near
    extra = [x for x in extra if x not in almost.values()]
    for name in list(missing):
        near = almost.get(name)
        if near is None:
            close = difflib.get_close_matches(name.lower(), [x.lower() for x in extra], 1, 0.8)
            near = next((x for x in extra if close and x.lower() == close[0]), None)
        if near is not None:
            if near in extra:
                extra.remove(near)
            yield Finding("wrong", near, f'Sent as "{near}", expected "{name}".' + (f" {_how_differs(near, name).capitalize()}." if _how_differs(near, name) else ""), "Use exactly the expected name, or ask the receiver to add this one. Check that both mean the same value.")
        else:
            yield Finding("wrong", name, "Expected, but never sent.", "Is it read at the gateway? A tag that could not be read is left out.")
    for name in extra:
        yield Finding("check", name, "Sent, but not in the expected list.", "The receiver may ignore it. Add it there, or stop sending it.")


def _check_tag(name, rows, want, times=None, off=None):
    """rows: [(value, sent type, sent unit)] in time order; times: when each was made, or None; off: for each, whether its whole meter failed."""
    times, off = times or [None] * len(rows), off or [False] * len(rows)
    want = want or {}
    kind, found = want.get("type", ""), []
    sent_type = next((t for _v, t, _u in reversed(rows) if t), "")
    sent_unit = next((u for _v, _t, u in reversed(rows) if u), "")
    add = lambda level, text, fix="": found.append(Finding(level, name, text, fix))
    if sent_type and kind and sent_type != kind:
        add("wrong", f"Sent as {sent_type}, expected {kind}.", "Change the type on one side so that both are the same.")
    if sent_unit and want.get("unit") and sent_unit != want["unit"]:
        add("wrong", f'Unit "{sent_unit}" sent, "{want["unit"]}" expected.', "A different unit needs a different scale.")
    values = [v for v, _t, _u in rows]
    empty = sum(v is None or v == "" for v in values)
    if empty:
        add("check", f"Empty in {empty} of {len(values)} messages.", "Leave the tag out when there is no reading.")
    words = [v for v in values if isinstance(v, str) and v]
    if words and kind != "string":
        quoted = [v for v in words if log_data.number(v) is not None]
        if quoted:
            add("check", f'A number sent as text: "{quoted[-1]}".', "Send it without quotation marks; some receivers do not add up or average text.")
        whole = [t for t, v, gone in zip(times, values, off) if gone and _failed(v)]
        if whole:
            add("check", f"Failed together with the rest of its meter: {len(whole)} of {len(values)} times{_clock(whole)}.", "Right when that meter or machine was switched off. Better leave the tag out than send a word. If it was running: power, cable or address of that meter.")
        other = [v for v, gone in zip(values, off) if isinstance(v, str) and v and log_data.number(v) is None and not (gone and _failed(v))]
        if other and (kind or len(other) < len(values) or other[-1].strip().lower() in FAILED):
            add("wrong", f'Text instead of a number: "{other[-1][:40]}" ({len(other)} of {len(values)} times{_clock([t for t, v, gone in zip(times, values, off) if isinstance(v, str) and v in other and not (gone and _failed(v))])}).',
                "Leave the tag out when the reading failed." + (" The rest of its meter did answer, so single replies get lost: look at its cable, terminals, earthing and the reply timeout." if len(other) < len(values) and _failed(other[-1]) else ""))
    numbers = [n for n in (log_data.number(v) for v in values if v is not None) if n is not None]
    if not numbers or kind == "string":
        return found or [Finding("ok", name, f"Last: {values[-1]}", "")]
    low, high = want.get("min"), want.get("max")
    beyond = [n for n in numbers if low is not None and n < low or high is not None and n > high]
    if beyond:
        add("wrong", f"Outside {log_data.show(low) if low is not None else '...'} to {log_data.show(high) if high is not None else '...'}: {log_data.show(beyond[-1])} ({len(beyond)} times).", "Check the scale, the data type and the byte order.")
    if kind == "boolean" and any(n not in (0, 1) for n in numbers):
        add("wrong", f"An on / off value must be 0 or 1. Sent: {log_data.show(next(n for n in numbers if n not in (0, 1)))}", "A whole word is sent instead of one bit?")
    kind = kind or sent_type
    total_name = bool(TOTAL_NAME.search(name)) and not DELTA_NAME.search(name)
    fallen = back_again(numbers) if kind == "cumulative" or total_name and kind != "delta" else []
    if fallen:
        when = [t for t, v in zip(times, values) if v is not None and log_data.number(v) is not None]
        add("wrong", f"A running total that falls to {log_data.show(numbers[fallen[0]])} and is back at {log_data.show(numbers[fallen[0] - 1])} or more soon after ({len(fallen)} time{'s' if len(fallen) > 1 else ''}{_clock([when[i] for i in fallen])}).",
            "The receiver takes each fall for a new start and adds the whole counter again. Leave the tag out when the meter gives no reading.")
        top = 0
        numbers = [top := n for n in numbers if n > 0.1 * top]                         # without the false zeros: how it moves otherwise
    how = behaviour(numbers)
    span = f"{log_data.show(numbers[0])} to {log_data.show(numbers[-1])}"
    label = f"{name} {want.get('title') or ''}".replace("_", " ")
    if kind == "instantaneous" and not (PER_BATCH.search(label) and not re.search("count", label, re.I)):
        if total_name and how in ("rises", "", "constant"):
            add("wrong", f"Set as instantaneous, but this is a running total by its name{' and it only goes up: ' + span if how == 'rises' else ''}.", "The receiver averages it, and an average of a total means nothing. Set it to cumulative, or send what was added (delta).")
        elif how == "rises":
            add("check", f"Set as instantaneous, but it only goes up: {span} in {len(numbers)} readings.", "A counter or a total must be cumulative: instantaneous gets averaged. A temperature that is heating up is right as it is.")
    elif kind == "cumulative":
        if how == "falls and rises":
            add("wrong", f"Set as cumulative, but it goes up and down: {span}.", "A running total never falls except at a reset. Send the counter itself, or set it to instantaneous or delta.")
    elif kind == "delta":
        if min(numbers) < 0:
            add("wrong", f"A delta is never negative. Sent: {log_data.show(min(numbers))}", "At a counter reset send 0 and start again from the new value.")
        if how == "rises":
            add("wrong", f"Set as delta, but it only goes up: {span}.", "It looks like the running total. The receiver would add up the totals. Send what was added, or set it to cumulative.")
    elif not kind and (total_name or how == "rises"):
        add("check", ("A running total by its name" if total_name else f"It only goes up: {span} in {len(numbers)} readings") + ". The receiver must have it as cumulative.", "As instantaneous it would be averaged.")
    if not found:
        found.append(Finding("ok", name, f"{kind or 'no type given'}, last {log_data.show(numbers[-1])}" + ("" if how else f" ({len(numbers)} readings: too few to see how it moves)"), ""))
    return found


def _check_time(messages, now):
    times = [(time_of(m), m.when) for m in messages]
    known = [t for t, _w in times if t is not None]
    if not known:
        return
    ahead = [t for t in known if t > now + 120]
    live = [t - w for t, w in times if t is not None and w is not None]
    off = sorted(live)[len(live) // 2] if live else (ahead[-1] - now if ahead else 0)
    if abs(off) > 120:
        half = round(off / 1800)
        zone = half and abs(off - half * 1800) < 120 and abs(half) <= 28
        yield Finding("wrong", "time", f"The time in the message is {log_data.length(abs(off))} {'ahead of' if off > 0 else 'behind'} this laptop.", "That is a time zone: local time is sent as if it were UTC, or the other way round." if zone else "Set the gateway's clock.")
    back = sum(b < a for a, b in zip(known, known[1:]))
    if back:
        yield Finding("check", "time", f"The time goes backwards {back} times.", "Newest first is normal for an export. In live data it means late or replayed messages.")
    same = len(known) - len(set(known))
    if same and not any("parameter" in m.body for m in messages):
        yield Finding("check", "time", f"{same} messages have a time that was already used.", "The receiver may count them twice or keep only one.")
    order = sorted(set(known))
    steps = sorted(b - a for a, b in zip(order, order[1:]))
    if len(steps) >= 5:
        usual = steps[len(steps) // 2]
        holes = [s for s in steps if s > max(300, 3 * usual)]
        if holes:
            yield Finding("check", "time", f"{len(holes)} gaps; the longest is {log_data.length(holes[-1])}. Usual: every {log_data.length(usual)}.", "Nothing was sent or stored in that time.")


def _check_plc(latest, plc, expected):
    """The value in the newest message against the value ProtoProbe reads now."""
    for name, real in plc.items():
        if name not in latest:
            continue
        sent, real = log_data.number(latest[name]), log_data.number(real)
        if sent is None or real is None:
            continue
        if abs(sent - real) <= max(0.02 * abs(real), 1e-6):
            yield Finding("ok", name, f"PLC now {log_data.show(real)}, sent {log_data.show(sent)}", "")
            continue
        ratio = real / sent if sent else 0
        factor = next((f for f in (10, 100, 1000, 0.1, 0.01, 0.001) if ratio and abs(ratio / f - 1) < 0.03), None)
        yield Finding("wrong" if factor else "check", name, f"PLC now {log_data.show(real)}, sent {log_data.show(sent)}.", f"{factor:g} times different: the scale is missing or used twice." if factor
                      else "Right if it changed since the message was sent, or a delta is sent. Listen again and compare at the same moment.")


def check(messages, expected=None, plc=None, now=None):
    """-> [Finding], the wrong ones first. plc: {sent name: value ProtoProbe reads now}."""
    now = time.time() if now is None else now
    if expected and expected.get("gateways"):
        return _by_gateway(messages, expected, plc, now)
    when = [time_of(m) for m in messages]
    if all(w is not None for w in when) and when != sorted(when):
        ordered = [m for _w, _i, m in sorted((w, i, m) for i, (w, m) in enumerate(zip(when, messages)))]
    else:
        ordered = messages
    rows, times, off = {}, {}, {}
    sent = [values_of(m) for m in ordered]
    units = _units(dict.fromkeys(n for v in sent for n in v))
    for m, values in zip(ordered, sent):
        made, gone = time_of(m) or m.when, _all_failed(values, units)
        for name, cell in values.items():
            off.setdefault(name, []).append(units[name] in gone)
            rows.setdefault(name, []).append(cell)
            times.setdefault(name, []).append(made)
    out = []
    if not rows:
        out.append(Finding("wrong", "data", "No values found in the message.", 'The standard form is {"deployment_id": ..., "gateway_id": ..., "data": {name: value}}.'))
    if expected:
        out += _check_ids(messages, expected)
        out += _check_names(rows, expected)
    for name, cells in rows.items():
        out += _check_tag(name, cells, (expected or {"tags": {}})["tags"].get(name), times[name], off[name])
    out += _check_time(messages, now)
    if plc:
        out += _check_plc({n: c[-1][0] for n, c in rows.items()}, plc, expected)
    bad = {f.tag for f in out if f.level != "ok"}
    out = [f for f in out if f.level != "ok" or f.tag not in bad]
    return by_level(out)


def by_level(findings):
    return sorted(findings, key=lambda f: ("wrong", "check", "ok").index(f.level))


def _by_gateway(messages, expected, plc, now):
    """The receiver keeps one list for each gateway: each gateway's messages against its own list."""
    lists, sent = expected["gateways"], {}
    for m in messages:
        sent.setdefault(str(m.body.get("gateway_id") or ""), []).append(m)
    out = []
    for gateway, rows in sent.items():
        known = lists.get(gateway) or (next(iter(lists.values())) if len(lists) == 1 and not gateway else None)
        if known is None:
            out.append(Finding("wrong", "gateway_id", f'"{gateway}" is not in the receiver\'s list. It knows: {", ".join(lists)}', "They must be exactly equal.", gateway))
        out += [f._replace(gateway=gateway) for f in check(rows, {"ids": {}, "tags": known} if known else None, plc, now)]
    for gateway in lists:
        if sent and gateway not in sent and "" not in sent:
            out.append(Finding("check", "gateway_id", f"No message of {gateway} here, so its {len(lists[gateway])} tags were not checked.", "Open a page of one of its machines too before you save.", gateway))
    return by_level(out)


def grouped(findings):
    """-> [(label, [Finding])]: tags with the same result, text and gateway together, in the same order. All fine tags of a gateway are one line."""
    sets = {}
    for f in findings:
        sets.setdefault((f.level, f.gateway) if f.level == "ok" else f[:1] + f[2:], []).append(f)
    out = []
    for some in sets.values():
        if len(some) < MANY:
            out += [(f.tag, [f]) for f in some]
            continue
        first = list(dict.fromkeys(f.tag.split("_")[0] for f in some))
        out.append((f"{len(some)} tags" + (f" ({', '.join(first)})" if len(first) <= 4 and all("_" in f.tag for f in some) else ""), some))
    return out


def summary(findings, messages, expected):
    n = {level: len({f.tag for f in findings if f.level == level}) for level in ("wrong", "check", "ok")}
    if not messages and findings:
        return f"No messages in it, only the receiver's own data: {n['wrong']} wrong, {n['check']} to check."
    return f"{len(messages)} message{'s' if len(messages) != 1 else ''}: {n['wrong']} wrong, {n['check']} to check, {n['ok']} fine." + ("" if expected else " Nothing to compare with yet: choose what the receiver expects.")


def report(findings, messages, expected, source=""):
    lines = ["Check sent data, " + time.strftime("%Y-%m-%d %H:%M"), *([source] if source else []), summary(findings, messages, expected), ""]
    for label, some in grouped(findings):
        f = some[0]
        if len(some) > 1 and f.level == "ok":
            lines.append(f"OK     {label}: nothing to do.")
            continue
        lines.append(f"{f.level.upper():6} {label}: {f.text}" + (f"\n       {f.fix}" if f.fix else "") + (f"\n       {', '.join(x.tag for x in some)}" if len(some) > 1 else ""))
    return "\n".join(lines)
