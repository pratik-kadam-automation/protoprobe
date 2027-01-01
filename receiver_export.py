"""receiver_export.py -- what the receiver's own web page loaded, saved from the browser (Inspect > Network > Export HAR), or its answers pasted one after the other.
Pure functions, no network. Only three shapes are taken out of it and everything else, sign-in data included, is left unread:
  messages  a list of {timestamp / gateway_id ..., data: {name: value}}
  lists     {gateway_id, parameters: [{name, calculation_type, unit, title}]}
  hours     a list of {timeframe, name: {value, reading} or {avg, count ...}}: what the receiver added up for each hour"""
import base64
import json
import re
from collections import namedtuple
from urllib.parse import parse_qs, urlsplit

import log_data
import send_check as sc

Export = namedtuple("Export", "messages lists hours")             # [Message], {gateway: {name: want}}, {gateway: [(label, {name: {...}})]}
HOUR = re.compile(r"(\d{4}-\d\d-\d\d)-(\d{1,2})(AM|PM)$", re.I)


def is_har(text):
    return bool(re.match(r'\s*\{\s*"log"\s*:', text)) and '"entries"' in text


def _answers(text):
    """-> [(gateway named in the address, decoded answer)]"""
    if is_har(text):
        out = []
        for entry in json.loads(text)["log"]["entries"]:
            body = (entry.get("response") or {}).get("content") or {}
            raw = body.get("text") or ""
            try:
                if body.get("encoding") == "base64":
                    raw = base64.b64decode(raw).decode("utf-8")
                if raw.lstrip()[:1] in ("{", "["):
                    out.append((parse_qs(urlsplit(entry["request"]["url"]).query).get("gateway_id", [""])[0], json.loads(raw)))
            except (ValueError, KeyError):
                continue
        return out
    out, at, reader = [], 0, json.JSONDecoder()
    while True:
        at = re.compile(r"[\s,;]*").match(text, at).end()
        if at >= len(text):
            return out
        one, at = reader.raw_decode(text, at)
        out.append(("", one))


def _walk(item, depth=0):
    yield item
    if depth < 6:
        for one in item.values() if isinstance(item, dict) else item:
            if isinstance(one, (dict, list)):
                yield from _walk(one, depth + 1)


def _list_of(item):
    rows = item.get("parameters") if isinstance(item, dict) else None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in rows) or not any(sc._type(r) for r in rows):
        return {}
    return {r["name"]: {"type": sc._type(r), "unit": str(r.get("unit") or ""), "min": None, "max": None, "title": str(r.get("title") or "")} for r in rows}


def _hours_of(item):
    if not isinstance(item, list) or len(item) < 3 or not all(isinstance(r, dict) and isinstance(r.get("timeframe"), str) and HOUR.search(r["timeframe"]) for r in item):
        return []
    rows = []
    for r in item:
        day, hour, half = HOUR.search(r["timeframe"]).groups()
        rows.append((day, int(hour) % 12 + (12 if half.upper() == "PM" else 0), {k: v for k, v in r.items() if isinstance(v, dict) and v}))
    rows.sort(key=lambda r: r[:2])
    several = rows[0][0] != rows[-1][0]
    return [((day + " " if several else "") + f"{hour:02d}:00", tags) for day, hour, tags in rows]


def read(text):
    """-> Export, or None when this text is not such an export (then it is read as plain messages). Raises ValueError for an export with nothing useful in it."""
    text = text.lstrip("\ufeff")
    har = is_har(text)
    try:
        answers = _answers(text)
    except (ValueError, KeyError, TypeError, RecursionError):
        if har:
            raise ValueError("this browser export is not complete. Save it again.")
        return None
    messages, lists, hours, seen = [], {}, {}, set()
    for gateway, answer in answers:
        if not isinstance(answer, (dict, list)):
            continue
        for item in _walk(answer):
            found = _list_of(item)
            if found:
                lists.setdefault(str(item.get("gateway_id") or gateway), {}).update(found)
            found = _hours_of(item)
            if found and len(found) > len(hours.get(gateway, [])):
                hours[gateway] = found
            if isinstance(item, list) and item and all(isinstance(r, dict) and isinstance(r.get("data"), dict) and ("gateway_id" in r or "timestamp" in r) for r in item):
                for r in item:
                    key = json.dumps([r.get("gateway_id"), r.get("timestamp"), r["data"]], sort_keys=True)
                    if key not in seen:                                         # the page asks for the same hour again and again
                        seen.add(key)
                        messages.append(sc.Message(None, "", r))
    if not har and not lists and not hours:
        return None
    if not messages and not lists and not hours:
        raise ValueError("no messages, tag list or hourly totals in this browser export. Open a machine page of the receiver with Inspect > Network open, then save it again.")
    times = [sc.time_of(m) for m in messages]
    if all(t is not None for t in times):
        messages = [m for _t, _i, m in sorted((t, i, m) for i, (t, m) in enumerate(zip(times, messages)))]
    return Export(messages[-sc.MAX_MESSAGES:], lists, hours)


def expected(export):
    """The receiver's list in the form send_check.check uses, or None."""
    if not export.lists:
        return None
    return {"ids": {}, "tags": {n: w for tags in export.lists.values() for n, w in tags.items()}, "gateways": export.lists}


def check_hours(hours):
    """{gateway: [(label, {name: numbers})]} -> findings on what the receiver added up for each hour."""
    for gateway, rows in hours.items():
        for name in dict.fromkeys(n for _l, tags in rows for n in tags):
            have = [(label, tags[name]) for label, tags in rows if name in tags]
            added = [(label, log_data.number(v.get("value")), log_data.number(v.get("reading"))) for label, v in have if v.get("value") is not None]
            for label, value, reading in added:
                usual = sorted(v for l, v, _r in added if l != label and v and v > 0)
                if value and reading and reading >= 20 and len(usual) >= 3 and value > 20 * usual[len(usual) // 2] and value > 0.5 * reading:
                    n = round(value / reading)
                    whole = f", {n} times the whole counter" if n and abs(value / n / reading - 1) < 0.01 else ""
                    yield sc.Finding("wrong", name, f"In the hour from {label} the receiver added {log_data.show(value)}{whole}. Usual: {log_data.show(usual[len(usual) // 2])}.",
                                     "Most likely the counter fell to zero and came back: each time the whole counter is added again. Leave the tag out when the meter gives no reading, and ask the receiver to correct that hour.", gateway)
            gone = [label for label, tags in rows if name not in tags]
            if gone:
                last = [label for label, _v in have][-1]
                after = gone == [label for label, _t in rows][-len(gone):]
                yield sc.Finding("check", name, f"Last readings in the hour from {last}; none in the {len(gone)} hour{'s' if len(gone) > 1 else ''} after it." if after else f"No readings in {len(gone)} of {len(rows)} hours: {', '.join(gone[:6])}{' ...' if len(gone) > 6 else ''}.",
                                 "Right when the machine or the meter was switched off. If not, look at how the gateway reads it.", gateway)
