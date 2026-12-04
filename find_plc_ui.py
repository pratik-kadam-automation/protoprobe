"""find_plc_ui.py -- the "Find my PLC" window: one button runs the search (find_plc.scan) in a thread, the devices appear in a list, and a click on
"Add as connection" creates the connection that was suggested. Results come back through a queue the window polls (no Tk call from the thread)."""
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

import find_plc
import themes


class FindPlcWindow(tk.Toplevel):
    def __init__(self, app, adapters, scan_fn, add_fn, check_fn=find_plc.check_mitsubishi, vendor_fn=None):
        """adapters: [(ip, mask)] of this PC; scan_fn(prefix, start, end, progress, stop) -> result dict; add_fn(name_hint, suggestion) -> the new name;
        check_fn(ip) -> an SLMP result or None."""
        super().__init__(app)
        self.app, self.scan_fn, self.add_fn, self.check_fn, self.vendor_fn = app, scan_fn, add_fn, check_fn, vendor_fn
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.devices = []
        self.title("Find my PLC")
        self.geometry("980x620")
        self.minsize(760, 480)
        self.transient(app)
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="This looks at the network this PC is on, lists what answers, tries the ports PLCs use and suggests the connection to add. "
                             "It only reads: nothing is written to any device. Plug into the plant network (or join its Wi-Fi) first.",
                  wraplength=720, justify="left").pack(anchor="w")
        form = ttk.Frame(body)
        form.pack(fill="x", pady=8)
        ttk.Label(form, text="Network to search").pack(side="left")
        first = next((find_plc.prefix_of(ip) for ip, _mask in adapters if find_plc.prefix_of(ip) and not ip.startswith(("169.254.", "127."))), "")
        self.prefix = tk.StringVar(value=first)
        ttk.Entry(form, textvariable=self.prefix, width=16).pack(side="left", padx=6)
        ttk.Label(form, text=".1 to .254   (the first three numbers of your network)").pack(side="left")
        self.go_btn = ttk.Button(form, text="Find my PLC", command=self.start, style="Accent.TButton")
        self.go_btn.pack(side="right")
        self.status = ttk.Label(body, text="" if first else "This PC has no usable network address yet: connect the cable or Wi-Fi, or type the first three numbers.",
                                wraplength=720, justify="left", foreground=themes.colour("muted"))
        self.status.pack(anchor="w")
        cols = ("status", "name", "ip", "vendor", "mac", "ports", "looks")
        self.tree = ttk.Treeview(body, columns=cols, show="headings", height=8, selectmode="browse")
        for c, t, w in (("status", "", 24), ("name", "Name", 130), ("ip", "IP", 105), ("vendor", "Manufacturer", 190), ("mac", "MAC address", 125),
                        ("ports", "Open ports", 90), ("looks", "What it looks like", 300)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=(c == "looks"), anchor="center" if c == "status" else "w")
        self.tree.tag_configure("proven", foreground=themes.colour("ok"))
        self.tree.tag_configure("plc", foreground=themes.colour("accent"))
        self.tree.pack(fill="both", expand=True, pady=(8, 4))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_selected())
        self.detail = tk.Text(body, height=7, wrap="word", state="disabled")
        self.detail.pack(fill="x")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.add_btn = ttk.Button(row, text="Add as connection", command=self.add, state="disabled")
        self.add_btn.pack(side="left")
        self.mitsu_btn = ttk.Button(row, text="Check for Mitsubishi", command=self.check_mitsubishi, state="disabled")
        self.mitsu_btn.pack(side="left", padx=6)
        if self.vendor_fn:
            self.vendor_btn = ttk.Button(row, text="Get vendor names", command=self.get_vendors)
            self.vendor_btn.pack(side="left", padx=6)
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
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
        self.tree.delete(*self.tree.get_children())
        self.set_detail("")
        self.stop.clear()
        self.status.configure(text="Starting...", foreground=themes.colour("muted"))
        self._run(lambda: self.scan_fn(prefix, 1, 254, lambda t: self.q.put(("progress", t, None)), self.stop.is_set), "scanned")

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

    def _on_progress(self, text, exc):
        self.status.configure(text=text, foreground=themes.colour("muted"))

    def _on_scanned(self, result, exc):
        self.go_btn.configure(state="normal")
        if exc is not None:
            self.status.configure(text=f"The search stopped: {exc}", foreground=themes.colour("fail"))
            return
        self.devices = result["devices"]
        for i, d in enumerate(self.devices):
            top = d["suggestions"][0]
            self.tree.insert("", "end", iid=str(i), values=self._values(d), tags=self._tags(d))
        found = sum(1 for d in self.devices if any(s["can_add"] for s in d["suggestions"]))
        self.status.configure(text=(f"Done: {len(self.devices)} device(s) answered, {found} look like something ProtoProbe can read. Click one for details."
                                    if self.devices else "Nothing answered. Check the cable, that this PC is on the PLC's network (same first three numbers), "
                                                         "and that the first three numbers above are right.")
                              + (f" {result['skipped']} more were not looked at (only the first {find_plc.MAX_HOSTS} are checked)." if result["skipped"] else ""),
                              foreground=themes.colour("ok" if found else "warn"))

    @staticmethod
    def _values(d):
        dot = "\u25cf" if d["status"] == "Answers ping" else "\u25cb"            # filled = answers ping, hollow = only in the ARP table
        return (dot, d.get("name", ""), d["ip"], d["vendor"] or "", d["mac"] or "", ", ".join(map(str, d["open_ports"])) or "-", d["suggestions"][0]["title"])

    @staticmethod
    def _tags(d):
        if d.get("slmp") or any(s["proven"] for s in d["suggestions"]):
            return ("proven",)
        return ("plc",) if any(s["can_add"] for s in d["suggestions"]) else ()

    def get_vendors(self):
        self.vendor_btn.configure(state="disabled")
        self.status.configure(text="Downloading the IEEE vendor list (one file, nothing about this PC is sent)...", foreground=themes.colour("muted"))
        self._run(self.vendor_fn, "vendors")

    def _on_vendors(self, value, exc):
        self.vendor_btn.configure(state="normal")
        if exc is not None or not value or value[1]:
            self.status.configure(text=(str(exc) if exc else value[1]) or "No answer.", foreground=themes.colour("fail"))
            return
        self.status.configure(text=f"Vendor list saved ({value[0]} entries). Press Find my PLC again to see the manufacturer names.", foreground=themes.colour("ok"))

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
            self.status.configure(text=f"{d['ip']} did not answer Mitsubishi SLMP on UDP or TCP ports 5000 to 5010 or 1388. If it is a Mitsubishi PLC, "
                                       "write the Open settings to it and power-cycle it (see Help).", foreground=themes.colour("warn"))
            self.mitsu_btn.configure(state="normal")
            return
        d["slmp"] = slmp
        d["suggestions"] = find_plc.suggest(d["ip"], d["open_ports"], slmp, "")
        i = self.devices.index(d)
        self.tree.item(str(i), values=self._values(d), tags=self._tags(d))
        self.show_selected()
        self.status.configure(text="It answered. Click Add as connection.", foreground=themes.colour("ok"))
