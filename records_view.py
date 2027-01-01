"""records_view.py -- read ProtoProbe's own records (usage, AI connector log, connection reports) inside ProtoProbe: on the disk they are locked (locked.py)."""
import os
import tkinter as tk
from tkinter import filedialog, ttk

import locked

MOST = 300


class RecordsView(tk.Toplevel):
    def __init__(self, parent, title, folders, ends=(".txt", ".part", ".csv"), starts=""):
        super().__init__(parent)
        self.title(title)
        self.geometry("980x600")
        found = [os.path.join(d, n) for d in folders if os.path.isdir(d) for n in os.listdir(d) if n.endswith(ends) and n.startswith(starts)]
        self.paths = sorted(found, key=os.path.getmtime, reverse=True)[:MOST]
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="These records are readable only here, on this laptop.").pack(side="left")
        ttk.Button(bar, text="Save a copy...", command=self.save).pack(side="right")
        body = ttk.Frame(self, padding=(8, 0, 8, 8))
        body.pack(fill="both", expand=True)
        self.files = tk.Listbox(body, width=42, exportselection=False)
        self.files.pack(side="left", fill="y")
        scroll = ttk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(body, wrap="word", yscrollcommand=scroll.set, state="disabled")
        self.text.pack(side="left", fill="both", expand=True, padx=(8, 0))
        scroll.configure(command=self.text.yview)
        for p in self.paths:
            self.files.insert("end", os.path.basename(p))
        self.files.bind("<<ListboxSelect>>", lambda _e: self.show())
        if self.paths:
            self.files.selection_set(0)
            self.show()
        else:
            self._put("Nothing recorded yet.")

    def _put(self, text):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")

    def chosen(self):
        at = self.files.curselection()
        return self.paths[at[0]] if at else None

    def show(self):
        path = self.chosen()
        if path:
            try:
                self._put(locked.read_text(path, strict=False))
            except OSError as exc:
                self._put(str(exc))

    def save(self):
        path = self.chosen()
        if not path:
            return
        name = os.path.basename(path)
        to = filedialog.asksaveasfilename(parent=self, initialfile=name[:-5] if name.endswith(".part") else name)
        if to:
            with open(to, "w", encoding="utf-8-sig" if to.endswith(".csv") else "utf-8", newline="") as f:       # Excel needs the mark
                f.write(locked.read_text(path, strict=False))
