"""log_lab_screen.py -- the Log lab: open gateway or CSV logs, or live readings, and look closely at what happened. Reading is in log_data.py, drawing in log_chart.py."""
import csv
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import log_chart
import log_data as ld
import themes
import ui_style

MAX_LANES = 8


class LogLabScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.signals, self.live = app, {}, False
        self._q, self._stop, self._busy, self._new = queue.Queue(), threading.Event(), False, False
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(12, 4))
        ttk.Label(head, text="Log lab", font=(ui_style.FONT, 16)).pack(side="left")
        self.status = ttk.Label(head, text="No log open", foreground=themes.colour("muted"))
        self.status.pack(side="left", padx=14)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20, pady=2)
        self.open_btn = ttk.Button(bar, text="Open logs...", command=self.choose)
        self.live_btn = ttk.Button(bar, text="Use live values", command=self.toggle_live)
        self.auto_btn = ttk.Button(bar, text="Auto draw", command=self.auto)
        for b in (self.open_btn, self.live_btn, self.auto_btn):
            b.pack(side="left", padx=(0, 6))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        for text, command in (("Full view", lambda: self.chart.full()), ("Back", lambda: self.chart.back()), ("+", lambda: self.chart.zoom(0.5)), ("-", lambda: self.chart.zoom(2))):
            ttk.Button(bar, text=text, command=command, width=3 if len(text) == 1 else None).pack(side="left", padx=(0, 4))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        self.with_scatter = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text="Scatter", variable=self.with_scatter, command=self.toggle_scatter).pack(side="left")
        ttk.Button(bar, text="Clear", command=self.clear).pack(side="right")
        self.save_btn = ttk.Button(bar, text="Save marks...", command=self.save_marks, state="disabled")
        self.save_btn.pack(side="right", padx=6)

        self.info = ttk.Label(self, text="", foreground=themes.colour("fg"), justify="left")
        self.info.pack(side="bottom", fill="x", padx=20, pady=(2, 10))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=20, pady=(4, 0))
        side = ttk.Frame(body)
        side.pack(side="left", fill="y", padx=(0, 8))
        self.search = tk.StringVar(self)
        box = ttk.Entry(side, textvariable=self.search, width=26)
        box.pack(fill="x", pady=(0, 4))
        self.search.trace_add("write", lambda *_: self.fill())
        self.tree = ttk.Treeview(side, columns=("name",), show="headings", selectmode="extended")
        self.tree.heading("name", text="Signals (Ctrl = several)")
        self.tree.column("name", width=210)
        scroll = ttk.Scrollbar(side, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._picked())
        self.right = ttk.Frame(body)
        self.chart = log_chart.TimeChart(body, on_points=self.show_points, on_view=self._view_changed)
        self.chart.pack(side="left", fill="both", expand=True)
        row = ttk.Frame(self.right)
        row.pack(fill="x", pady=(0, 4))
        self.across, self.up = tk.StringVar(self), tk.StringVar(self)
        for label, var in (("Across", self.across), ("Up", self.up)):
            ttk.Label(row, text=label).pack(side="left")
            pick = ttk.Combobox(row, textvariable=var, state="readonly", width=16)
            pick.pack(side="left", padx=4)
            pick.bind("<<ComboboxSelected>>", lambda _e: self.draw_scatter())
            setattr(self, "pick_" + label.lower(), pick)
        self.scatter = log_chart.Scatter(self.right, on_choose=self.choose_dots, on_go=lambda t: self.chart.around(t))
        self.scatter.pack(fill="both", expand=True)
        self._scatter_later = None

    # ---- opening ----
    def choose(self):
        paths = filedialog.askopenfilenames(parent=self, title="Open logs", filetypes=[("Logs", "*.json *.jsonl *.csv"), ("All files", "*.*")])
        if paths:
            self.open(paths)

    def open(self, paths):
        if self._busy:
            return
        self._busy = True
        self._stop.clear()
        self.open_btn.configure(state="disabled")
        base = {} if self.live else dict(self.signals)                      # live readings and files are not mixed
        if self.live:
            self.toggle_live()
        known = set(base)

        def work():
            notes = []
            for p in paths:
                name = os.path.basename(p)
                self._q.put(("say", f"Reading {name}..."))
                try:
                    notes.append(f"{name}: {ld.load(p, base, lambda n, name=name: self._q.put(('say', f'Reading {name}: {n} rows')), self._stop.is_set)}")
                except (OSError, ValueError, KeyError, IndexError, csv.Error) as exc:
                    notes.append(f"{name}: not read, {str(exc)[:80]}")
            self._q.put(("done", (base, notes, bool(known))))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _pump(self):
        try:
            while True:
                kind, value = self._q.get_nowait()
                if kind == "say":
                    self.status.configure(text=value)
                    continue
                self._busy = False
                self.open_btn.configure(state="normal")
                self.signals, notes, more = value
                self.status.configure(text="   ".join(notes[-3:]))
                self.fill()
                if more and self.chart.signals:
                    self._picked()
                    self.chart.full()
                else:
                    self.auto()
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if self._busy:
            self.after(60, self._pump)

    def clear(self):
        self.signals = {}
        self.chart.marks, self.chart.points, self.chart.chosen = [], [], []
        self.chart.show_signals([])
        self.fill()
        self.info.configure(text="")
        self.status.configure(text="Live: waiting for values" if self.live else "No log open")

    # ---- live ----
    def toggle_live(self):
        """Collect what the running connections read. The Live values screen starts and stops the reading."""
        self.live = not self.live
        self.live_btn.configure(text="Stop live" if self.live else "Use live values")
        if self.live:
            self.clear()
            running = any(c.thread is not None and c.thread.is_alive() for c in self.app.connections.values())
            self.status.configure(text="Live: waiting for values" if running else "Live: press Start All on Live values first")
            self.after(1000, self._live_tick)
        else:
            self.status.configure(text="Live stopped. The readings stay on screen.")

    def feed(self, conn_name, tags, values, now=None):
        """Called by the app for every reading of a connection."""
        if not self.live:
            return
        now = now or time.time()
        for tag in tags:
            name = f"{conn_name} {tag}"
            s = self.signals.get(name) or self.signals.setdefault(name, ld.Signal(name))
            s.add_live(now, ld.number(values.get(tag)))
        self._new = True

    def _live_tick(self):
        if not self.live or not self.winfo_exists():
            return
        if self._new and self.winfo_ismapped():
            self._new = False
            if len(self.tree.get_children()) != len(self.signals) and not self.search.get():
                self.fill()
            if not self.chart.signals:
                names = [n for n in self.signals if self.signals[n].t][:4]
                self.select(names)
            low, high = self.chart.limits()
            size = self.chart.end - self.chart.start
            if self._follow:
                self.chart.view(low if self._whole else high - size, high, remember=False)
            self._note_follow()
            self.status.configure(text=f"Live: {max((len(s.t) for s in self.signals.values()), default=0)} readings")
        self.after(1000, self._live_tick)

    _follow = _whole = True

    def _note_follow(self):
        low, high = self.chart.limits()
        self._follow = self.chart.end >= high - 1e-6
        self._whole = self._follow and self.chart.start <= low + 1e-6

    # ---- which signals ----
    def fill(self):
        chosen = {s.name for s in self.chart.signals}
        self.tree.delete(*self.tree.get_children())
        words = self.search.get().lower().split()
        for name in sorted(self.signals):
            if self.signals[name].t and all(w in name.lower() for w in words):
                self.tree.insert("", "end", iid=name, values=(name,))
        self.tree.selection_set([n for n in self.tree.get_children() if n in chosen])
        names = sorted(n for n in self.signals if self.signals[n].t)
        self.pick_across.configure(values=names)
        self.pick_up.configure(values=names)

    def select(self, names):
        self.search.set("")
        self.tree.selection_set([n for n in names if self.tree.exists(n)])
        self._show(names)

    def auto(self):
        if self.signals:
            self.select(ld.best(self.signals) or [n for n in self.signals if self.signals[n].t][:4])

    def _picked(self):
        picked = list(self.tree.selection())
        hidden = [s.name for s in self.chart.signals if s.name in self.signals and not self.tree.exists(s.name)]      # searched away, still drawn
        self._show(hidden + picked)

    def _show(self, names):
        signals = [self.signals[n] for n in names if n in self.signals and self.signals[n].t][:MAX_LANES]
        if [id(s) for s in signals] != [id(s) for s in self.chart.signals]:
            self.chart.show_signals(signals, keep=True)
        if len(names) > MAX_LANES:
            self.info.configure(text=f"The first {MAX_LANES} are drawn.")

    # ---- points, marks ----
    def show_points(self, points):
        if not points:
            self.info.configure(text="")
            return
        t, values = points[0]
        if len(points) == 1:
            text = f"A  {ld.clock(t, True)}:   " + "   ".join(f"{n} = {'no data' if v is None else ld.show(v)}" for n, v in values.items()) + "\nClick a second moment to compare."
        else:
            t2, later = points[1]
            diff = [f"{n}: no data" if values[n] is None or later.get(n) is None else f"{n}: {ld.show(values[n])} > {ld.show(later[n])}  ({later[n] - values[n]:+.6g})" for n in values]
            text = f"A  {ld.clock(t, True)}   to   B  {ld.clock(t2, True)}   =   {ld.length(t2 - t)}\n" + "   ".join(diff)
        self.info.configure(text=text, wraplength=max(400, self.winfo_width() - 40))

    def _view_changed(self):
        self.save_btn.configure(state="normal" if self.chart.marks else "disabled")
        if self.live:
            self._note_follow()
        if self.with_scatter.get() and self._scatter_later is None:
            self._scatter_later = self.after(200, self.draw_scatter)

    def save_marks(self, path=None):
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile="marks.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                names = [s.name for s in self.chart.signals]
                w.writerow(["time", "label"] + names)
                for t, label in self.chart.marks:
                    got = self.chart.reading(t)
                    w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), label] + ["" if got[n] is None else got[n] for n in names])
            self.status.configure(text=f"{len(self.chart.marks)} marks saved: {os.path.basename(path)}")
        except OSError as exc:
            self.status.configure(text=str(exc))

    # ---- scatter ----
    def toggle_scatter(self):
        if self.with_scatter.get():
            names = [s.name for s in self.chart.signals]
            if len(names) > 1 and not (self.across.get() in self.signals and self.up.get() in self.signals):
                self.across.set(names[0])
                self.up.set(names[1])
            self.right.pack(side="right", fill="both", padx=(8, 0), before=self.chart)
            self.draw_scatter()
        else:
            self.right.pack_forget()
            self.choose_dots([])

    def draw_scatter(self):
        self._scatter_later = None
        a, b = self.signals.get(self.across.get()), self.signals.get(self.up.get())
        if a and b and self.with_scatter.get():
            self.scatter.show(a, b, self.chart.start, self.chart.end)

    def choose_dots(self, times):
        self.chart.chosen = times
        self.chart.redraw()
        if times:
            self.info.configure(text=f"{len(times)} dots chosen: marked green at the top of the chart. First {ld.clock(times[0], True)}, last {ld.clock(times[-1], True)}.")

    def destroy(self):
        self._stop.set()
        self.live = False
        super().destroy()
