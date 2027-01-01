"""home_screen.py -- the Home page: carry on with the last job, the saved machines, and this laptop's state."""
import time
import tkinter as tk
from tkinter import messagebox, ttk

import jobs
import themes
import ui_style

COLUMNS = (("machine", "Machine", 240), ("plc", "PLC", 120), ("step", "Step", 120), ("tags", "Tags proved", 110),
           ("backup", "Backup", 120), ("when", "Last worked", 130))
STEPS = ("1 Machine", "2 PLC", "3 Tags", "4 Cloud data", "5 Deploy")


def when_text(at, now=None):
    now = now or time.time()
    days = (time.localtime(now).tm_yday - time.localtime(at).tm_yday) + 365 * (time.localtime(now).tm_year - time.localtime(at).tm_year)
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def tags_text(job):
    return f"{job.get('proved', 0)} of {job['total']}" if job.get("total") else "none yet"


class HomeScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.jobs = []
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(20, 8))
        ttk.Label(head, text="Home", font=(ui_style.FONT, 16)).pack(side="left")
        ttk.Button(head, text="Open Help", command=lambda: app.show_help("dashboard")).pack(side="right", padx=2)
        ttk.Button(head, text="Take the tour", command=app.start_tour).pack(side="right", padx=2)

        last = ttk.LabelFrame(self, text="Continue")
        last.pack(fill="x", padx=20, pady=4)
        self.btn_continue = ttk.Button(last, text="Continue", style="Accent.TButton", command=self.continue_last)
        self.btn_continue.pack(side="right", padx=8, pady=8)
        self.last_label = ttk.Label(last, text="")
        self.last_label.pack(side="left", padx=10, pady=8)

        row = ttk.Frame(self)
        row.pack(fill="x", padx=20, pady=8)
        ttk.Button(row, text="New machine", command=self.new_machine).pack(side="left")
        ttk.Button(row, text="Find my PLC", command=lambda: app.show_screen("network")).pack(side="left", padx=8)
        ttk.Button(row, text="Modbus test", command=lambda: app.show_screen("modbus_test")).pack(side="left")
        self.btn_remove = ttk.Button(row, text="Remove", command=self.remove_selected)
        self.btn_remove.pack(side="right")
        self.btn_open = ttk.Button(row, text="Open", command=self.open_selected)
        self.btn_open.pack(side="right", padx=8)

        self.laptop = ttk.Label(self, text="", foreground=themes.colour("muted"))
        self.laptop.pack(side="bottom", anchor="w", padx=20, pady=(4, 10))
        self.tree = ttk.Treeview(self, columns=[c[0] for c in COLUMNS], show="headings", height=8)
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=20, pady=4)
        self.tree.bind("<Double-1>", lambda _e: self.open_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._buttons())

    def path(self):
        return jobs.path_for(getattr(self.app, "workspace_file", None))

    def refresh(self):
        path = self.path()
        self.jobs = jobs.load(path) if path else []
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for j in self.jobs:
            self.tree.insert("", "end", iid=j["id"], values=(j.get("machine") or "(no name yet)", j.get("plc", ""), STEPS[max(0, min(4, j.get("step", 1) - 1))],
                                                             tags_text(j), j.get("backup", "none"), when_text(j.get("updated", 0))))
        if keep and self.tree.exists(keep[0]):
            self.tree.selection_set(keep[0])
        if self.jobs:
            j = self.jobs[0]
            self.last_label.configure(text=f"{j.get('machine') or '(no name yet)'}  ·  step {STEPS[max(0, min(4, j.get('step', 1) - 1))]}  ·  tags proved: {tags_text(j)}")
        else:
            self.last_label.configure(text="No saved job yet. Press New machine: it is saved by itself once it has a name. Practice mode is never saved.")
        self._buttons()
        self._laptop_line()

    def _laptop_line(self):
        conns = self.app.connections
        guided = getattr(self.app, "screens", {}).get("guided")
        drop = getattr(guided, "drop", None)
        enrolled = bool(drop is not None and drop.store.load().get("laptop_secret"))
        polling = sum(1 for c in conns.values() if str(c.status).lower() not in ("idle", "stopped", "disconnected", "not started", ""))
        self.laptop.configure(text=f"This laptop:  drop box {'enrolled' if enrolled else 'not enrolled'}  ·  {len(conns)} connection(s)  ·  {polling} active")

    def _buttons(self):
        self.btn_continue.configure(state="normal" if self.jobs else "disabled")
        state = "normal" if self.tree.selection() else "disabled"
        self.btn_open.configure(state=state)
        self.btn_remove.configure(state=state)

    def continue_last(self):
        if self.jobs:
            self.open_job(self.jobs[0]["id"])

    def open_selected(self):
        sel = self.tree.selection()
        if sel:
            self.open_job(sel[0])

    def open_job(self, job_id):
        job = next((j for j in self.jobs if j["id"] == job_id), None)
        if job is None:
            return
        self.app.show_screen("commission")
        self.app.screens["commission"].open_job(job)

    def new_machine(self):
        self.app.show_screen("commission")
        self.app.screens["commission"].new_job()

    def remove_selected(self):
        sel = self.tree.selection()
        if not sel or not messagebox.askyesno("Remove job", "Remove this saved job? Its answers and readings are deleted. Backup folders, photos and visit notes are kept."):
            return
        commission = self.app.screens["commission"]
        if commission.job_id == sel[0]:
            commission.new_job(save=False)             # or the autosave would bring it back
        jobs.remove(self.path(), sel[0])
        self.refresh()
