"""crosswalk_screen.py -- the Resolve crosswalk tab: links a P&ID instrument tag (imported from a graph.json such as
ScottDuncanAI/PID-to-Knowledge-Graph's output) to the register ProtoProbe can actually read for it, using
value_finder (find a known reading in a snapshot) to propose candidates and cross_check (two readings that should
agree) to raise confidence once two independent tags confirm the same real-world quantity. Nothing here writes to
a PLC; it only reads, once, to test a candidate address (standing rule 5).
"""
import getpass
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import commissioning
import cross_check
import crosswalk
import plc_reader
import themes
import ui_style

PROTOCOL_SHORT = {"s7comm": "s7", "mc_protocol_3e": "mc", "modbus_tcp": "modbus_tcp", "modbus_rtu": "modbus_rtu"}


def _region_for(conn, area_text, start, count):
    if conn.protocol in ("modbus_tcp", "modbus_rtu"):
        area = area_text.strip().lower()
        if area not in crosswalk.MODBUS_AREAS:
            raise ValueError(f"A Modbus area is one of: {', '.join(crosswalk.MODBUS_AREAS)}.")
        return commissioning.Region(area, area, start, start + count - 1, step=1)
    area_text = area_text.strip().upper()
    if conn.protocol == "s7comm":
        if area_text.startswith("DB") and area_text[2:].isdigit():
            return commissioning.Region(area_text, "DB", start, start + (count - 1) * 2, step=2, db=int(area_text[2:]))
        return commissioning.Region(area_text, area_text, start, start + (count - 1) * 2, step=2)
    return commissioning.Region(area_text, area_text, start, start + count - 1, step=1)


class CrosswalkScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.rows = []
        self.crosswalk_path = None
        self._build()
        self.refresh()

    def _build(self):
        ttk.Label(self, text="Resolve crosswalk", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 2))
        ttk.Label(self, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Links a P&ID instrument tag (from an imported graph.json) to the register ProtoProbe can read for it. "
                       "A link is never guessed: it is proposed by Read a Value / Scan-style evidence and confirmed by a person.").pack(
            anchor="w", padx=20)

        btn_row = ttk.Frame(self)
        btn_row.pack(fill="x", padx=20, pady=6)
        ttk.Button(btn_row, text="Import P&ID graph.json...", command=self.import_graph).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Load crosswalk...", command=self.load_crosswalk).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Save crosswalk...", command=self.save_crosswalk).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Resolve selected...", command=self.open_resolve, style="Accent.TButton").pack(side="left", padx=2)
        ttk.Button(btn_row, text="Verify pair...", command=self.open_verify_pair).pack(side="left", padx=2)

        cols = ("pid_tag", "loop_key", "location", "historian_tag", "source_register", "match_method", "confidence")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=16)
        for c, w in zip(cols, (120, 90, 80, 160, 140, 140, 80)):
            self.tree.heading(c, text=c.replace("_", " "))
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=20, pady=(0, 4))

        self.status = ttk.Label(self, text="", wraplength=1000, justify="left")
        self.status.pack(anchor="w", padx=20, pady=(0, 16))

    # ---- table state

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=(
                row["pid_tag"], row["loop_key"] or "", row["location"] or "", row["historian_tag"] or "",
                row["source_register"] or "", row["match_method"], f"{row['confidence']:.2f}"))
        missing = crosswalk.missing_links(self.rows)
        if not self.rows:
            self.status.configure(text="Import a P&ID graph.json to start.", foreground=themes.colour("muted"))
        elif missing:
            self.status.configure(text=f"{len(missing)} of {len(self.rows)} control-system instrument(s) still have no historian link.",
                                  foreground=themes.colour("warn"))
        else:
            self.status.configure(text=f"All {len(self.rows)} control-system instrument(s) have a historian link.", foreground=themes.colour("ok"))

    def _selected_rows(self):
        return [self.rows[int(i)] for i in self.tree.selection()]

    # ---- import / load / save

    def import_graph(self):
        path = filedialog.askopenfilename(title="Import P&ID graph.json", filetypes=[("Graph JSON", "*.json")])
        if not path:
            return
        try:
            instruments = crosswalk.load_pid_instruments(path)
        except Exception as e:      # noqa: BLE001
            messagebox.showerror("Could not read that file", f"{type(e).__name__}: {e}")
            return
        if not instruments:
            messagebox.showinfo("Nothing to resolve", "That graph has no Instrument node with a tag.")
            return
        self.rows = crosswalk.new_crosswalk(instruments)
        self.crosswalk_path = None
        self.refresh()

    def load_crosswalk(self):
        path = filedialog.askopenfilename(title="Load crosswalk", filetypes=[("Crosswalk JSON", "*.json")])
        if not path:
            return
        try:
            self.rows = crosswalk.load_crosswalk(path)
        except Exception as e:      # noqa: BLE001
            messagebox.showerror("Could not read that file", f"{type(e).__name__}: {e}")
            return
        self.crosswalk_path = path
        self.refresh()

    def save_crosswalk(self):
        if not self.rows:
            messagebox.showinfo("Nothing to save", "Import a P&ID graph.json first.")
            return
        path = filedialog.asksaveasfilename(title="Save crosswalk", defaultextension=".json",
                                            initialfile=os.path.basename(self.crosswalk_path or "tag_crosswalk.json"))
        if not path:
            return
        crosswalk.save_crosswalk(path, self.rows)
        self.crosswalk_path = path

    # ---- resolve one row against a live PLC

    def open_resolve(self):
        sel = self._selected_rows()
        if not sel:
            messagebox.showinfo("Select a row first", "Click a row in the table, then Resolve selected.")
            return
        row = sel[0]
        conns = {n: c for n, c in self.app.connections.items() if c.protocol in PROTOCOL_SHORT}
        if not conns:
            messagebox.showinfo("No connection yet", "Add a connection (Connections tab) for the PLC or gateway that exposes this tag.")
            return

        win = tk.Toplevel(self)
        win.title(f"Resolve {row['pid_tag']}")
        win.geometry("620x560")

        ttk.Label(win, text=f"P&ID tag: {row['pid_tag']}  (loop {row['loop_key'] or '--'}, location {row['location'] or '--'})",
                 font=(ui_style.FONT, 11, "bold")).pack(anchor="w", padx=10, pady=(10, 4))

        form = ttk.Frame(win)
        form.pack(fill="x", padx=10)
        conn_cb = ttk.Combobox(form, values=list(conns), state="readonly", width=20)
        conn_cb.set(next(iter(conns)))
        area_e, start_e, count_e = ttk.Entry(form, width=10), ttk.Entry(form, width=8), ttk.Entry(form, width=8)
        area_e.insert(0, crosswalk.DEFAULT_AREA.get(conns[conn_cb.get()].protocol, "D"))

        def reset_area(_event=None):
            area_e.delete(0, "end")
            area_e.insert(0, crosswalk.DEFAULT_AREA.get(conns[conn_cb.get()].protocol, "D"))
        conn_cb.bind("<<ComboboxSelected>>", reset_area)
        start_e.insert(0, "0")
        count_e.insert(0, "50")
        known_e, tol_e = ttk.Entry(form, width=12), ttk.Entry(form, width=8)
        tol_e.insert(0, "0.02")
        for r, (label, widget) in enumerate([("Connection", conn_cb), ("Area (DB1 / M / D / holding)", area_e),
                                             ("Start address", start_e), ("How many words", count_e),
                                             ("Known value (from HMI)", known_e), ("Tolerance", tol_e)]):
            ttk.Label(form, text=label, width=22).grid(row=r, column=0, sticky="w", pady=2)
            widget.grid(row=r, column=1, sticky="w", pady=2)

        status = ttk.Label(win, text="", wraplength=580, justify="left")
        status.pack(anchor="w", padx=10, pady=(8, 2))
        cand_list = tk.Listbox(win, height=10, width=90)
        cand_list.pack(fill="both", expand=True, padx=10, pady=4)
        state = {"snapshot": None, "candidates": [], "busy": False}

        def read_snapshot():
            if state["busy"]:
                return
            conn = conns[conn_cb.get()]
            try:
                region = _region_for(conn, area_e.get(), int(start_e.get()), int(count_e.get()))
            except ValueError as exc:
                text = str(exc) if "area" in str(exc) else "Start address and count must be whole numbers."
                status.configure(text=text, foreground=themes.colour("fail"))
                return
            state["area"] = area_e.get().strip()
            state["busy"] = True
            status.configure(text="Reading...", foreground=themes.colour("muted"))
            results = queue.Queue()

            def work():
                try:
                    words = plc_reader.DriverReader(PROTOCOL_SHORT[conn.protocol], conn.interface).read_region(region)
                    results.put((words, None))
                except Exception as exc:      # noqa: BLE001
                    results.put((None, str(exc)))

            threading.Thread(target=work, daemon=True).start()

            def check():
                if not win.winfo_exists():
                    return
                try:
                    words, error = results.get_nowait()
                except queue.Empty:
                    win.after(100, check)
                    return
                state["busy"] = False
                if error or not words:
                    status.configure(text=f"Could not read the PLC: {error or 'nothing came back'}", foreground=themes.colour("fail"))
                    return
                state["snapshot"] = crosswalk.words_to_byte_snapshot(conn.protocol, words)
                try:
                    known = float(known_e.get())
                    tol = float(tol_e.get())
                except ValueError:
                    status.configure(text="Known value and tolerance must be numbers.", foreground=themes.colour("fail"))
                    return
                state["protocol"] = conn.protocol
                state["candidates"] = crosswalk.resolve_candidates(state["snapshot"], known, tol, protocol=conn.protocol)
                cand_list.delete(0, "end")
                for c in state["candidates"]:
                    where = crosswalk.source_label(c, conn.protocol, state.get("area")).rsplit(" (", 1)[0]
                    cand_list.insert("end", f"{where:<14} {c['encoding']:<12} value {c['value']:g}  (diff {c['diff']:g})")
                status.configure(text=f"{len(state['candidates'])} candidate(s). These are proposals, not facts: confirm one against the HMI.",
                                 foreground=themes.colour("ok" if state["candidates"] else "warn"))

            win.after(100, check)

        ttk.Button(win, text="Read snapshot and search", command=read_snapshot).pack(anchor="w", padx=10, pady=(0, 8))

        hist_row = ttk.Frame(win)
        hist_row.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Label(hist_row, text="Historian tag:", width=22).pack(side="left")
        hist_e = ttk.Entry(hist_row, width=36)
        hist_e.pack(side="left")

        def confirm():
            sel_i = cand_list.curselection()
            if not sel_i:
                messagebox.showinfo("Pick a candidate", "Select one candidate from the list first.", parent=win)
                return
            if not hist_e.get().strip():
                messagebox.showinfo("Type the historian tag", "Type the tag name the historian/SCADA uses for this point.", parent=win)
                return
            candidate = state["candidates"][sel_i[0]]
            try:
                reviewed_by = getpass.getuser()
            except Exception:      # noqa: BLE001
                reviewed_by = "engineer"
            crosswalk.confirm_match(row, candidate, hist_e.get().strip(), reviewed_by,
                                    protocol=state.get("protocol"), area=state.get("area"))
            self.refresh()
            win.destroy()

        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=10, pady=10)
        ttk.Button(btns, text="Confirm selected candidate", command=confirm, style="Accent.TButton").pack(side="left")
        ttk.Button(btns, text="Close", command=win.destroy).pack(side="right")

    # ---- verify two already-resolved rows against each other

    def open_verify_pair(self):
        sel = self._selected_rows()
        if len(sel) != 2:
            messagebox.showinfo("Select two rows", "Select exactly two rows that both already have a historian tag, then Verify pair.")
            return
        row_a, row_b = sel
        if not row_a["historian_tag"] or not row_b["historian_tag"]:
            messagebox.showinfo("Resolve both rows first", "Both rows need a historian tag (Resolve selected) before they can be cross-checked.")
            return
        conns = {n: c for n, c in self.app.connections.items() if c.tags}
        if not conns:
            messagebox.showinfo("No tags to read", "Add the two matched registers as tags on a connection (Scan results > Add selected), then try again.")
            return

        win = tk.Toplevel(self)
        win.title(f"Verify {row_a['pid_tag']} vs {row_b['pid_tag']}")
        win.geometry("520x260")
        ttk.Label(win, text=f"{row_a['pid_tag']} ({row_a['historian_tag']})  vs  {row_b['pid_tag']} ({row_b['historian_tag']})",
                 wraplength=480, justify="left").pack(anchor="w", padx=10, pady=(10, 6))

        form = ttk.Frame(win)
        form.pack(fill="x", padx=10)
        conn_cb = ttk.Combobox(form, values=list(conns), state="readonly", width=20)
        conn_cb.set(next(iter(conns)))
        ttk.Label(form, text="Connection", width=14).grid(row=0, column=0, sticky="w")
        conn_cb.grid(row=0, column=1, sticky="w")

        def tag_names():
            return [t["name"] for t in conns[conn_cb.get()].tags]

        tag_a_cb = ttk.Combobox(form, values=tag_names(), state="readonly", width=24)
        tag_b_cb = ttk.Combobox(form, values=tag_names(), state="readonly", width=24)
        ttk.Label(form, text=f"Tag reading {row_a['pid_tag']}", width=22).grid(row=1, column=0, sticky="w", pady=2)
        tag_a_cb.grid(row=1, column=1, sticky="w")
        ttk.Label(form, text=f"Tag reading {row_b['pid_tag']}", width=22).grid(row=2, column=0, sticky="w", pady=2)
        tag_b_cb.grid(row=2, column=1, sticky="w")

        result_label = ttk.Label(win, text="", wraplength=480, justify="left")
        result_label.pack(anchor="w", padx=10, pady=10)

        def run_check():
            conn = conns[conn_cb.get()]
            name_a, name_b = tag_a_cb.get(), tag_b_cb.get()
            problem = crosswalk.pair_problem(name_a, name_b)
            if problem:
                messagebox.showinfo("Pick two tags", problem, parent=win)
                return
            tags = [t for t in conn.tags if t["name"] in (name_a, name_b)]
            from protoprobe import read_tags_once      # local import: protoprobe.py imports this screen, so this stays until called
            results = read_tags_once(conn, tags)
            compare = cross_check.compare_pair(results, name_a, name_b)
            crosswalk.verify_pair(row_a, row_b, compare)
            self.refresh()
            if compare["ok"] is True:
                result_label.configure(text="Agree: confidence raised on both rows.", foreground=themes.colour("ok"))
            elif compare["ok"] is False:
                result_label.configure(text=f"Disagree: {compare['reason']}. The crosswalk link is worth a second look.",
                                       foreground=themes.colour("fail"))
            else:
                result_label.configure(text=f"Could not compare: {compare['reason']}.", foreground=themes.colour("warn"))

        ttk.Button(win, text="Read both and compare", command=run_check, style="Accent.TButton").pack(anchor="w", padx=10)
