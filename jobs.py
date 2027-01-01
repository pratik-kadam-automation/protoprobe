"""jobs.py -- the saved jobs of the Home page: one per machine being commissioned, with everything needed to carry on where it stopped.

One JSON file next to the workspace (home-jobs.json). It holds client and machine names and PLC readings, so it stays on this PC.
A plain App() with no workspace (tests) reads and writes nothing."""
import json
import os
import time

import commissioning as cm

FILE = "home-jobs.json"
VERSION = 1


def path_for(workspace_file):
    return os.path.join(os.path.dirname(workspace_file) or ".", FILE) if workspace_file else None


def load(path):
    """The saved jobs, newest first. A missing or damaged file reads as none."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            jobs = json.load(f).get("jobs", [])
        return sorted((j for j in jobs if isinstance(j, dict) and j.get("id")), key=lambda j: -j.get("updated", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def _write(path, jobs):
    """"" if written, else why. A file that exists but cannot be read is set aside first, never overwritten."""
    try:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    json.load(f)
            except ValueError:
                os.replace(path, path + ".damaged-" + time.strftime("%Y%m%d-%H%M%S"))
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "jobs": jobs}, f)
        os.replace(tmp, path)
    except OSError as exc:
        return str(exc)
    return ""


def upsert(path, job):
    """Save one job. Its time moves only when something in it changed."""
    jobs = load(path)
    old = next((j for j in jobs if j["id"] == job["id"]), None)
    same = old is not None and {k: v for k, v in old.items() if k != "updated"} == json.loads(json.dumps({k: v for k, v in job.items() if k != "updated"}))
    if same:
        return ""
    return _write(path, [job] + [j for j in jobs if j["id"] != job["id"]])


def remove(path, job_id):
    return _write(path, [j for j in load(path) if j["id"] != job_id])


# ---- the readings, to and from JSON ------------------------------------------------------------------------------------------
def pack_readings(regions, moments, chosen):
    """Regions, readings and the chosen addresses of the Tags step as plain data."""
    out_chosen = {}
    for key, c in chosen.items():
        if isinstance(c, tuple):                                   # an on/off signal: (region, address, bit)
            out_chosen[key] = {"bit": True, "region": c[0].name, "addr": c[1], "n": c[2]}
        else:
            out_chosen[key] = {"region": c.region.name, "addr": c.addr, "datatype": c.datatype, "order": c.byte_order, "scale": c.scale,
                               "matches": c.matches, "total": c.total, "values": c.values, "key": c.signal_key}
    return {"regions": [{"name": r.name, "area": r.area, "start": r.start, "end": r.end, "step": r.step, "bit_area": r.bit_area, "db": r.db, "enabled": r.enabled, **({"xy": r.xy} if r.xy else {})}
                        for r in regions],
            "moments": [{"at": m.at, "hmi": m.hmi, "memory": m.memory, "phase": m.phase} for m in moments],
            "chosen": out_chosen}


def unpack_readings(data):
    """(regions, moments, chosen). JSON turns register addresses into text: they come back as numbers."""
    regions = [cm.Region(**r) for r in data.get("regions", [])]
    by_name = {r.name: r for r in regions}
    moments = [cm.Moment(m["at"], {k: tuple(v) for k, v in m["hmi"].items()},
                         {name: {int(a): w for a, w in words.items()} for name, words in m["memory"].items()}, m["phase"])
               for m in data.get("moments", [])]
    chosen = {}
    for key, c in data.get("chosen", {}).items():
        region = by_name.get(c["region"])
        if region is None:
            continue
        if c.get("bit"):
            chosen[key] = (region, c["addr"], c["n"])
        else:
            chosen[key] = cm.Candidate(c["key"], region, c["addr"], c["datatype"], c["order"], c["scale"], c["matches"], c["total"], c["values"])
    return regions, moments, chosen
