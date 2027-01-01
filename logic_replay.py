"""logic_replay.py -- run a Node-RED flow's own logic over an old gateway log, then hold the result against the operator's logbook.

The flow's CONFIG, CALC and GATE function nodes run unchanged in Node.js on a clock that follows the log, so a day takes seconds. Every other node is left out: nothing is
read from a PLC, sent, or written. The code runs in Node.js with its permission switch on (no files, no programs). It is for the engineer's own flow files, not for code from strangers.
No AI and no guessing: a point of the flow without a column in the log is named, never filled in."""
import bisect
import collections
import json
import re
import statistics
import subprocess
import threading
import time

import log_data as ld
import logbook as lb

Replay = collections.namedtuple("Replay", "signals points inputs start end took warnings")      # signals: what the flow would have sent, {name: Signal}; points: {flow point: log column}
MAX_DAYS = 45

RUNNER = r"""
'use strict';
const vm = require('vm');
let text = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', d => { text += d; });
process.stdin.on('end', () => {
  try { process.stdout.write(JSON.stringify(main(JSON.parse(text)))); }
  catch (e) { process.stdout.write(JSON.stringify({error: String(e && e.message || e)})); }
});
function main(job) {
  let now = job.start * 1000;
  const Real = Date;
  class Clock extends Real { constructor(...a) { if (a.length) super(...a); else super(now); } static now() { return now; } }
  function make(probe) {
    const warned = [], flows = {}, all = {}, out = [];
    const store = m => ({get: k => m[k], set: (k, v) => { m[k] = v; }, keys: () => Object.keys(m)});
    const late = name => () => { throw new Error('it uses ' + name + ', which cannot follow the time of a log'); };
    const box = vm.createContext({Date: Clock, console: {log() {}}, setTimeout: late('setTimeout'), setInterval: late('setInterval'), clearTimeout() {}, clearInterval() {}});
    const fn = {};
    for (const n of job.nodes) {
      const sent = [], ctx = store({}), flow = store(flows[n.z] = flows[n.z] || {}), glob = store(all);
      ctx.flow = flow; ctx.global = glob;
      const warn = t => { if (warned.length < 20) warned.push(n.name + ': ' + String(t && t.message || t)); };
      const node = {id: n.id, name: n.name, status() {}, log() {}, debug() {}, trace() {}, warn, error: warn, send: m => { sent.push(m); }, done() {}};
      const red = {util: {cloneMessage: m => JSON.parse(JSON.stringify(m))}};
      let body;
      try { body = vm.compileFunction(n.func, ['msg', 'node', 'flow', 'global', 'context', 'env', 'RED'], {parsingContext: box, filename: n.name}); }
      catch (e) { throw new Error('node "' + n.name + '": ' + e.message); }
      fn[n.id] = msg => {
        let r;
        try { r = body(msg, node, flow, glob, ctx, {get: () => ''}, red); }
        catch (e) { throw new Error('node "' + n.name + '": ' + e.message); }
        return sent.splice(0).concat(r === undefined || r === null ? [] : [r]);
      };
    }
    const first = r => { const o = []; for (const x of r) { const a = Array.isArray(x) ? x[0] : x; if (Array.isArray(a)) o.push(...a); else if (a) o.push(a); } return o.filter(Boolean); };
    return {warned, flows, all, out, fn, first};
  }
  const m = make(), names = new Set();
  // which points does the logic ask for: one run on a store that notes every name and always answers
  const p = make(), asks = () => new Proxy({}, {get: (_t, k) => { if (typeof k !== 'string') return undefined; names.add(k); return {v: 1, tk: 1, t: now}; }, set: () => true});
  job.config.forEach(id => p.fn[id]({topic: '', payload: now}));
  for (const c of job.calc) { const z = job.nodes.find(n => n.id === c.id).z; p.flows[z].tags = asks(); if (p.all.rt && p.all.rt.tags) p.all.rt.tags = asks(); p.fn[c.id]({topic: '__tick__', payload: now}); }
  if (job.only_points) return {points: [...names]};
  job.config.forEach(id => m.fn[id]({topic: '', payload: now}));
  job.calc.forEach(c => c.gate.forEach(g => m.fn[g]({topic: '__ctl__', payload: 'on'})));
  const series = Object.keys(job.points).map(k => ({k, t: job.points[k].t, v: job.points[k].v, hold: job.points[k].hold, i: -1}));
  const found = [];
  for (let t = job.start; t <= job.end; t += job.tick) {
    now = Math.round(t * 1000);
    for (const s of series) {
      while (s.i + 1 < s.t.length && s.t[s.i + 1] <= t) s.i++;
      if (s.i >= 0 && t - s.t[s.i] <= s.hold) for (const c of job.calc) m.fn[c.id]({topic: s.k, payload: s.v[s.i]});
    }
    for (const c of job.calc) {
      let got = m.first(m.fn[c.id]({topic: '__tick__', payload: now}));
      for (const g of c.gate) { const passed = []; for (const x of got) passed.push(...m.first(m.fn[g](x))); got = passed; }
      for (const x of got) found.push([t, x.payload]);
    }
  }
  return {points: [...names], out: found, warnings: m.warned};
}
"""


class ReplayError(ValueError):
    pass


def _topic(n):
    return n.get("topic") or next((p.get("v") for p in n.get("props") or [] if p.get("p") == "topic"), "")


def parts_of(flow):
    """The nodes to run: {nodes, config: [id], calc: [{id, gate: [id]}], tick}. Found by the wiring, not by a name that could differ."""
    if not isinstance(flow, list) or not all(isinstance(n, dict) for n in flow):
        raise ReplayError("this is not a Node-RED flow export")
    functions = {n["id"]: n for n in flow if n.get("type") == "function" and not n.get("d")}
    ticks = [n for n in flow if n.get("type") == "inject" and _topic(n) == "__tick__" and not n.get("d")]
    calc = list(dict.fromkeys(w for n in ticks for port in n.get("wires") or [] for w in port if w in functions))
    if not calc:
        raise ReplayError("no CALC node found: the flow needs an inject node with topic __tick__ wired to it, as in the standard flow")
    config = [i for i, n in functions.items() if re.match(r"\s*CONFIG\b", n.get("name") or "", re.I)]
    if not config:
        raise ReplayError("no CONFIG node found (a function node whose name starts with CONFIG)")
    out = [{"id": i, "gate": [w for w in (functions[i].get("wires") or [[]])[0] if w in functions and re.match(r"\d*\s*(MQTT )?GATE\b", functions[w].get("name") or "", re.I)][:1]} for i in calc]
    used = dict.fromkeys(config + [i for c in out for i in [c["id"], *c["gate"]]])
    repeat = [float(n.get("repeat") or 0) for n in ticks]
    return {"nodes": [{"id": i, "z": functions[i].get("z", ""), "name": functions[i].get("name") or i, "func": functions[i].get("func", "")} for i in used], "config": config, "calc": out,
            "tick": next((r for r in repeat if r > 0), 1.0)}


def words_of(text):
    return frozenset(t for t in re.split(r"[^a-z0-9]+", text.lower()) if t)


def match_points(points, columns, given=None):
    """({point: column}, [points without a column]). The words of both names must be the same ('F1_M1_kW' and 'F1 kw_m1'); nothing else is taken for a match."""
    given, out, left = given or {}, {}, []
    for p in points:
        if p in given:
            if given[p] not in columns:
                raise ReplayError(f"the log has no column '{given[p]}'")
            out[p] = given[p]
            continue
        same = [c for c in columns if c == p] or [c for c in columns if words_of(c) == words_of(p)] or [c for c in columns if c.lower().endswith("_in") and words_of(c[:-3]) == words_of(p)]
        if len(same) == 1:
            out[p] = same[0]
        else:
            left.append(p)
    return out, left


def _node(job, node, stopped, popen, hidden):
    version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=15, **hidden).stdout.strip()
    number = tuple(int(x) for x in re.findall(r"\d+", version)[:2]) or (0, 0)
    if number < (20, 0):
        raise ReplayError(f"Node.js {version or 'of this laptop'} is too old, version 20 or newer is needed")
    lock = "--permission" if number >= (22, 13) else "--experimental-permission"
    p = popen([node, lock, "-e", RUNNER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", **hidden)
    got = {}

    def talk():
        got["out"], got["err"] = p.communicate(json.dumps(job))
    worker = threading.Thread(target=talk, daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(0.1)
        if stopped():
            p.kill()
            worker.join(5)
            raise ReplayError("stopped")
    try:
        answer = json.loads(got.get("out") or "")
    except ValueError:
        raise ReplayError("Node.js did not finish: " + ((got.get("err") or "").strip().splitlines() or ["no answer"])[-1][:200])
    if "error" in answer:
        raise ReplayError("the flow stopped: " + answer["error"])
    return answer


def points_of(flow, node, stopped=lambda: False, hidden=None, popen=subprocess.Popen):
    """The points the logic waits for. Runs CONFIG and CALC once, without a log."""
    if not node:
        raise ReplayError("Node.js is not installed on this laptop: Test lab > Node-RED installs it")
    job = parts_of(flow)
    job.update(start=0, end=0, points={}, only_points=True)
    return [p for p in _node(job, node, stopped, popen, hidden or {})["points"] if p not in ("toJSON", "then")]


def run(flow, signals, node, given=None, stopped=lambda: False, popen=subprocess.Popen, hidden=None):
    """flow: the exported nodes; signals: {column: Signal} of the log. -> Replay. ReplayError says in words what is missing."""
    hidden, t0 = hidden or {}, time.time()
    if not node:
        raise ReplayError("Node.js is not installed on this laptop: Test lab > Node-RED installs it")
    job = parts_of(flow)
    inputs = {n: s for n, s in signals.items() if s.t}
    if not inputs:
        raise ReplayError("the log has no readings")
    job.update(start=min(s.t[0] for s in inputs.values()), end=0, points={}, only_points=True)
    asked = [p for p in _node(job, node, stopped, popen, hidden)["points"] if p not in ("toJSON", "then")]
    points, left = match_points(asked, list(inputs), given)
    if left or not points:
        raise ReplayError("the flow reads " + ", ".join(asked or ["nothing"]) + ".\nNo column of the log found for: " + ", ".join(left) + "\nColumns: " + ", ".join(sorted(inputs)[:40])
                          + f"\nSay which is which at the end of the command, for example: {(left or ['POINT'])[0]}=\"COLUMN\"")
    used = [inputs[c] for c in points.values()]
    start, end = min(s.t[0] for s in used), max(s.t[-1] for s in used)
    if end - start > MAX_DAYS * 86400:
        raise ReplayError(f"the log covers {ld.length(end - start)}: at most {MAX_DAYS} days at once")
    job.update(start=start, end=end, only_points=False, points={p: {"t": inputs[c].t, "v": inputs[c].v, "hold": max(3 * inputs[c].step, 2 * job["tick"])} for p, c in points.items()})
    answer = _node(job, node, stopped, popen, hidden)
    out = {}
    for t, payload in answer["out"]:
        if isinstance(payload, dict):
            for name, x in ld.values_of(payload).items():
                v = ld.number(x)
                if v is not None:
                    s = out.setdefault(name, ld.Signal(name))
                    s.t.append(t)
                    s.v.append(v)
    for s in out.values():
        s.finish()
    if not out:
        raise ReplayError("the flow ran but would have sent nothing." + (" It said: " + "; ".join(answer["warnings"][:3]) if answer["warnings"] else ""))
    return Replay(out, points, used, start, end, time.time() - t0, list(dict.fromkeys(answer["warnings"])))


# --- against the logbook ---------------------------------------------------------------------------------------------------------
Compared = collections.namedtuple("Compared", "signal kind rows extra outside room score")      # kind: run (start and end) / done (an end). rows: [(Entry, start or None, end or None)]


def events_of(s):
    """(kind, [(start, end)]) of an output: 'run' while a state is on, 'done' for a count sent once per batch or a total that steps up; ('', []) for anything else."""
    if len(s.t) < 3 or min(s.v) == max(s.v):
        return "", []
    low = min(s.v)
    on = [i for i, v in enumerate(s.v) if v > low]
    if low == 0 and len(on) < len(s.v) / 20 and all(v == int(v) for v in s.v):
        spans = []
        for i in on:
            if spans and spans[-1][1] == i - 1:
                spans[-1][1] = i
            else:
                spans.append([i, i])
        if statistics.median(b - a for a, b in spans) <= 1:                                  # on for one message: a count, n batches at once count n times
            return "done", [(None, s.t[i]) for i in on for _ in range(min(20, int(s.v[i])))]
    if s.two_state():
        parts, since = [], None
        for i, v in enumerate(s.v):
            if v > low and since is None:
                since = s.t[i] if i else None
                if i == 0:
                    since = False                                                            # already on when the log begins: its start is not known
            elif v == low and since is not None:
                if since is not False:
                    parts.append((since, s.t[i]))
                since = None
        if since:
            parts.append((since, None))
        return ("run", parts) if parts else ("", [])
    steps = [(i, b - a) for i, (a, b) in enumerate(zip(s.v, s.v[1:]), 1) if b != a]
    if steps and len(steps) < len(s.v) / 20 and all(d == int(d) and 0 < d < 20 for _i, d in steps):
        return "done", [(None, s.t[i]) for i, d in steps for _ in range(int(d))]
    return "", []


def _covered(inputs, t):
    return all(s.nearest(t) is not None for s in inputs)


def compare(replay, entries):
    """[Compared] for every output that shows batches, the best first. Entries the log does not cover are counted apart, never called missed."""
    have = [e for e in entries if e.end and _covered(replay.inputs, e.start) and _covered(replay.inputs, e.end)]
    outside = len([e for e in entries if e.end]) - len(have)
    if len(have) < 2:
        return []
    have.sort(key=lambda e: e.start)
    out, silent = [], lb.silences(entries)
    for s in replay.signals.values():
        kind, events = events_of(s)
        if not events:
            continue
        mark = (lambda e: e.start) if kind == "run" else (lambda e: e.end)
        wanted = [mark(e) for e in have]
        gaps = [b - a for a, b in zip(wanted, wanted[1:]) if b > a]
        room = min(1800.0, statistics.median(gaps) / 3) if gaps else 1800.0
        at = [a if kind == "run" else b for a, b in events]
        got, used = lb.pair(wanted, at, room)
        early, late = (-room, -room) if kind == "run" else (room, room)                        # a batch whose page is not there ends where the next page begins: nothing to say about it
        first, last = have[0].start + early, have[-1].end + late
        skipped = [(e.start, e.end) for e in entries if e.end and e not in have]              # written in the book but not fully in the log
        extra = [events[i] for i, t in enumerate(at) if i not in used and first <= t <= last and not any(a + early <= t <= b + late for a, b in silent)
                 and not any(a - room <= t <= b + room for a, b in skipped)]
        rows = [(e, events[got[i]][0], events[got[i]][1]) if i in got else (e, None, None) for i, e in enumerate(have)]
        found = len(got)
        out.append(Compared(s.name, kind, rows, extra, outside, room, 2 * found / (len(have) + found + len(extra)) if found else 0.0))
    return sorted((c for c in out if c.score > 0.3), key=lambda c: (-round(c.score, 3), c.kind != "run"))


def difference(seconds):
    return f"{'+' if seconds >= 0 else '-'}{abs(seconds) / 60:.0f} min"


def summary(c):
    found = [r for r in c.rows if r[1] is not None or r[2] is not None]
    off = [(r[1] - r[0].start) if c.kind == "run" else (r[2] - r[0].end) for r in found]
    text = f"{c.signal}: {len(found)} of {len(c.rows)} found, {len(c.rows) - len(found)} missed, {len(c.extra)} extra."
    if off:
        text += f" {'Start' if c.kind == 'run' else 'Counted'} {difference(statistics.median(off))} from the logbook in the middle, furthest {difference(max(off, key=abs))}."
    return text


def table_rows(c, most=80):
    """[(logbook on, off, flow start, flow end, difference)] in time order; missed and extra ones are named."""
    rows = []
    for e, a, b in c.rows:
        t = a if c.kind == "run" else b
        note = "MISSED" if t is None else difference(t - (e.start if c.kind == "run" else e.end))
        rows.append((e.start, ld.clock(e.start), ld.clock(e.end), ld.clock(a) if a else "", ld.clock(b) if b else "", note))
    rows += [(a or b, "", "", ld.clock(a) if a else "", ld.clock(b) if b else "", "EXTRA") for a, b in c.extra]
    return [r[1:] for r in sorted(rows)][:most]
