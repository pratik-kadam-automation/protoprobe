"""wizard_path.py -- the commissioning path from the first connection to the finished Node-RED flow, in order, worked out from what the person has really done.
Pure logic (the screen is workflow_screen.py). Nothing is ticked for the engineer: a step is done only when the app state shows it. The last step is a pointer, never ticked."""

STEPS = [
    ("connect", "1. Prove the connection", "Add the PLC and read one value in the Read a Value window. Green means the PLC answered.",
     "Open Read a Value", "reads_ok"),
    ("fetch", "2. Fetch all the live values", "Add or scan the tags, press Start All and watch the values on Live values. Check a few against the machine's screen.",
     "Open Live values", "values_flowing"),
    ("map", "3. Choose what goes into the JSON", "Select the rows you want and press Include in output JSON, with the name to show. Test the JSON here first; later paste the names-only template into the M300's own report page.",
     "Open Live values", "mapped"),
    ("roles", "4. What does the flow need to know?", "Say which tags are the run status (on / off) and the product count (adds up). The flow uses them for running time, start / stop and parts made. Suggest from names, then correct.",
     "Open Node-RED flow", "roles_set"),
    ("flow", "5. Get the Node-RED flow", "Ask the dashboard for the nodes or the full flow: tags, raw log files for later analysis, and a queue that holds data while the internet is down. Copy it, or try it in the Test lab first.",
     "Open Node-RED flow", "flow_ready"),
    ("later", "6. Later: raw samples and analysis", "Come back after a few days: collect the raw log files, then use the Evidence screen to prepare OEE, downtime and predictive candidates for the dashboard's AI review.",
     "Open Evidence", None),
]

ROLE_KINDS = ("state (on / off)", "counter (adds up)")


def state_of(app):
    """The facts the steps are judged by, read from the running app (no side effects)."""
    import output_json
    import protoprobe
    conns = list(app.connections.values())
    tags = [t for c in conns for t in c.tags]
    nr = app.screens.get("nodered")
    return {
        "has_connection": bool(conns),
        "reads_ok": bool(protoprobe.READS_OK["seen"]),
        "tags": len(tags),
        "polling": any(c.thread is not None and c.thread.is_alive() for c in conns),
        "values_flowing": any(bool(c.latest_values) for c in conns),
        "mapped": len(output_json.ticked(app.connections)),
        "roles_set": any(t.get("flow_kind") in ROLE_KINDS for t in tags),
        "flow_ready": bool(getattr(nr, "result", None)),
    }


def steps_status(state):
    """-> [(key, title, text, button, done, detail)] and the index of the first step not done (None when 1-5 are done)."""
    rows, first_open = [], None
    for i, (key, title, text, button, flag) in enumerate(STEPS):
        done = bool(flag and state.get(flag))
        if flag and not done and first_open is None:
            first_open = i
        rows.append((key, title, text, button, done, detail(key, state)))
    return rows, first_open


def detail(key, s):
    if key == "connect":
        return "A value was read." if s["reads_ok"] else ("A connection is added: now read one value." if s["has_connection"] else "No connection yet.")
    if key == "fetch":
        if s["values_flowing"]:
            return f"{s['tags']} tag(s), values are arriving."
        return f"{s['tags']} tag(s); press Start All." if s["tags"] else "No tags yet."
    if key == "map":
        return f"{s['mapped']} tag(s) chosen for the JSON." if s["mapped"] else "None chosen yet."
    if key == "roles":
        return "Run status / product count set." if s["roles_set"] else "Not set yet (the flow treats every tag as a plain measurement)."
    if key == "flow":
        return "The flow is ready to copy." if s["flow_ready"] else "Not built yet."
    return "Not ticked automatically."
