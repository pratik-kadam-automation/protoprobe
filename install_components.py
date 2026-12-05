"""install_components.py -- the optional parts the installer can fetch (Test lab: Node-RED, Grafana). The installer runs  ProtoProbe.exe --install-components nodered grafana
after copying the program, as the person who is installing (so the files land in THEIR lab folder, no administrator rights). It reuses the same checked download code as the
Test lab's "Set up for me" button (lab_setup: only nodejs.org, registry.npmjs.org and dl.grafana.com, SHA-256 verified), skips what is already there, writes a log next to the lab
folder and never stops the install: a part that fails is reported in the log and can be added later from the Test lab screen."""
import os
import sys
import time

import lab
import lab_setup
import workspace

KNOWN = ("nodered", "grafana")


def lab_base(env=None):
    return lab.lab_dir(workspace.default_path(env))


def present(name, base):
    if name == "nodered":
        return bool(lab_setup.lab_red_js(base))
    return bool(lab_setup.lab_grafana(base))


def install(names, base, say, setup=lab_setup):
    """-> {name: "ok" | "already there" | error text}. Unknown names are reported, not run."""
    out = {}
    for name in names:
        if name not in KNOWN:
            out[name] = "unknown component"
            continue
        if present(name, base):
            out[name] = "already there"
            continue
        say(f"--- {name} ---")
        try:
            (setup.setup_nodered if name == "nodered" else setup.setup_grafana)(base, say)
            out[name] = "ok"
        except setup.SetupError as exc:
            out[name] = str(exc)
        except Exception as exc:                                    # never let the installer step crash
            out[name] = f"Unexpected problem: {exc}"
        say(f"{name}: {out[name]}")
    return out


def main(argv, env=None, setup=lab_setup):
    """Exit code 0 when every part is there afterwards, 1 otherwise (the installer ignores it and carries on)."""
    base = lab_base(env)
    try:
        os.makedirs(base, exist_ok=True)
        log = open(os.path.join(base, "install-components.log"), "a", encoding="utf-8")
    except OSError:
        log = None

    def say(text):
        if log:
            log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
            log.flush()
    say("Installer components: " + " ".join(argv))
    result = install(list(argv), base, say, setup)
    if log:
        log.close()
    return 0 if all(v in ("ok", "already there") for v in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
