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
        self.with_scatter, self.with_batches, self.with_limits = (tk.BooleanVar(self, value=False) for _ in range(3))
        for text, var, command in (("Scatter", self.with_scatter, self.toggle_scatter), ("Batches", self.with_batches, self.toggle_batches), ("Limits", self.with_limits, self.toggle_limits)):
            ttk.Checkbutton(bar, text=text, variable=var, command=command).pack(side="left", padx=(0, 6))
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
        self._scatter_later = self._limits_later = None
        self._build_batches(body)
        self._build_limits(body)

    def _build_batches(self, body):
        self.batch_side = ttk.Frame(body)
        row = ttk.Frame(self.batch_side)
        row.pack(fill="x", pady=(0, 4))
        self.batch_signal, self.batch_start = tk.StringVar(self), tk.StringVar(self)
        for label, var, name in (("Show", self.batch_signal, "pick_batch"), ("Starts with", self.batch_start, "pick_start")):
            ttk.Label(row, text=label).pack(side="left")
            pick = ttk.Combobox(row, textvariable=var, state="readonly", width=15)
            pick.pack(side="left", padx=4)
            pick.bind("<<ComboboxSelected>>", lambda _e: self.draw_batches())
            setattr(self, name, pick)
        self.batch_note = ttk.Label(self.batch_side, text="", justify="left", wraplength=410)
        self.batch_note.pack(side="bottom", fill="x", pady=4)
        self.overlay = log_chart.Overlay(self.batch_side, on_go=lambda a, b: self.chart.view(a - (b - a) * 0.1, b + (b - a) * 0.1))
        self.overlay.pack(fill="both", expand=True)

    def _build_limits(self, body):
        self.limit_side = ttk.Frame(body)
        row = ttk.Frame(self.limit_side)
        row.pack(fill="x", pady=(0, 4))
        self.limit_signal, self.limit_way, self.limit_value = tk.StringVar(self), tk.StringVar(self, value="above"), tk.StringVar(self)
        self.pick_limit = ttk.Combobox(row, textvariable=self.limit_signal, state="readonly", width=17)
        self.pick_limit.pack(side="left")
        self.pick_limit.bind("<<ComboboxSelected>>", lambda _e: self._limit_picked())
        ttk.Combobox(row, textvariable=self.limit_way, state="readonly", width=6, values=("above", "below")).pack(side="left", padx=4)
        box = ttk.Entry(row, textvariable=self.limit_value, width=8)
        box.pack(side="left")
        box.bind("<Return>", lambda _e: self.set_limit())
        ttk.Button(row, text="Set", width=4, command=self.set_limit).pack(side="left", padx=4)
        ttk.Button(row, text="Remove", width=7, command=self.remove_limit).pack(side="left")
        self.limit_note = ttk.Label(self.limit_side, text="", justify="left", wraplength=410)
        self.limit_note.pack(fill="x", pady=(0, 4))
        hold = ttk.Frame(self.limit_side)
        hold.pack(fill="both", expand=True)
        self.limit_list = ttk.Treeview(hold, columns=("start", "long", "worst"), show="headings", selectmode="browse")
        for key, text, width in (("start", "Start", 130), ("long", "How long", 170), ("worst", "Furthest", 90)):
            self.limit_list.heading(key, text=text)
            self.limit_list.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(hold, command=self.limit_list.yview)
        self.limit_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.limit_list.pack(side="left", fill="both", expand=True)
        self.limit_list.bind("<<TreeviewSelect>>", lambda _e: self._go_to_crossing())
        self._crossings = []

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
                self._count_limits()
                if more and self.chart.signals:
                    self._picked()
                    self.chart.full()
                else:
                    self.auto()
                self._refresh_side()
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if self._busy:
            self.after(60, self._pump)

    def clear(self):
        self.signals = {}
        self.chart.marks, self.chart.points, self.chart.chosen, self.chart.bounds, self.chart.over = [], [], [], {}, {}
        self.chart.show_signals([])
        self.fill()
        self._refresh_side()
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
        self.pick_batch.configure(values=names)
        self.pick_start.configure(values=["my marks"] + names)
        self.pick_limit.configure(values=names)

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
        if self.with_batches.get() and self.batch_start.get() == "my marks":
            self.draw_batches()
        if self.live and self.chart.bounds and self._limits_later is None:
            self._limits_later = self.after(500, self._live_limits)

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
            self._only(self.with_scatter)
            names = [s.name for s in self.chart.signals]
            if len(names) > 1 and not (self.across.get() in self.signals and self.up.get() in self.signals):
                self.across.set(names[0])
                self.up.set(names[1])
            self.right.pack(side="right", fill="both", padx=(8, 0), before=self.chart)
            self.draw_scatter()
        else:
            self.right.pack_forget()
            self.choose_dots([])

    def _only(self, var):
        """One side panel at a time, so the chart keeps its width."""
        for other, frame in ((self.with_scatter, self.right), (self.with_batches, self.batch_side), (self.with_limits, self.limit_side)):
            if other is not var and other.get():
                other.set(False)
                frame.pack_forget()
        self.chart.chosen = []

    def _refresh_side(self):
        if self.with_batches.get():
            self.toggle_batches()
        if self.with_limits.get():
            self.toggle_limits()

    # ---- batches ----
    def toggle_batches(self):
        if not self.with_batches.get():
            self.batch_side.pack_forget()
            return
        self._only(self.with_batches)
        self.batch_side.pack(side="right", fill="both", padx=(8, 0), before=self.chart)
        drawn = [s.name for s in self.chart.signals]
        if self.batch_signal.get() not in self.signals:
            self.batch_signal.set(drawn[0] if drawn else "")
        if self.batch_start.get() != "my marks" and self.batch_start.get() not in self.signals:
            group = self.batch_signal.get().split(" ")[0]
            near = sorted((n for n in self.signals if self.signals[n].t), key=lambda n: (n != self.batch_signal.get(), n not in drawn, not n.startswith(group + " "), n))[:40]
            self.batch_start.set(next((n for n in near if len(ld.starts(self.signals[n])[0]) >= 2), "my marks"))
        self.draw_batches()

    def draw_batches(self):
        s, source = self.signals.get(self.batch_signal.get()), self.batch_start.get()
        if s is None:
            self.overlay.show(None, [])
            self.batch_note.configure(text="")
            return
        if source == "my marks":
            times, why, unsure = [t for t, _l in self.chart.marks], "one batch from each mark to the next", 0
        else:
            k = self.signals.get(source)
            times, rule = ld.starts(k) if k else ([], "")
            why = f"a batch starts when {source} {rule}" if rule else ""
            at_gap = {k.t[i] for i in k.gaps} if k else set()
            unsure = sum(1 for t in times if t in at_gap)
        parts = ld.spans(s, times)
        self.overlay.show(s, parts)
        if not parts:
            self.batch_note.configure(text="")
            return
        shown = self.overlay.parts
        text = f"{len(parts)} batches{f', the last {len(shown)} drawn' if len(shown) < len(parts) else ''}: {why}."
        if self.overlay.odd is not None:
            a, b, _f = shown[self.overlay.odd]
            text += f"\nRed: furthest from the typical curve (dashed), started {ld.clock(a)}, {ld.length(b - a)} long."
        elif sum(p[2] for p in shown) >= 4:
            text += "\nNone is far from the typical curve (dashed)."
        else:
            text += "\nFewer than 4 finished batches: none is called odd."
        if unsure:
            text += f"\n{unsure} start in a gap of the log: that start time is not exact."
        self.batch_note.configure(text=text)

    # ---- limits ----
    def toggle_limits(self):
        if not self.with_limits.get():
            self.limit_side.pack_forget()
            return
        self._only(self.with_limits)
        self.limit_side.pack(side="right", fill="both", padx=(8, 0), before=self.chart)
        if self.limit_signal.get() not in self.signals:
            self.limit_signal.set(self.chart.signals[0].name if self.chart.signals else "")
        self._limit_picked()

    def _limit_picked(self):
        limit, above = self.chart.bounds.get(self.limit_signal.get(), (None, True))
        self.limit_value.set("" if limit is None else f"{limit:g}")
        self.limit_way.set("above" if above else "below")
        self._list_crossings()

    def set_limit(self):
        name, value = self.limit_signal.get(), ld.number(self.limit_value.get().replace(",", "."))
        if name not in self.signals:
            self.limit_note.configure(text="Choose a signal.")
            return
        if value is None:
            self.limit_note.configure(text="Type a number.")
            return
        self.chart.bounds[name] = (value, self.limit_way.get() == "above")
        self._count_limits()
        if name not in [s.name for s in self.chart.signals]:
            self.select([s.name for s in self.chart.signals][:MAX_LANES - 1] + [name])
        self.chart.redraw()
        self._list_crossings()

    def remove_limit(self):
        self.chart.bounds.pop(self.limit_signal.get(), None)
        self.chart.over.pop(self.limit_signal.get(), None)
        self.chart.redraw()
        self._limit_picked()

    def _count_limits(self):
        self.chart.over = {n: ld.crossings(self.signals[n], *b) for n, b in self.chart.bounds.items() if n in self.signals}

    def _live_limits(self):
        self._limits_later = None
        before = self.chart.over
        self._count_limits()
        if self.chart.over != before:
            self.chart.redraw_soon()
            if self.with_limits.get():
                self._list_crossings()

    def _list_crossings(self):
        name = self.limit_signal.get()
        self.limit_list.delete(*self.limit_list.get_children())
        self._crossings = self.chart.over.get(name, [])
        if name not in self.chart.bounds:
            self.limit_note.configure(text="Type a limit and press Set.")
            return
        limit, above = self.chart.bounds[name]
        if not self._crossings:
            self.limit_note.configure(text=f"Never {'above' if above else 'below'} {ld.show(limit)}.")
            return
        longest = max(self._crossings, key=lambda c: c[1] - c[0])
        text = f"{len(self._crossings)} times {'above' if above else 'below'} {ld.show(limit)}, together {ld.length(sum(b - a for a, b, _w, _h in self._crossings))}. Longest: {ld.length(longest[1] - longest[0])}, {ld.clock(longest[0])}."
        cut = sum(1 for c in self._crossings if c[3] == "gap")
        if cut:
            text += f"\n{cut} cut short by a gap in the log: the real time may be longer."
        if len(self._crossings) > 1000:
            text += "\nThe first 1000 are listed."
        self.limit_note.configure(text=text)
        for n, (a, b, worst, how) in enumerate(self._crossings[:1000]):
            self.limit_list.insert("", "end", iid=str(n), values=(ld.clock(a, True), ("at least " if how != "back" else "") + ld.length(b - a) + {"gap": ", then a gap", "end": ", log ends"}.get(how, ""), ld.show(worst)))

    def _go_to_crossing(self):
        picked = self.limit_list.selection()
        if picked:
            a, b = self._crossings[int(picked[0])][:2]
            room = max(60.0, b - a)
            self.chart.view(a - room, b + room)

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
