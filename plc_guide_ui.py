"""plc_guide_ui.py -- Help > Which PLC connects how: the table of plc_guide.py with a search box."""
import tkinter as tk
from tkinter import ttk

import plc_guide
import themes

COLUMNS = (("name", "PLC or device", 220), ("link", "Link", 200), ("port", "Port", 190), ("protoprobe", "ProtoProbe", 130), ("m300", "M300", 150), ("teltonika", "Teltonika", 130))


class PlcGuideWindow(tk.Toplevel):
    def __init__(self, parent, text=""):
        super().__init__(parent)
        self.title("Which PLC connects how")
        self.geometry(f"1080x{min(640, self.winfo_screenheight() - 90)}")
        self.minsize(820, 420)
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Search").pack(side="left")
        self.query = tk.StringVar(self, value=text)
        box = ttk.Entry(top, textvariable=self.query, width=30)
        box.pack(side="left", padx=8)
        ttk.Label(top, text=plc_guide.CAPTION, foreground=themes.colour("muted")).pack(side="left", padx=8)
        self.detail = ttk.Label(self, text="", justify="left", padding=(12, 6), wraplength=1040)
        self.detail.pack(side="bottom", fill="x")
        frame = ttk.Frame(self, padding=(12, 0))
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=[c for c, _t, _w in COLUMNS], show="headings", selectmode="browse")
        for c, title, width in COLUMNS:
            self.tree.heading(c, text=title)
            self.tree.column(c, width=width, anchor="w")
        bar = ttk.Scrollbar(frame, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show())
        self.query.trace_add("write", lambda *_: self.fill())
        self.fill()
        box.focus_set()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = plc_guide.search(self.query.get())
        for i, p in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=[getattr(p, c) for c, _t, _w in COLUMNS])
        if self.rows:
            self.tree.selection_set("0")
        else:
            self.detail.configure(text="Not in the list. If it speaks Modbus or OPC UA, it can still be read.")

    def _show(self):
        picked = self.tree.selection()
        if picked:
            p = self.rows[int(picked[0])]
            self.detail.configure(text=f"In the PLC: {p.setting}\nSource: {p.source}  (W Wecon manual, M PUSR M300 manual and firmware list, T Teltonika datasheets, P ProtoProbe)")
