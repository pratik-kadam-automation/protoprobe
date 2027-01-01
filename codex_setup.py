"""codex_setup.py -- the Set up ChatGPT button: puts ProtoProbe's entry into the settings file of the ChatGPT desktop app, and leaves everything else in it as it was. No tkinter."""
import os
import re
import shutil
import time
import tomllib

ENTRY = re.compile(r"(?ms)^[ \t]*\[[ \t]*mcp_servers[ \t]*\.[ \t]*(?:protoprobe|\"protoprobe\"|'protoprobe')[ \t]*(?:\.[^\]\n]*)?\][^\n]*\n?(?:(?![ \t]*\[).*?(?:\n|\Z))*")


def config_path():
    return os.path.join(os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex"), "config.toml")


def _others(data):
    servers = {k: v for k, v in data.get("mcp_servers", {}).items() if k != "protoprobe"}
    return {**{k: v for k, v in data.items() if k != "mcp_servers"}, **({"mcp_servers": servers} if servers else {})}


def set_up(entry, path=""):
    """entry: the lines of connector.setup_text(kind="toml"). -> (done, what to tell the engineer). The old file is kept beside the new one."""
    path = path or config_path()
    if not os.path.isdir(os.path.dirname(path)):
        return False, "ChatGPT's settings folder is not on this laptop. Install the ChatGPT desktop app, start it once, sign in, and press the button again. ChatGPT in the browser cannot do this."
    try:
        with open(path, "rb") as f:
            old = f.read().decode("utf-8-sig")
    except FileNotFoundError:
        old = ""
    try:
        before, wanted = tomllib.loads(old), tomllib.loads(entry)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return False, f"ChatGPT's settings file has a mistake in it, so nothing was changed: {exc}. Use Other AI > ChatGPT desktop app to copy the lines yourself."
    own = wanted["mcp_servers"]["protoprobe"]
    if before.get("mcp_servers", {}).get("protoprobe") == own:
        return True, "ChatGPT is already set up on this laptop. Press Switch on here, then start a new chat in Work or Codex inside the ChatGPT app. Its plain Chat does not reach this laptop."
    end = "\r\n" if "\r\n" in old else "\n"
    rest = ENTRY.sub("", old.replace("\r\n", "\n")).rstrip("\n")
    new = (rest + "\n\n" if rest else "") + entry.strip() + "\n"
    try:
        after = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        after = {}
    if after.get("mcp_servers", {}).get("protoprobe") != own or _others(after) != _others(before):
        return False, "ChatGPT's settings file is written in a way this button does not know, so nothing was changed. Use Other AI > ChatGPT desktop app to copy the lines yourself."
    kept = ""
    if old:
        kept = path + time.strftime(".before-protoprobe %Y-%m-%d %H%M%S")
        shutil.copy2(path, kept)
    with open(path + ".new", "w", encoding="utf-8", newline="") as f:
        f.write(new.replace("\n", end))
    os.replace(path + ".new", path)
    return True, "ChatGPT is set up, needed once per laptop. Close ChatGPT completely and start it again, press Switch on here, then start a new chat in Work or Codex inside that app. Its plain Chat does not reach this laptop." + (f" The old settings are kept as {os.path.basename(kept)}." if kept else "")
