"""find_plc_ui.py -- the network scanner on Network tools (Connections > Find my PLC opens it): find_plc.scan runs in a thread, the devices appear
in a list that can be searched, filtered, saved and kept as favourites, and "Add as connection" creates the connection that was suggested.
Results come back through a queue the panel polls (no Tk call from the thread)."""
import csv
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog

import find_plc
import prefs
import themes
from modbus_screen import COLOURS                  # the same row colours as the Modbus test

HEADINGS = (("status", "Status", 56), ("name", "Name", 130), ("ip", "IP", 105), ("vendor", "Manufacturer", 180), ("mac", "MAC address", 130),
            ("ports", "Open ports", 90), ("looks", "Comments", 280))


def usable(adapter):
    return not str(adapter.get("ip", "")).startswith(("169.254.", "127.")) and find_plc.prefix_of(adapter.get("ip"))


def open_tool(kind, ip, user="", platform=None, popen=subprocess.Popen, startfile=None):
    """Start a Windows tool on one device: ping, tracert, rdp, ssh or shares. Each only opens a session or a window for the person to work in.
    The address and the SSH user name are checked first, because they end up on a command line. ValueError says in words what is wrong."""
    if not (platform or sys.platform).startswith("win"):
        raise ValueError("This opens Windows tools, so it works on Windows only.")
    if find_plc.prefix_of(ip) is None:
        raise ValueError(f"'{ip}' is not an IP address.")
    if user and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\\-]*", user):
        raise ValueError("A user name can use letters, numbers, dot, dash, underscore and backslash.")
    if kind == "shares":
        (startfile or os.startfile)("\\\\" + ip)
    elif kind == "rdp":
        popen(["mstsc", f"/v:{ip}"])
    else:
        command = {"ping": ["ping", ip], "tracert": ["tracert", ip], "ssh": ["ssh", f"{user}@{ip}" if user else ip]}[kind]
        popen(["cmd", "/k"] + command, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


class ScannerPanel(ttk.Frame):
    def __init__(self, parent, app, adapters, scan_fn, add_fn, check_fn=find_plc.check_mitsubishi, vendor_fn=None, ports_fn=None):
        """adapters() -> [{name, ip, mask, kind}] of this PC; scan_fn(targets, progress, stop, pause, options) -> result dict;
        add_fn(name_hint, suggestion) -> the new name; check_fn(ip) -> an SLMP result or None; ports_fn(ip) opens the port scanner."""
        super().__init__(parent)
        self.app, self.scan_fn, self.add_fn, self.check_fn, self.vendor_fn = app, scan_fn, add_fn, check_fn, vendor_fn
        self._adapters_fn, self.ports_fn = adapters, ports_fn
        self.adapters = None
        self.q = queue.Queue()
        self.options = self._load_options()
        self.stop, self.paused = threading.Event(), threading.Event()
        self.scanning = False
        self.devices, self._shown, self._asked = [], {}, 0
        self.favourites = self._load_favourites()
        self.colours = self._load_colours()
        tools = ttk.Frame(self, padding=(8, 6))
        tools.pack(fill="x")
        self.go_btn = ttk.Button(tools, text="\u25b6  Scan", command=self.start, style="Accent.TButton", width=10)
        self.go_btn.pack(side="left")
        self.pause_btn = ttk.Button(tools, text="Pause", command=self.toggle_pause, state="disabled", width=8)
        self.pause_btn.pack(side="left", padx=(4, 0))
        self.stop_btn = ttk.Button(tools, text="\u25a0  Stop", command=self.stop_scan, state="disabled", width=8)
        self.stop_btn.pack(side="left", padx=(4, 12))
        self.add_btn = ttk.Button(tools, text="Add as connection", command=self.add, state="disabled")
        self.add_btn.pack(side="left")
        self.mitsu_btn = ttk.Button(tools, text="Check for Mitsubishi", command=self.check_mitsubishi, state="disabled")
        self.mitsu_btn.pack(side="left", padx=4)
        if self.vendor_fn:
            self.vendor_btn = ttk.Button(tools, text="Get vendor names", command=self.get_vendors)
            self.vendor_btn.pack(side="left")
        ttk.Button(tools, text="Options...", command=self.open_options).pack(side="right")
        ttk.Button(tools, text="Save list...", command=self.save_list).pack(side="right", padx=6)

        rng = ttk.Frame(self, padding=(8, 0, 8, 4))
        rng.pack(fill="x")
        ttk.Label(rng, text="Network adapter").pack(side="left")
        self.adapter = ttk.Combobox(rng, state="readonly", width=30, postcommand=lambda: self.load_adapters(again=True))
        self.adapter.pack(side="left", padx=(4, 10))
        self.adapter.bind("<<ComboboxSelected>>", lambda _e: self.adapter_chosen())
        ttk.Label(rng, text="IP range").pack(side="left")
        self.range = tk.StringVar()
        entry = ttk.Entry(rng, textvariable=self.range)
        entry.pack(side="left", fill="x", expand=True, padx=4)
        entry.bind("<Return>", lambda _e: self.start())

        row = ttk.Frame(self, padding=(8, 0, 8, 4))
        row.pack(fill="x")
        ttk.Label(row, text="Search").pack(side="left")
        self.search = tk.StringVar()
        ttk.Entry(row, textvariable=self.search, width=24).pack(side="left", padx=(4, 10))
        self.show_alive, self.show_arp, self.only_favourites = tk.BooleanVar(value=True), tk.BooleanVar(value=True), tk.BooleanVar(value=False)
        for text, var in (("Answers ping", self.show_alive), ("ARP only", self.show_arp), ("Favourites only", self.only_favourites)):
            ttk.Checkbutton(row, text=text, variable=var, command=self.redraw).pack(side="left", padx=(0, 10))
        ttk.Label(row, text="Ranges: x.x.x.1-100, x.x.x.200", foreground=themes.colour("muted")).pack(side="right")
        self.search.trace_add("write", lambda *_a: self.redraw())

        self.status = ttk.Label(self, text="Reads only: nothing is written to any device. Plug into the plant network (or join its Wi-Fi) first, then press Scan.",
                                wraplength=900, justify="left", foreground=themes.colour("muted"), padding=(8, 0))
        self.status.pack(fill="x")
        bar = ttk.Frame(self, padding=(8, 4))
        bar.pack(side="bottom", fill="x")                   # packed before the table, so a small window never pushes it off
        self.counts = ttk.Label(bar, text="")
        self.counts.pack(side="left")
        self.progress = ttk.Progressbar(bar, mode="determinate", length=220, maximum=100)
        self.progress.pack(side="right")
        self.detail = tk.Text(self, height=5, wrap="word", state="disabled")
        self.detail.pack(side="bottom", fill="x", padx=8)
        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True, padx=8, pady=(4, 4))
        self.tree = ttk.Treeview(mid, columns=[c for c, _t, _w in HEADINGS], show="headings", height=4, selectmode="browse")
        for c, t, w in HEADINGS:
            self.tree.heading(c, text=t, command=lambda col=c: self.sort_by(col))
            self.tree.column(c, width=w, minwidth=40, stretch=(c == "looks"), anchor="center" if c == "status" else "w")
        self.tree.tag_configure("proven", foreground=themes.colour("ok"))
        self.tree.tag_configure("plc", foreground=themes.colour("accent"))
        for name, value in COLOURS.items():
            self.tree.tag_configure(name, background=value, foreground="#000000")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_selected())
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Add as connection", command=self.add)
        self.menu.add_command(label="Copy IP address", command=lambda: self.copy("ip"))
        self.menu.add_command(label="Copy MAC address", command=lambda: self.copy("mac"))
        self.menu.add_command(label="Open in web browser (http)", command=self.open_web)
        self.menu.add_command(label="Open in web browser (https)", command=lambda: self.open_web("https"))
        for text, kind in (("Ping", "ping"), ("Trace route", "tracert"), ("Remote Desktop", "rdp"), ("SSH...", "ssh"), ("Open shared folders", "shares")):
            self.menu.add_command(label=text, command=lambda k=kind: self.run_tool(k))
        if ports_fn:
            self.menu.add_command(label="Scan its ports", command=self.scan_ports)
        self.menu.add_separator()
        colours = tk.Menu(self.menu, tearoff=0)
        for name, value in COLOURS.items():
            colours.add_command(label=name, background=value, foreground="#000000", command=lambda n=name: self.set_colour(n))
        self.menu.add_cascade(label="Colour", menu=colours)
        self.menu.add_command(label="Remove colour", command=lambda: self.set_colour(""))
        self.menu.add_command(label="Add to favourites", command=self.add_favourite)
        self.menu.add_command(label="Remove from favourites", command=self.remove_favourite)
        self.menu.add_command(label="Favourite note...", command=self.ask_note)
        self.tree.bind("<Button-3>", self.popup)
        self.tree.bind("<Button-2>", self.popup)
        self._sort = (None, False)
        self.bind("<Map>", lambda _e: self.load_adapters())
        self.after(150, self._poll)

    def destroy(self):
        self.stop.set()
        super().destroy()

    def _run(self, fn, tag):
        def work():
            try:
                self.q.put((tag, fn(), None))
            except Exception as exc:
                self.q.put((tag, None, exc))
        threading.Thread(target=work, daemon=True).start()

    # ---- which network ------------------------------------------------------------------------------------------------------------
    def load_adapters(self, again=False):
        """Ask the PC for its adapters (the first time, and each time the list is opened, so a cable plugged in later shows up). A range already typed
        or chosen is kept; an empty one is filled from the wired adapter, else Wi-Fi, else the first usable one."""
        if self.adapters is not None and not again:
            return
        i = self.adapter.current()
        chosen = self.adapters[i]["name"] if self.adapters and i >= 0 else None
        self.adapters = [a for a in self._adapters_fn() if usable(a)]
        self.adapter.configure(values=[f"{a['name']}  {a['ip']}" for a in self.adapters])
        if not self.adapters:
            self.status.configure(text="This PC has no usable network address yet: connect the cable or Wi-Fi, or type the range.")
            self.adapter.set("")
            return
        order = {"Ethernet": 0, "Wi-Fi": 1}
        same = [n for n, a in enumerate(self.adapters) if a["name"] == chosen]
        self.adapter.current(same[0] if same else min(range(len(self.adapters)), key=lambda n: order.get(self.adapters[n].get("kind"), 2)))
        if not self.range.get().strip():
            self.adapter_chosen()

    def adapter_chosen(self):
        i = self.adapter.current()
        if i >= 0:
            self.range.set(find_plc.prefix_of(self.adapters[i]["ip"]) + ".1-254")

    # ---- searching ----------------------------------------------------------------------------------------------------------------
    def start(self):
        if self.scanning:
            return
        try:
            targets = find_plc.parse_ranges(self.range.get())
        except ValueError as exc:
            self.status.configure(text=str(exc), foreground=themes.colour("fail"))
            return
        self.scanning, self._asked = True, len(targets)
        self.go_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="Pause")
        self.stop_btn.configure(state="normal")
        self.progress.configure(value=0)
        self.counts.configure(text="")
        self.devices = []
        self.only_favourites.set(False)
        self.redraw()
        self.set_detail("")
        self.stop.clear()
        self.paused.clear()
        self.status.configure(text="Starting...", foreground=themes.colour("muted"))
        opts = dict(self.options)
        self._run(lambda: self.scan_fn(targets, lambda t: self.q.put(("progress", t, None)), self.stop.is_set, self.paused.is_set, opts), "scanned")

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
            self.pause_btn.configure(text="Pause")
            self.status.configure(text="Going on...", foreground=themes.colour("muted"))
        else:
            self.paused.set()
            self.pause_btn.configure(text="Resume")
            self.status.configure(text="Paused. Press Resume to go on, or Stop.", foreground=themes.colour("warn"))

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                tag, value, exc = self.q.get_nowait()
                getattr(self, "_on_" + tag)(value, exc)
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def stop_scan(self):
        self.stop.set()
        self.paused.clear()
        self.status.configure(text="Stopping...", foreground=themes.colour("muted"))

    def _on_progress(self, text, exc):
        if self.paused.is_set():
            return
        self.status.configure(text=text, foreground=themes.colour("muted"))
        m = re.search(r"\((\d+) of (\d+)\)", text)
        if m:
            self.progress.configure(value=100.0 * int(m.group(1)) / max(1, int(m.group(2))))
        elif text.startswith("Step 1"):
            self.progress.configure(value=3)

    def _on_scanned(self, result, exc):
        self.scanning = False
        self.go_btn.configure(state="normal")
        self.pause_btn.configure(state="disabled", text="Pause")
        self.stop_btn.configure(state="disabled")
        self.progress.configure(value=100 if exc is None else 0)
        if exc is not None:
            self.status.configure(text=f"The search stopped: {exc}", foreground=themes.colour("fail"))
            return
        self.devices = result["devices"]
        self.redraw()
        found = sum(1 for d in self.devices if any(s["can_add"] for s in d["suggestions"]))
        alive = sum(1 for d in self.devices if d["status"] == "Answers ping")
        other = len(self.devices) - alive
        self.counts.configure(text=f"{alive} alive, {other} answered only in the ARP table, {max(0, self._asked - len(self.devices))} unknown")
        self.status.configure(text=(f"Done: {len(self.devices)} device(s) answered, {found} look like something ProtoProbe can read. Click one for details."
                                    if self.devices else "Nothing answered. Check the cable, that this PC is on the PLC's network (same first three numbers), "
                                                         "and that the range above is right.")
                              + (f" {result['skipped']} more were not looked at (only the first {find_plc.MAX_HOSTS} are checked)." if result["skipped"] else ""),
                              foreground=themes.colour("ok" if found else "warn"))

    # ---- the list -----------------------------------------------------------------------------------------------------------------
    def _rows(self):
        """The devices to show: the last search (or the favourites), then the search box and the two status filters."""
        if self.only_favourites.get():
            live = {d["ip"]: d for d in self.devices}
            rows = [live.get(f["ip"]) or {"ip": f["ip"], "name": f.get("name", ""), "mac": f.get("mac", ""), "vendor": f.get("vendor", ""),
                                          "status": "Not checked", "open_ports": [], "services": [], "slmp": None,
                                          "suggestions": find_plc.suggest(f["ip"], [])} for f in self.favourites]
        else:
            rows = [d for d in self.devices if (self.show_alive.get() if d["status"] == "Answers ping" else self.show_arp.get())]
        words = self.search.get().strip().lower()
        return [d for d in rows if not words or words in " ".join(str(v) for v in self._values(d)).lower()]

    def redraw(self):
        chosen = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self._shown = {}
        for d in self._rows():
            self._shown[d["ip"]] = d
            self.tree.insert("", "end", iid=d["ip"], values=self._values(d), tags=self._tags(d))
        col, rev = self._sort
        if col:
            self._order(col, rev)
        self._apply_zebra()
        if chosen and chosen[0] in self._shown:
            self.tree.selection_set(chosen[0])
        else:
            self.add_btn.configure(state="disabled")
            self.mitsu_btn.configure(state="disabled")

    def sort_by(self, col):
        last, rev = self._sort
        rev = (not rev) if last == col else False
        self._sort = (col, rev)
        self._order(col, rev)
        self._apply_zebra()

    def _order(self, col, rev):
        rows = [(self.tree.set(i, col).lower(), i) for i in self.tree.get_children()]
        if col == "ip":
            rows = [(tuple(int(x) if x.isdigit() else 0 for x in k.split(".")), i) for k, i in rows]
        rows.sort(reverse=rev)
        for pos, (_k, i) in enumerate(rows):
            self.tree.move(i, "", pos)

    def own_addresses(self):
        return {a["ip"] for a in self.adapters or []}

    def _values(self, d):
        dot = {"Answers ping": "\u25cf", "Not checked": "?"}.get(d["status"], "\u25cb")         # filled = answers ping, hollow = only in the ARP table
        ports = ", ".join(str(p) for p in d["open_ports"] + [x["port"] for x in d.get("services", [])]) or "-"
        note = next((f.get("note") for f in self.favourites if f["ip"] == d["ip"] and f.get("note")), "")
        comment = self._comment(d)
        if d["ip"] in self.own_addresses():                        # its open ports are this laptop's own software, not a PLC
            comment = "This PC" + ("   |   open ports here are software on this laptop" if d["open_ports"] else "")
        return (dot, d.get("name", ""), d["ip"], d["vendor"] or "", d["mac"] or "", ports, f"{note}   |   {comment}" if note else comment)

    @staticmethod
    def _comment(d):
        """The 'Comments' column: what it looks like, then the extra services found (with the web page title when asked for)."""
        text = d["suggestions"][0]["title"]
        extra = [x["label"] + (f' "{x["title"]}"' if x.get("title") else "") for x in d.get("services", [])]
        return text + ("   |   " + ", ".join(extra) if extra else "")

    def _tags(self, d):
        if self.colours.get(d["ip"]) in COLOURS:
            return (self.colours[d["ip"]],)
        if d["ip"] in self.own_addresses():
            return ()
        if d.get("slmp") or any(s["proven"] for s in d["suggestions"]):
            return ("proven",)
        return ("plc",) if any(s["can_add"] for s in d["suggestions"]) else ()

    def save_list(self, path=None):
        rows = [self.tree.item(i)["values"] for i in self.tree.get_children()]
        if not rows:
            self.status.configure(text="There is nothing in the list to save yet.", foreground=themes.colour("fail"))
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")], title="Save the device list")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                out = csv.writer(f)
                out.writerow([t for _c, t, _w in HEADINGS])
                for i in self.tree.get_children():
                    d = self._shown[i]
                    out.writerow([d["status"]] + list(self._values(d))[1:])
        except OSError as exc:
            self.status.configure(text=f"Could not save: {exc}", foreground=themes.colour("fail"))
            return
        self.status.configure(text=f"Saved {len(rows)} device(s).", foreground=themes.colour("ok"))

    # ---- row colours (kept on this PC with the favourites) ------------------------------------------------------------------------
    def _load_colours(self):
        path = getattr(self.app, "prefs_path", None)
        saved = prefs.load(path).get("scan_colours") if path else None
        return {str(k): v for k, v in saved.items() if v in COLOURS} if isinstance(saved, dict) else {}

    def set_colour(self, colour):
        """colour: a name in COLOURS, or "" to remove it."""
        d = self.selected()
        if not d:
            return
        if colour:
            self.colours[d["ip"]] = colour
        else:
            self.colours.pop(d["ip"], None)
        path = getattr(self.app, "prefs_path", None)
        if path:
            data = prefs.load(path)
            data["scan_colours"] = self.colours
            prefs.save(path, data)
        self.redraw()
        self.tree.selection_remove(*self.tree.selection())         # or the selection colour would hide the new one

    # ---- favourites (kept on this PC, in the preferences file) --------------------------------------------------------------------
    def _load_favourites(self):
        path = getattr(self.app, "prefs_path", None)
        saved = prefs.load(path).get("scan_favourites") if path else None
        return [f for f in saved if isinstance(f, dict) and f.get("ip")] if isinstance(saved, list) else []

    def _save_favourites(self):
        path = getattr(self.app, "prefs_path", None)
        if path:
            data = prefs.load(path)
            data["scan_favourites"] = self.favourites
            prefs.save(path, data)

    def add_favourite(self):
        d = self.selected()
        if d and not any(f["ip"] == d["ip"] for f in self.favourites):
            self.favourites.append({"ip": d["ip"], "name": d.get("name", ""), "mac": d["mac"], "vendor": d["vendor"], "note": ""})
            self._save_favourites()
            self.status.configure(text=f"{d['ip']} is now a favourite.", foreground=themes.colour("ok"))

    def remove_favourite(self):
        d = self.selected()
        if d:
            self.favourites = [f for f in self.favourites if f["ip"] != d["ip"]]
            self._save_favourites()
            self.redraw()

    def set_note(self, ip, text):
        for f in self.favourites:
            if f["ip"] == ip:
                f["note"] = text.strip()
                self._save_favourites()
                self.redraw()

    def ask_note(self):
        d = self.selected()
        if not d:
            return
        self.add_favourite()                                      # a note belongs to a favourite
        old = next(f.get("note", "") for f in self.favourites if f["ip"] == d["ip"])
        text = simpledialog.askstring("Note", f"Note for {d['ip']}:", initialvalue=old, parent=self)
        if text is not None:
            self.set_note(d["ip"], text)

    def scan_ports(self):
        d = self.selected()
        if d and self.ports_fn:
            self.ports_fn(d["ip"])

    # ---- options (like a scanner's Options window: speed, what else to look for, small conveniences) ----------------------------------------
    def _load_options(self):
        saved = {}
        path = getattr(self.app, "prefs_path", None)
        if path:
            saved = prefs.load(path).get("find_options") or {}
        out = dict(find_plc.DEFAULT_OPTIONS)
        for k, default in find_plc.DEFAULT_OPTIONS.items():
            if isinstance(saved.get(k), type(default)):
                out[k] = saved[k]
        out["speed"] = min(5, max(1, int(out["speed"])))
        out["services"] = [k for k in out["services"] if k in {key for key, _p, _l in find_plc.EXTRA_SERVICES}]
        self.zebra = bool(saved.get("zebra", False)) if isinstance(saved, dict) else False
        return out

    def _save_options(self):
        path = getattr(self.app, "prefs_path", None)
        if path:
            data = prefs.load(path)
            data["find_options"] = dict(self.options, zebra=self.zebra)
            prefs.save(path, data)

    def open_options(self):
        win = tk.Toplevel(self)
        win.title("Options")
        win.transient(self)
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        o = self.options
        perf = ttk.Frame(nb, padding=12)
        nb.add(perf, text="Performance")
        accurate = tk.BooleanVar(value=o["accurate"])
        ttk.Checkbutton(perf, text="High-accuracy scanning (lower speed): ask a silent address a second time", variable=accurate).pack(anchor="w")
        ttk.Label(perf, text="Scanning speed").pack(anchor="w", pady=(12, 0))
        speed = tk.IntVar(value=o["speed"])
        pos = tk.DoubleVar(value=float(o["speed"]))
        ttk.Scale(perf, from_=1, to=5, orient="horizontal", length=320, variable=pos, command=lambda v: speed.set(round(float(v)))).pack(anchor="w")
        ttk.Label(perf, text="left: slow, low load on the network    right: fast, more load (fine on a quiet plant LAN, slower is kinder to old devices)",
                  foreground=themes.colour("muted"), wraplength=380, justify="left").pack(anchor="w")
        res = ttk.Frame(nb, padding=12)
        nb.add(res, text="Resources")
        ttk.Label(res, text="Also look for these on every device found (read only: only a connect, nothing is sent except the page request for a title):").pack(anchor="w")
        svc = {}
        for key, port, label in find_plc.EXTRA_SERVICES:
            svc[key] = tk.BooleanVar(value=key in o["services"])
            ttk.Checkbutton(res, text=f"{label} (port {port})", variable=svc[key]).pack(anchor="w")
        titles = tk.BooleanVar(value=o["web_titles"])
        ttk.Checkbutton(res, text="Read the page title of a web port (many gateways and HMIs name themselves there)", variable=titles).pack(anchor="w", pady=(6, 0))
        ttk.Label(res, text="Other TCP ports (for example 8080, 9000-9002):").pack(anchor="w", pady=(8, 0))
        custom = tk.StringVar(value=o["custom_ports"])
        ttk.Entry(res, textvariable=custom, width=30).pack(anchor="w")
        misc = ttk.Frame(nb, padding=12)
        nb.add(misc, text="Misc")
        zebra = tk.BooleanVar(value=self.zebra)
        ttk.Checkbutton(misc, text="Alternate background color in the table", variable=zebra).pack(anchor="w")
        ttk.Label(misc, text="Right-click a device for: add as connection, copy, web page, ping, remote tools, its ports, favourites.", foreground=themes.colour("muted")).pack(anchor="w", pady=8)

        def ok():
            self.options = {"speed": int(speed.get()), "accurate": bool(accurate.get()), "services": [k for k, v in svc.items() if v.get()],
                            "custom_ports": custom.get().strip(), "web_titles": bool(titles.get())}
            self.zebra = bool(zebra.get())
            self._apply_zebra()
            self._save_options()
            win.destroy()
        row = ttk.Frame(win)
        row.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(row, text="OK", command=ok, style="Accent.TButton").pack(side="right", padx=6)
        self.options_window = win
        return win

    def _apply_zebra(self):
        for i, iid in enumerate(self.tree.get_children()):
            tags = [t for t in self.tree.item(iid, "tags") if t != "alt"]
            if self.zebra and i % 2:
                tags.append("alt")
            self.tree.item(iid, tags=tags)
        self.tree.tag_configure("alt", background=themes.get()["panel"])

    # ---- right-click ------------------------------------------------------------------------------------------------------------
    def popup(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        self.show_selected()
        self.menu.tk_popup(event.x_root, event.y_root)

    def copy(self, what):
        d = self.selected()
        if d and d.get(what):
            self.clipboard_clear()
            self.clipboard_append(d[what])
            self.status.configure(text=f"Copied {d[what]}.", foreground=themes.colour("ok"))

    def open_web(self, scheme="http"):
        d = self.selected()
        if d:
            import webbrowser
            webbrowser.open(f"{scheme}://{d['ip']}/")

    def run_tool(self, kind):
        d = self.selected()
        if not d:
            return
        user = ""
        if kind == "ssh":
            user = simpledialog.askstring("SSH", f"User name on {d['ip']} (empty: your Windows user name):", parent=self)
            if user is None:
                return
        try:
            open_tool(kind, d["ip"], user.strip())
        except (OSError, ValueError) as exc:
            self.status.configure(text=f"Could not open it: {exc}", foreground=themes.colour("fail"))
            return
        self.status.configure(text=f"Opened for {d['ip']}.", foreground=themes.colour("ok"))

    def get_vendors(self):
        self.vendor_btn.configure(state="disabled")
        self.status.configure(text="Downloading the IEEE vendor list (one file, nothing about this PC is sent)...", foreground=themes.colour("muted"))
        self._run(self.vendor_fn, "vendors")

    def _on_vendors(self, value, exc):
        self.vendor_btn.configure(state="normal")
        if exc is not None or not value or value[1]:
            self.status.configure(text=(str(exc) if exc else value[1]) or "No answer.", foreground=themes.colour("fail"))
            return
        self.status.configure(text=f"Vendor list saved ({value[0]} entries). Press Scan again to see the manufacturer names.", foreground=themes.colour("ok"))

    def selected(self):
        sel = self.tree.selection()
        return self._shown.get(sel[0]) if sel else None

    def set_detail(self, text):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def show_selected(self):
        d = self.selected()
        if not d:
            return
        lines = [f"{d['ip']}   {d['mac'] or '(no MAC known)'}   {d['vendor'] or ''}".rstrip(), ""]
        for s in d["suggestions"]:
            lines.append(("* " if s["can_add"] else "- ") + s["title"] + (" -- proven by an answer" if s["proven"] else ""))
            lines.append("    " + s["why"])
        for x in d.get("services", []):
            lines.append(f"+ {x['label']} (port {x['port']} is open)" + (f': page title "{x["title"]}"' if x.get("title") else ""))
        if d["ip"] in self.own_addresses():
            lines = [f"{d['ip']}   This PC", "", "Open ports here are software running on this laptop, not a PLC."]
        lines += ["", "An open port is a hint, not proof. After adding, use Read a Value on the connection to prove it."]
        self.set_detail("\n".join(lines))
        mine = d["ip"] in self.own_addresses()
        self.add_btn.configure(state="normal" if not mine and any(s["can_add"] for s in d["suggestions"]) else "disabled")
        self.mitsu_btn.configure(state="normal" if not d["slmp"] else "disabled")

    def add(self):
        d = self.selected()
        s = next((s for s in (d or {}).get("suggestions", []) if s["can_add"]), None)
        if not s or d["ip"] in self.own_addresses():
            return
        name = self.add_fn(d["ip"], s)
        self.status.configure(text=f"Added the connection {name}. Next: Connections > Read a Value (type one address, for example MW10 or D100).",
                              foreground=themes.colour("ok"))

    def check_mitsubishi(self):
        d = self.selected()
        if not d:
            return
        self.mitsu_btn.configure(state="disabled")
        self.status.configure(text=f"Asking {d['ip']} for one Mitsubishi value (read only)...", foreground=themes.colour("muted"))
        self._run(lambda: (d, self.check_fn(d["ip"])), "mitsubishi")

    def _on_mitsubishi(self, value, exc):
        if exc is not None:
            self.status.configure(text=f"The check failed: {exc}", foreground=themes.colour("fail"))
            return
        d, slmp = value
        if not slmp:
            self.status.configure(text=f"{d['ip']} did not answer Mitsubishi SLMP on UDP or TCP ports 5000 to 5010, 1025, 1388 or 4999. If it is a Mitsubishi PLC, "
                                       "write the Open settings to it and power-cycle it (see Help).", foreground=themes.colour("warn"))
            self.mitsu_btn.configure(state="normal")
            return
        d["slmp"] = slmp
        d["suggestions"] = find_plc.suggest(d["ip"], d["open_ports"], slmp, "")
        self.tree.item(d["ip"], values=self._values(d), tags=self._tags(d))
        self.show_selected()
        self.status.configure(text="It answered. Click Add as connection.", foreground=themes.colour("ok"))
