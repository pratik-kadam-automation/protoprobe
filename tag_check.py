"""tag_check.py -- the tag check of step 3 (rules only, no screen): one row per tag with what the PLC read, what the HMI showed and whether that
proves the tag, plus the text that may be sent to the dashboard for an AI review and the notes that come back.

Only HMI readings can verify a tag (commissioning.judge, the same rule as the dashboard). An AI note is advice: it never changes a verdict or a tag.
Contract: /drop/v1/review/tags in the dashboard's DROP-API.md (its ADR-039); an older dashboard answers 404."""
import hashlib
import json

import commissioning as cm
import drop_client
import evidence

VERDICTS = {"confirmed": "Verified", "probable": "One check: needs a second, different value", "unverified": "Not verified"}
NOT_BUILT = "This dashboard cannot return tag notes yet: it needs an update. Nothing was stored there."


def rows(screen):
    """One dict per tag of the Commissioning screen, in its order. Reads nothing from the PLC: it uses the readings already recorded."""
    out, protocol = [], cm.derive(screen.answers or screen.collect_answers())["protocol"]
    for s in screen.signals:
        key = s["key"]
        row = {"signal": s["label"], "role": s["role"], "type": s["type"], "unit": s["unit"], "address": "", "datatype": "", "scale": 1,
               "pairs": [], "read": None, "hmi": None, "verdict": "unverified"}
        cand = screen.chosen.get(key)
        if cand is not None:
            ev = screen._evidence_for(s, cand)
            if s["kind"] == "bool":
                region, addr, bit = cand
                row["address"], row["datatype"] = cm.format_address(protocol, region, addr, "bool", bit), "bool"
            else:
                row["address"] = cm.format_address(protocol, cand.region, cand.addr, cand.datatype)
                row["datatype"], row["scale"] = cand.datatype, cand.scale
            if ev:
                row["read"], row["hmi"] = ev[-1]["read_value"], ev[-1]["hmi_value"]
                row["pairs"] = [{"hmi": e["hmi_value"], "read": e["read_value"], "phase": e["phase"]} for e in ev]
            row["verdict"] = cm.judge({"role": s["role"], "type": s["type"], "evidence": ev})
        out.append(row)
    for t in getattr(screen, "point_tags", []):          # OPC UA / BACnet points: no HMI readings behind them
        out.append({"signal": t["name"], "role": t.get("role", ""), "type": t.get("type", ""), "unit": t.get("unit", ""), "address": t["address"],
                    "datatype": t.get("datatype", ""), "scale": t.get("scale", 1), "pairs": [], "read": None, "hmi": None, "verdict": "unverified"})
    return out


def machine_ref(job_id):
    """Says which job a table belongs to without naming it, so the notes of one machine never land on another."""
    return hashlib.sha256(str(job_id).encode("utf-8")).hexdigest()[:12]


def payload(tag_rows, answers, ref=""):
    """(payload, alias_map). No addresses, no client or machine names: tags go as T001.. and the map stays on this PC."""
    keep = {f[0] for f in evidence.ANALYSIS_FIELDS} | {"hmi"}
    hide = hidden_names(answers)
    machine = {k: evidence.redact(v, hide) for k, v in answers.items() if k in keep and k not in evidence.NEVER_SEND and str(v).strip()}
    tags, alias_map = [], {}
    for i, r in enumerate(tag_rows, start=1):
        alias = f"T{i:03d}"
        alias_map[alias] = r["signal"]
        tags.append({"alias": alias, "signal": evidence.redact(r["signal"], hide), "role": r["role"], "type": r["type"], "unit": evidence.redact(r["unit"], hide),
                     "data_type": r["datatype"], "scale": r["scale"], "readings": r["pairs"], "verdict": r["verdict"]})
    return {"schema": 1, "kind": "protoprobe-tag-check", "ref": ref, "machine": machine, "tags": tags}, alias_map


def hidden_names(answers):
    return tuple(str(answers.get(k, "")).strip() for k in evidence.NEVER_SEND if len(str(answers.get(k, "")).strip()) >= 2)


def text_of(body):
    return json.dumps(body, indent=1, ensure_ascii=False)


def _pass(store, api_factory):
    """(api, "") with a usable pass, or (None, why). An enrolled laptop with no pass opens a visit of its own."""
    cfg = store.load()
    base = cfg["url"] or cfg["laptop_url"]
    if not base or not (cfg["token"] or cfg["laptop_secret"]):
        return None, "This laptop is not enrolled: open Site visit and press Enrol this laptop."
    if not cfg["token"]:
        token = api_factory(base, lambda: "").laptop_visit(cfg["laptop_secret"]).get("token")
        if not token:
            return None, "The dashboard gave no pass to this laptop."
        store.save(url=base, token=token)
    return api_factory(base, lambda: store.load()["token"]), ""


def test_connection(store, api_factory=drop_client.Api):
    """(ok, sentence): the drop box answers and takes this laptop's pass. Sends no tag."""
    try:
        api, why = _pass(store, api_factory)
        if api is None:
            return False, why
        api.ping()
        api.me()
    except drop_client.DropError as exc:
        return False, str(exc)
    return True, "Connected: the dashboard answers and accepts this laptop."


def send(store, body, api_factory=drop_client.Api):
    """(ok, sentence). A person on the dashboard still has to approve before any AI sees it."""
    try:
        api, why = _pass(store, api_factory)
        if api is None:
            return False, why
        api.send_tag_check(body)
    except drop_client.DropError as exc:
        return False, NOT_BUILT if exc.status == 404 else str(exc)
    return True, "Sent. Someone must approve it on the dashboard (Visits page). Press Get AI notes later."


STATES = {"none": "Nothing was sent for this machine yet.", "waiting": "Not approved on the dashboard yet.",
          "reviewed": "Checked on the dashboard, but the notes were not sent to this laptop yet."}


def fetch_notes(store, body, alias_map, api_factory=drop_client.Api):
    """({signal: note}, sentence). A note is matched by its signal name, not by T001: the tags may have changed since they were sent."""
    try:
        api, why = _pass(store, api_factory)
        if api is None:
            return {}, why
        r = api.tag_check_notes(body["ref"])
    except drop_client.DropError as exc:
        return {}, NOT_BUILT if exc.status == 404 else str(exc)
    if r.get("state") != "shared":
        return {}, STATES.get(r.get("state"), "No notes yet.")
    now = [t["signal"] for t in body["tags"]]
    signal_of = {t["signal"]: alias_map[t["alias"]] for t in body["tags"] if now.count(t["signal"]) == 1}
    notes, lost = {}, 0
    for n in (r.get("notes") or [])[:500]:
        if isinstance(n, dict) and n.get("signal") in signal_of:
            notes[signal_of[n["signal"]]] = " ".join(str(n.get("note") or "").split())[:400]
        else:
            lost += 1
    if not notes and not lost:
        return {}, "Checked: no remarks on these tags. Only HMI readings verify them."
    return notes, f"{len(notes)} note(s). They are advice only." + (f" {lost} did not match a tag here." if lost else "")
