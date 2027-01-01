"""app_licence.py -- a copy runs for TRIAL_DAYS, then needs a licence file signed by the owner's private key (tools/licence_tool.py).

Off while licence_key.PUBLIC_KEY is empty. A licence is for ONE PC (its machine ID) and is checked offline. The clock never goes back (lease.Clock).
This stops ordinary use after the trial, not a determined person: the source is public, so the check can be edited out."""
import base64
import datetime
import hashlib
import json
import os
import platform
import shutil
import uuid

import lease
import licence_key

LICENCE_FILE = "licence.json"
FIRST_FILE = "licence-first.json"
WARN_DAYS = 3


def machine_id():
    raw = ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            raw = winreg.QueryValueEx(k, "MachineGuid")[0]
    except (ImportError, OSError):
        raw = "%x %s" % (uuid.getnode(), platform.node())
    h = hashlib.sha256(("protoprobe " + raw).encode("utf-8")).hexdigest()[:16].upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def second_marker():
    """A second copy of the first-run date outside the workspace folder, so deleting that folder does not restart the trial."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "pp-runtime", "first.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


REG_KEY, REG_NAME = r"Software\\ProtoProbe", "first"


class RegMarker:
    """A third copy of the first-run date, in the Windows registry (HKCU), so deleting the marker files does not restart the trial. Silent on any error or off Windows."""

    def read(self):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
                return float(winreg.QueryValueEx(k, REG_NAME)[0])
        except (ImportError, OSError, ValueError, TypeError):
            return None

    def write(self, first):
        try:
            import winreg
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
                winreg.SetValueEx(k, REG_NAME, 0, winreg.REG_SZ, repr(float(first)))
        except (ImportError, OSError):
            pass


def _first_run(paths, now, reg=None):
    """The earliest first-run date any marker remembers -- files and, when given, the registry; written back to every one that lacks it."""
    seen = []
    for p in paths:
        d = _read(p)
        if isinstance(d, dict) and isinstance(d.get("first"), (int, float)):
            seen.append(d["first"])
    if reg is not None:
        r = reg.read()
        if isinstance(r, (int, float)):
            seen.append(r)
    first = min(seen + [now])
    for p in paths:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"first": first}, f)
        except OSError:
            pass
    if reg is not None:
        reg.write(first)
    return first


def verify(container, public_key, this_machine, now):
    """-> (licence dict) if it is signed by the owner, for this PC and not ended. Raises ValueError in words."""
    try:
        data, sig = container["licence"], base64.b64decode(container["sig"])
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(sig, lease.canonical(data).encode("utf-8"))
    except ImportError:
        raise ValueError("The 'cryptography' package is needed to check a licence: python -m pip install cryptography")
    except Exception:
        raise ValueError("This licence file was not issued by the owner of ProtoProbe, or was changed.")
    if data.get("machine") != this_machine:
        raise ValueError("This licence is for another PC (%s)." % data.get("machine"))
    if data.get("expires") and now > _end(data["expires"]):
        raise ValueError("This licence ended on %s." % data["expires"])
    return data


def _end(day):
    return datetime.datetime.fromisoformat(day + "T23:59:59+00:00").timestamp()


class Licence:
    def __init__(self, folder, public_key=None, machine=None, markers=None, clock=None, reg="auto"):
        self.folder = folder
        self.key = licence_key.PUBLIC_KEY if public_key is None else public_key
        self.machine = machine or (machine_id() if self.key else "")
        self.markers = markers or [os.path.join(folder, FIRST_FILE), second_marker()]
        self.reg = RegMarker() if reg == "auto" else reg
        self.clock = clock or lease.Clock(os.path.join(folder, "licence-clock.json"), save_every_s=0)

    def status(self):
        """{ok, days_left (None: no end), message}."""
        if not self.key:
            return {"ok": True, "licensed": True, "admin": True, "days_left": None, "message": "No licence needed."}
        now, problem = self.clock.now(), ""
        container = _read(os.path.join(self.folder, LICENCE_FILE))
        if container is not None:
            try:
                data = verify(container, self.key, self.machine, now)
                end = data.get("expires")
                left = int((_end(end) - now) // 86400) + 1 if end else None
                return {"ok": True, "licensed": True, "admin": data.get("admin") is True, "days_left": left, "message": "Licensed to %s%s." % (data.get("name") or "this PC", " until " + end if end else "")}
            except ValueError as exc:
                problem = str(exc) + " "
        left = licence_key.TRIAL_DAYS - int((now - _first_run(self.markers, now, self.reg)) // 86400)
        if left > 0:
            return {"ok": True, "licensed": False, "admin": False, "days_left": left, "message": problem + "Trial: %d day(s) left." % left}
        return {"ok": False, "licensed": False, "admin": False, "days_left": 0, "message": problem + "The %d day trial has ended. Send your machine ID to the owner of ProtoProbe for a licence file." % licence_key.TRIAL_DAYS}

    def install(self, path):
        """Take a licence file the person chose. Raises ValueError in words and changes nothing if it is not good."""
        container = _read(path)
        if container is None:
            raise ValueError("That file cannot be read as a licence.")
        verify(container, self.key, self.machine, self.clock.now())
        os.makedirs(self.folder, exist_ok=True)
        shutil.copyfile(path, os.path.join(self.folder, LICENCE_FILE))
        return self.status()


def hide_from_capture(window):
    """Windows only: leave this window out of screenshots, recordings and screen sharing. -> True if Windows accepted it.
    A camera pointed at the screen still sees it, and native message and file boxes are not covered."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        hwnd = user32.GetAncestor(window.winfo_id(), 2)                       # the real top window around the Tk one
        return bool(user32.SetWindowDisplayAffinity(hwnd, 0x11) or user32.SetWindowDisplayAffinity(hwnd, 0x01))   # 0x01: black, on old Windows 10
    except (ImportError, AttributeError, OSError):
        return False


def block_capture(root):
    """Every window of the app, also the ones opened later."""
    def on_map(event):
        w = event.widget
        if hasattr(w, "winfo_toplevel") and w.winfo_toplevel() is w:
            hide_from_capture(w)
    root.bind_all("<Map>", on_map, add="+")
    hide_from_capture(root)


def _mark(root, lic):
    """The corner mark, kept right while the app stays open for days."""
    info = lic.status()
    if not info["licensed"]:
        root.show_evaluation("EVALUATION COPY: %d day(s) left" % max(0, info["days_left"]))
        root.after(10 * 60 * 1000, lambda: _mark(root, lic))


def gate(root, folder, licence=None):
    """At start: True to carry on. When the trial is over a window asks for the licence file; closing it returns False."""
    lic = licence or Licence(folder)
    info = lic.status()
    from tkinter import ttk, filedialog, messagebox
    import tkinter as tk
    if not info["admin"]:
        block_capture(root)
    if info["ok"]:
        if not info["licensed"]:
            _mark(root, lic)
        if info["days_left"] is not None and info["days_left"] <= WARN_DAYS:
            messagebox.showwarning("ProtoProbe licence", "%s\n\nMachine ID: %s" % (info["message"], lic.machine), parent=root)
        return True
    win, result = tk.Toplevel(root), {"ok": False}
    root.withdraw()
    win.title("ProtoProbe licence")
    ttk.Label(win, text=info["message"] + "\nYour connections and reports are still on this PC:\n" + folder, wraplength=460).pack(padx=16, pady=(16, 8))
    mid = ttk.Entry(win, width=26, justify="center")
    mid.insert(0, lic.machine)
    mid.configure(state="readonly")
    mid.pack(pady=4)

    def copy():
        root.clipboard_clear()
        root.clipboard_append(lic.machine)

    def load():
        path = filedialog.askopenfilename(parent=win, title="Licence file", filetypes=[("Licence", "*.json")])
        if not path:
            return
        try:
            lic.install(path)
        except (ValueError, OSError) as exc:
            messagebox.showerror("ProtoProbe licence", str(exc), parent=win)
            return
        result["ok"] = True
        win.destroy()                     # licensed now, so no evaluation mark

    bar = ttk.Frame(win)
    bar.pack(padx=16, pady=(8, 16))
    for text, command in (("Copy machine ID", copy), ("Load licence file...", load), ("Quit", win.destroy)):
        ttk.Button(bar, text=text, command=command).pack(side="left", padx=4)
    root.wait_window(win)
    if result["ok"]:
        root.deiconify()
    return result["ok"]
