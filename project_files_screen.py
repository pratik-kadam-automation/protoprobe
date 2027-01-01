"""project_files_screen.py -- the Project files screen: pick a machine's folder, read its program, names and drawings, and see which signals could serve OEE and why.
The folder is only read. The logic is in project_files.py; reading runs on a worker thread."""
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import project_files as pf
import tag_import
import themes
import ui_style


class ProjectFilesScreen(ttk.Frame):
    ALL = "Everything found"
    LIKELY = "Likely signals"

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.folder, self.files, self.reader, self.shown = "", [], None, []
        self._q, self._stop, self._busy = queue.Queue(), threading.Event(), False
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(12, 4))
        ttk.Label(head, text="Project files", font=(ui_style.FONT, 16)).pack(side="left")
        self.folder_label = ttk.Label(head, text="No folder chosen", foreground=themes.colour("muted"))
        self.folder_label.pack(side="left", padx=14)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20, pady=2)
        self.pick_btn = ttk.Button(bar, text="Choose folder...", command=self.choose)
        self.pick_btn.pack(side="left")
        self.read_btn = ttk.Button(bar, text="Read selected files", command=self.read, state="disabled")
        self.read_btn.pack(side="left", padx=6)
        self.scans = tk.BooleanVar(self, value=False)
        self.scan_box = ttk.Checkbutton(bar, text="Read scans (about 1 s a page)", variable=self.scans)
        self.scan_box.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="Stop", command=self._stop.set, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.status = ttk.Label(bar, text="", foreground=themes.colour("muted"))
        self.status.pack(side="left", padx=8)

        self.file_tree = self._table(("kind", "file", "note"), (("kind", "Type", 120), ("file", "File", 520), ("note", "Result", 300)), 5, "extended")
        self.file_tree.bind("<<TreeviewSelect>>", lambda _e: self._buttons())

        row = ttk.Frame(self)
        row.pack(fill="x", padx=20, pady=(6, 2))
        ttk.Label(row, text="Show").pack(side="left")
        self.show = tk.StringVar(self, value=self.LIKELY)
        box = ttk.Combobox(row, textvariable=self.show, state="readonly", width=20, values=[self.LIKELY] + list(pf.ROLES.values()) + [self.ALL])
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", lambda _e: self.fill())
        ttk.Label(row, text="Search").pack(side="left", padx=(8, 0))
        self.search = tk.StringVar(self)
        ttk.Entry(row, textvariable=self.search, width=20).pack(side="left", padx=6)
        self.search.trace_add("write", lambda *_: self.fill())
        self.count = ttk.Label(row, text="", foreground=themes.colour("muted"))
        self.count.pack(side="left", padx=8)
        self.save_btn = ttk.Button(row, text="Save list...", command=self.save, state="disabled")
        self.save_btn.pack(side="right")
        self.add_btn = ttk.Button(row, text="Add as tags", command=self.add_tags, state="disabled")
        self.add_btn.pack(side="right", padx=6)
        self.conn = ttk.Combobox(row, state="readonly", width=18)
        self.conn.pack(side="right")
        ttk.Label(row, text="Connection").pack(side="right", padx=6)

        self.tree = self._table(("role", "address", "name", "when", "pages"),
                                (("role", "Could be", 130), ("address", "Address", 80), ("name", "Name", 200), ("when", "Turned on when", 420), ("pages", "Drawing", 110)), 10, "extended")
        self.tree.master.pack_configure(expand=True, fill="both")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._detail())
        self.text = tk.Text(self, height=6, wrap="word", state="disabled")
        self.text.pack(fill="x", padx=20, pady=(4, 8))
        self.bind("<Map>", lambda e: self._connections() if e.widget is self else None)

    def _table(self, cols, heads, height, mode):
        frame = ttk.Frame(self)
        frame.pack(fill="x", padx=20, pady=2)
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=height, selectmode=mode)
        for key, title, width in heads:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, stretch=key in ("file", "when"))
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    # ---- files --------------------------------------------------------------------------------------------------------------------
    def choose(self, folder=None):
        folder = folder or filedialog.askdirectory(title="Folder with the PLC program, tag lists and drawings")
        if not folder or self._busy:
            return
        self.folder, self.files, self.reader = folder, [], None
        self.folder_label.configure(text=folder)
        self.file_tree.delete(*self.file_tree.get_children())
        self.fill()
        self._work(lambda: ("files",) + pf.find(folder), "Looking for files...")

    def _show_files(self, files, cut):
        self.files = files
        for i, f in enumerate(files):
            self.file_tree.insert("", "end", iid=str(i), values=(pf.KINDS[f["kind"]], f["rel"], ""))
        self.file_tree.selection_set([str(i) for i, f in enumerate(files) if f["kind"] != "picture"])     # pictures are often photos: chosen by hand
        self.status.configure(text=(f"{len(files)} files" if files else "Nothing readable here. ProtoProbe reads CSV, Excel, PDF, pictures and STEP 7 symbol tables.")
                              + (f" (only the first {pf.MAX_FILES})" if cut else ""), foreground=themes.colour("muted" if files else "warn"))

    def read(self):
        chosen = [int(i) for i in self.file_tree.selection()]
        if not chosen or self._busy:
            return
        scans = self.scans.get()

        def work():
            reader = pf.Reader()
            for n, i in enumerate(chosen, start=1):
                if self._stop.is_set():
                    break
                item = self.files[i]
                say = lambda page, pages, n=n, item=item: self._q.put(("say", f"{n} of {len(chosen)}: {os.path.basename(item['rel'])}, page {page} of {pages}"))
                self._q.put(("say", f"{n} of {len(chosen)}: {os.path.basename(item['rel'])}"))
                self._q.put(("note", i, reader.read(item, scans, say, self._stop.is_set)))
            reader.finish()
            return ("read", reader, self._stop.is_set())
        self._work(work, "Reading...")

    def _work(self, job, text):
        self._busy = True
        self._stop.clear()
        self._buttons()
        self.status.configure(text=text, foreground=themes.colour("muted"))

        def run():
            try:
                self._q.put(job())
            except Exception as exc:                       # shown on the screen; the app goes on
                self._q.put(("failed", f"{type(exc).__name__}: {exc}"))
        threading.Thread(target=run, daemon=True).start()
        self.after(100, self._pump)

    def _pump(self):
        try:
            while True:
                item = self._q.get_nowait()
                if item[0] == "say":
                    self.status.configure(text=item[1])
                elif item[0] == "note":
                    self.file_tree.set(str(item[1]), "note", item[2])
                else:
                    self._busy = False
                    if item[0] == "files":
                        self._show_files(item[1], item[2])
                    elif item[0] == "read":
                        self.reader = item[1]
                        self.status.configure(text="Stopped: only part was read." if item[2] else "Suggestions only: confirm each one on the running machine.",
                                              foreground=themes.colour("warn" if item[2] else "muted"))
                        self.fill()
                    else:
                        self.status.configure(text=item[1], foreground=themes.colour("fail"))
                    self._buttons()
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if self._busy:
            self.after(100, self._pump)

    # ---- signals ------------------------------------------------------------------------------------------------------------------
    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.shown = []
        if self.reader is None:
            self.count.configure(text="")
            self._detail()
            return
        want, find = self.show.get(), self.search.get().strip().lower()
        for s in self.reader.sorted():
            role = pf.ROLES.get(s["role"], "")
            if (want == self.LIKELY and not role) or (want not in (self.LIKELY, self.ALL) and role != want):
                continue
            if find and find not in f"{s['address']} {s['name']} {s['comment']}".lower():
                continue
            self.shown.append(s)
            pages = ", ".join(f"p{p}" for _r, p, _t in s["pages"][:3]) + ("..." if len(s["pages"]) > 3 else "")
            self.tree.insert("", "end", iid=s["address"], values=(role, s["address"], s["name"] or s["comment"][:60], pf.when_text(s), pages))
        self.count.configure(text=f"{len(self.shown)} of {len(self.reader.signals)}")
        self._detail()

    def picked(self):
        chosen = set(self.tree.selection())
        return [s for s in self.shown if s["address"] in chosen]

    def _detail(self):
        rows = self.picked()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", pf.detail(rows[0], self.reader.signals) if rows else "Pick a signal to see its logic.")
        self.text.configure(state="disabled")
        self._buttons()

    def _connections(self):
        names = list(getattr(self.app, "connections", {}) or {})
        self.conn.configure(values=names)
        if self.conn.get() not in names:
            self.conn.set(names[0] if names else "")
        self._buttons()

    def _buttons(self):
        busy = self._busy
        self.pick_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.read_btn.configure(state="normal" if self.file_tree.selection() and not busy else "disabled")
        if hasattr(self, "tree"):
            self.add_btn.configure(state="normal" if self.tree.selection() and self.conn.get() and not busy else "disabled")
            self.save_btn.configure(state="normal" if self.shown and not busy else "disabled")

    def add_tags(self):
        conn = self.app.connections.get(self.conn.get())
        if conn is None:
            return
        cands = [pf.candidate(s, conn.protocol) for s in self.picked()]
        added, already, misfit = tag_import.add_to_connection(conn, cands)
        text = f"{added} added to {conn.name}" + (f", {already} already there" if already else "")
        if misfit:
            why = next(c["why_not"] or "it belongs to another PLC family" for c in cands if not tag_import.fits(conn.protocol, c))
            text += f", {misfit} not added: {why}"
        self.status.configure(text=text, foreground=themes.colour("warn" if misfit else "ok"))
        self.app.screens["connections"].refresh()

    def save(self, path=None):
        path = path or filedialog.asksaveasfilename(defaultextension=".csv", initialfile="signals.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(pf.to_csv(self.shown))
            self.status.configure(text=f"Saved {os.path.basename(path)}", foreground=themes.colour("ok"))
        except OSError as exc:
            self.status.configure(text=str(exc), foreground=themes.colour("fail"))

    def destroy(self):
        self._stop.set()
        super().destroy()
