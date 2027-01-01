"""plc_guide_ui.py -- Help > Which PLC connects how: the tables of plc_guide.py and the error codes of comm_faults.py with one search box."""
import tkinter as tk
from tkinter import ttk

import comm_faults
import plc_guide
import themes

COLUMNS = (("name", "PLC or device", 220), ("link", "Link", 200), ("port", "Port", 190), ("protoprobe", "ProtoProbe", 130), ("m300", "M300", 150), ("teltonika", "Teltonika", 130))
CODE_COLUMNS = (("where", "Protocol", 210), ("code", "Code", 160), ("meaning", "Meaning", 320), ("check", "Check", 360))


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
        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True, padx=12)
        self.tree, self.code_tree = self._table("Connections", COLUMNS), self._table("Error codes", CODE_COLUMNS)
        self.book.bind("<<NotebookTabChanged>>", lambda _e: self._show())
        self.query.trace_add("write", lambda *_: self.fill())
        self.fill()
        box.focus_set()

    def _table(self, title, columns):
        frame = ttk.Frame(self.book)
        self.book.add(frame, text=title)
        tree = ttk.Treeview(frame, columns=[c for c, _t, _w in columns], show="headings", selectmode="browse")
        for c, text, width in columns:
            tree.heading(c, text=text)
            tree.column(c, width=width, anchor="w")
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", lambda _e: self._show())
        return tree

    def fill(self):
        self.codes = comm_faults.search(self.query.get())
        self.code_tree.delete(*self.code_tree.get_children())
        for i, c in enumerate(self.codes):
            self.code_tree.insert("", "end", iid=str(i), values=(comm_faults.FAMILIES[c.family][0], c.code, c.meaning, c.check))
        self.tree.delete(*self.tree.get_children())
        self.rows = plc_guide.search(self.query.get())
        for i, p in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=[getattr(p, c) for c, _t, _w in COLUMNS])
        if self.rows:
            self.tree.selection_set("0")
        else:
            self.detail.configure(text="Not in the list. If it speaks Modbus or OPC UA, it can still be read.")

    def _show(self):
        if self.book.index("current") == 1:
            picked = self.code_tree.selection()
            c = self.codes[int(picked[0])] if picked else None
            self.detail.configure(text=f"{c.meaning}\nCheck: {c.check}\nSource: {comm_faults.SOURCES[c.source][0]}" if c else f"{len(self.codes)} codes. Choose one, or type a code above.")
            return
        picked = self.tree.selection()
        if picked:
            p = self.rows[int(picked[0])]
            self.detail.configure(text=f"In the PLC: {p.setting}\nSource: {p.source}  (W Wecon manual, M PUSR M300 manual and firmware list, T Teltonika datasheets, O other documents, P ProtoProbe)")
