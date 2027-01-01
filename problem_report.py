"""problem_report.py -- the text of Report a problem: what the person wrote, the screen, the diagnostics and what the last capture showed, with names and addresses hidden.
Pure functions. A capture itself is never put in: it holds addresses and values. Only its findings are."""
import re

import capture
import diagnostics


def scrub(text, names, hide=True):
    """Every known name (connections, tags, client, machine) becomes a neutral word, and IP / MAC addresses are hidden. The longest name goes first, so a name inside
    another one is not left half visible. names: {name: replacement}."""
    if not hide:
        return text
    for name in sorted((n for n in names if len(n.strip()) >= 2), key=len, reverse=True):
        text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", names[name], text, flags=re.I)
    text = re.sub(r"([A-Za-z]:\\Users\\)[^\\\s]+", r"\1user", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "e-mail", text)
    text = re.sub(r"(\w+://)[^\s:/,]+", r"\1host", text)                      # an address can also be a computer's name
    return diagnostics.hide_addresses(text)


def names_of(connections, answers=None):
    """{name: neutral word} for scrub."""
    out = {}
    for n, c in enumerate(connections, start=1):
        for t, tag in enumerate(c.tags, start=1):
            out.setdefault(tag["name"], f"tag{n}.{t}")
        out[c.name] = f"connection{n}"
    for key, value in (answers or {}).items():
        if re.search(r"client|customer|site|plant|machine_name|contact|engineer", key) and isinstance(value, str) and value.strip():
            out[value.strip()] = f"({key.replace('_', ' ')})"
    return out


def network_text(packets, local_ip, plc_ip=None):
    """What a capture showed, in words: findings, packet counts and the last decoded messages. Devices are called this PC, the PLC, device 1, 2 ..."""
    if not packets:
        return ""
    packets = list(packets)
    who = {local_ip: "this PC"}
    if plc_ip:
        who[plc_ip] = "the PLC"
    for p in packets:
        for ip in (p["src"], p["dst"]):
            who.setdefault(ip, f"device {len(who) - (1 if plc_ip else 0)}")
    lines = [f"Capture: {len(packets)} packets over {packets[-1]['ts'] - packets[0]['ts']:.0f} s"]
    lines += capture.analyze(packets, local_ip, plc_ip) if plc_ip else capture.tcp_health(packets)
    count = {}
    for p in packets:
        key = (who[p["src"]], who[p["dst"]], capture.label_for(p))
        count[key] = count.get(key, 0) + 1
    lines += [f"  {a} -> {b}  {label}: {n}" for (a, b, label), n in sorted(count.items(), key=lambda kv: -kv[1])[:15]]
    if plc_ip:
        t0 = packets[0]["ts"]
        lines.append("Last messages:")
        for p in [p for p in packets if plc_ip in (p["src"], p["dst"])][-30:]:
            lines.append(f"  {p['ts'] - t0:8.3f}  {who[p['src']]} -> {who[p['dst']]}  {capture.annotate(p)[0]} {capture.annotate(p)[1]}".rstrip())
    text = "\n".join(lines)
    for ip, name in who.items():
        text = text.replace(ip, name)
    return text


def build(what, screen, diagnostics_text, network="", console_text="", names=None, hide=True):
    parts = ["What went wrong: " + (what.strip() or "(nothing written)"), f"Screen: {screen}"]
    if network:
        parts += ["", "NETWORK", network]
    parts += ["", "DIAGNOSTICS", diagnostics_text]
    if console_text:
        parts += ["", "COMMAND LINE", console_text[-6000:]]
    return scrub("\n".join(parts), names or {}, hide)
