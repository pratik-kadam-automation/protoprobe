"""find_plc_ui.py -- the "Find my PLC" window: one button runs the search (find_plc.scan) in a thread, the devices appear in a list, and a click on
"Add as connection" creates the connection that was suggested. Results come back through a queue the window polls (no Tk call from the thread)."""
import queue
import re
import threading
import tkinter as tk
from tkinter import ttk, messagebox

import find_plc
import prefs
import themes


class FindPlcWindow(tk.Toplevel):
    def __init__(self, app, adapters, scan_fn, add_fn, check_fn=find_plc.check_mitsubishi, vendor_fn=None):
        """adapters: [(ip, mask)] of this PC; scan_fn(prefix, start, end, progress, stop) -> result dict; add_fn(name_hint, suggestion) -> the new name;
        check_fn(ip) -> an SLMP result or None."""
        super().__init__(app)
        self.app, self.scan_fn, self.add_fn, self.check_fn, self.vendor_fn = app, scan_fn, add_fn, check_fn, vendor_fn
        self.q = queue.Queue()
        self.options = self._load_options()
        self.stop = threading.Event()
        self.devices = []
        self.title("Find my PLC")
        self.geometry("980x620")
        self.minsize(760, 480)
        self.transient(app)
        # Layout after a classic network scanner: one toolbar, the range on one row, a dense table, a detail pane, a status bar with counts and a progress bar.
        first = next((find_plc.prefix_of(ip) for ip, _mask in adapters if find_plc.prefix_of(ip) and not ip.startswith(("169.254.", "127."))), "")
        self.prefix = tk.StringVar(value=first)
        tools = ttk.Frame(self, padding=(8, 6))
        tools.pack(fill="x")
        self.go_btn = ttk.Button(tools, text="\u25b6  Scan", command=self.start, style="Accent.TButton", width=10)
        self.go_btn.pack(side="left")
        self.stop_btn = ttk.Button(tools, text="\u25a0  Stop", command=self.stop_scan, state="disabled", width=8)
        self.stop_btn.pack(side="left", padx=(4, 12))
        self.add_btn = ttk.Button(tools, text="Add as connection", command=self.add, state="disabled")
        self.add_btn.pack(side="left")
        self.mitsu_btn = ttk.Button(tools, text="Check for Mitsubishi", command=self.check_mitsubishi, state="disabled")
        self.mitsu_btn.pack(side="left", padx=4)
        if self.vendor_fn:
            self.vendor_btn = ttk.Button(tools, text="Get vendor names", command=self.get_vendors)
            self.vendor_btn.pack(side="left")
        ttk.Button(tools, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(tools, text="Options...", command=self.open_options).pack(side="right", padx=6)
        rng = ttk.Frame(self, padding=(8, 0, 8, 6))
        rng.pack(fill="x")
        ttk.Label(rng, text="IP range:").pack(side="left")
        ttk.Entry(rng, textvariable=self.prefix, width=14).pack(side="left", padx=4)
        ttk.Label(rng, text=".1 - .254").pack(side="left")
        ttk.Label(rng, text="   the first three numbers of this network, for example 192.168.1", foreground=themes.colour("muted")).pack(side="left")
        self.status = ttk.Label(self, text="", wraplength=900, justify="left", foreground=themes.colour("muted"), padding=(8, 0))
        self.status.pack(fill="x")
        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True, padx=8, pady=(4, 4))
        cols = ("status", "name", "ip", "vendor", "mac", "ports", "looks")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", height=9, selectmode="browse")
        for c, t, w in (("status", "Status", 62), ("name", "Name", 130), ("ip", "IP", 105), ("vendor", "Manufacturer", 190), ("mac", "MAC address", 140),
                        ("ports", "Open ports", 90), ("looks", "Comments", 300)):
            self.tree.heading(c, text=t, command=lambda col=c: self.sort_by(col))
            self.tree.column(c, width=w, stretch=(c == "looks"), anchor="center" if c == "status" else "w")
        self.tree.tag_configure("proven", foreground=themes.colour("ok"))
        self.tree.tag_configure("plc", foreground=themes.colour("accent"))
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
        self.tree.bind("<Button-3>", self.popup)
        self.tree.bind("<Button-2>", self.popup)
        self.detail = tk.Text(self, height=7, wrap="word", state="disabled")
        self.detail.pack(fill="x", padx=8)
        bar = ttk.Frame(self, padding=(8, 4))
        bar.pack(fill="x")
        self.counts = ttk.Label(bar, text="")
        self.counts.pack(side="left")
        self.progress = ttk.Progressbar(bar, mode="determinate", length=220, maximum=100)
        self.progress.pack(side="right")
        self.status.configure(text="Reads only: nothing is written to any device. Plug into the plant network (or join its Wi-Fi) first, then press Scan." if first
                              else "This PC has no usable network address yet: connect the cable or Wi-Fi, or type the first three numbers.")
        self._sort = (None, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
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

    def start(self):
        prefix = find_plc.prefix_of(self.prefix.get().strip() + ".1")
        if not prefix:
            self.status.configure(text="Type the first three numbers of the network, for example the first three numbers of this PC's address.", foreground=themes.colour("fail"))
            return
        self.go_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress.configure(value=0)
        self.counts.configure(text="")
        self.tree.delete(*self.tree.get_children())
        self.set_detail("")
        self.stop.clear()
        self.status.configure(text="Starting...", foreground=themes.colour("muted"))
        opts = dict(self.options)
        self._run(lambda: self.scan_fn(prefix, 1, 254, lambda t: self.q.put(("progress", t, None)), self.stop.is_set, options=opts), "scanned")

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
        self.status.configure(text="Stopping...", foreground=themes.colour("muted"))

    def sort_by(self, col):
        last, rev = self._sort
        rev = (not rev) if last == col else False
        self._sort = (col, rev)
        rows = [(self.tree.set(i, col).lower(), i) for i in self.tree.get_children()]
        if col == "ip":
            rows = [(tuple(int(x) if x.isdigit() else 0 for x in k.split(".")), i) for k, i in rows]
        rows.sort(reverse=rev)
        for pos, (_k, i) in enumerate(rows):
            self.tree.move(i, "", pos)

    def _on_progress(self, text, exc):
        self.status.configure(text=text, foreground=themes.colour("muted"))
        m = re.search(r"\((\d+) of (\d+)\)", text)
        if m:
            self.progress.configure(value=100.0 * int(m.group(1)) / max(1, int(m.group(2))))
        elif text.startswith("Step 1"):
            self.progress.configure(value=3)

    def _on_scanned(self, result, exc):
        self.go_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.progress.configure(value=100 if exc is None else 0)
        if exc is not None:
            self.status.configure(text=f"The search stopped: {exc}", foreground=themes.colour("fail"))
            return
        self.devices = result["devices"]
        for i, d in enumerate(self.devices):
            top = d["suggestions"][0]
            self.tree.insert("", "end", iid=str(i), values=self._values(d), tags=self._tags(d))
        self._apply_zebra()
        found = sum(1 for d in self.devices if any(s["can_add"] for s in d["suggestions"]))
        alive = sum(1 for d in self.devices if d["status"] == "Answers ping")
        other = len(self.devices) - alive
        self.counts.configure(text=f"{alive} alive, {other} answered only in the ARP table, {max(0, 254 - len(self.devices))} unknown")
        self.status.configure(text=(f"Done: {len(self.devices)} device(s) answered, {found} look like something ProtoProbe can read. Click one for details."
                                    if self.devices else "Nothing answered. Check the cable, that this PC is on the PLC's network (same first three numbers), "
                                                         "and that the first three numbers above are right.")
                              + (f" {result['skipped']} more were not looked at (only the first {find_plc.MAX_HOSTS} are checked)." if result["skipped"] else ""),
                              foreground=themes.colour("ok" if found else "warn"))

    @staticmethod
    def _values(d):
        dot = "\u25cf" if d["status"] == "Answers ping" else "\u25cb"            # filled = answers ping, hollow = only in the ARP table
        return (dot, d.get("name", ""), d["ip"], d["vendor"] or "", d["mac"] or "", ", ".join(str(p) for p in d["open_ports"] + [x["port"] for x in d.get("services", [])]) or "-", FindPlcWindow._comment(d))

    @staticmethod
    def _comment(d):
        """The 'Comments' column: what it looks like, then the extra services found (with the web page title when asked for)."""
        text = d["suggestions"][0]["title"]
        extra = [x["label"] + (f' "{x["title"]}"' if x.get("title") else "") for x in d.get("services", [])]
        return text + ("   |   " + ", ".join(extra) if extra else "")

    @staticmethod
    def _tags(d):
        if d.get("slmp") or any(s["proven"] for s in d["suggestions"]):
            return ("proven",)
        return ("plc",) if any(s["can_add"] for s in d["suggestions"]) else ()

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
        ttk.Label(misc, text="Right-click a device for: add as connection, copy IP or MAC, open in the web browser.", foreground=themes.colour("muted")).pack(anchor="w", pady=8)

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

    def open_web(self):
        d = self.selected()
        if d:
            import webbrowser
            webbrowser.open(f"http://{d['ip']}/")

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
        return self.devices[int(sel[0])] if sel else None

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
        lines += ["", "An open port is a hint, not proof. After adding, use Read a Value on the connection to prove it."]
        self.set_detail("\n".join(lines))
        self.add_btn.configure(state="normal" if any(s["can_add"] for s in d["suggestions"]) else "disabled")
        self.mitsu_btn.configure(state="normal" if not d["slmp"] else "disabled")

    def add(self):
        d = self.selected()
        s = next((s for s in (d or {}).get("suggestions", []) if s["can_add"]), None)
        if not s:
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
        i = self.devices.index(d)
        self.tree.item(str(i), values=self._values(d), tags=self._tags(d))
        self.show_selected()
        self.status.configure(text="It answered. Click Add as connection.", foreground=themes.colour("ok"))
