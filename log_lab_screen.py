"""log_lab_screen.py -- the Log lab: open gateway or CSV logs, or live readings, and look closely at what happened. Reading is in log_data.py, drawing in log_chart.py."""
import csv
import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import lab
import lab_mqtt_view
import log_chart
import log_data as ld
import logbook as lb
import picture
import themes
import ui_style

MAX_LANES = 8
NODE_RED_TOPIC = lab.LAB_TOPIC_PREFIX + "+/data"                    # what the standard flow in the Test lab sends, on this laptop's broker only


class LogLabScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.signals, self.live = app, {}, False
        self.empty = set()                                                    # names in the open logs that never had a reading
        self._q, self._stop, self._busy, self._new = queue.Queue(), threading.Event(), False, False
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(12, 4))
        ttk.Label(head, text="Log lab", font=(ui_style.FONT, 16)).pack(side="left")
        self.status = ttk.Label(head, text="No log open", foreground=themes.colour("muted"))
        self.status.pack(side="left", padx=14)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20, pady=2)
        self.open_btn = ttk.Button(bar, text="Open logs...", command=self.choose)
        self.live_btn = ttk.Menubutton(bar, text="Live chart")
        self.from_plc, self.from_nodered = tk.BooleanVar(self, value=False), tk.BooleanVar(self, value=False)
        self.listener, self.node_note = None, ""
        live_menu = tk.Menu(self.live_btn, tearoff=False)
        live_menu.add_checkbutton(label="Use ProtoProbe values", variable=self.from_plc, command=self.live_changed)
        live_menu.add_checkbutton(label="Use Node-RED values (Test lab)", variable=self.from_nodered, command=self.live_changed)
        self.live_btn.configure(menu=live_menu)
        self.auto_btn = ttk.Button(bar, text="Auto draw", command=self.auto)
        for b in (self.open_btn, self.live_btn, self.auto_btn):
            b.pack(side="left", padx=(0, 6))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        for text, command in (("Full view", lambda: self.chart.full()), ("Back", lambda: self.chart.back()), ("+", lambda: self.chart.zoom(0.5)), ("-", lambda: self.chart.zoom(2))):
            ttk.Button(bar, text=text, command=command, width=3 if len(text) == 1 else None).pack(side="left", padx=(0, 4))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
        self.with_scatter, self.with_batches, self.with_limits, self.with_book = (tk.BooleanVar(self, value=False) for _ in range(4))
        for text, var, command in (("Scatter", self.with_scatter, self.toggle_scatter), ("Batches", self.with_batches, self.toggle_batches), ("Limits", self.with_limits, self.toggle_limits),
                                   ("Logbook / OEE", self.with_book, self.toggle_book)):
            ttk.Checkbutton(bar, text=text, variable=var, command=command).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Clear", command=self.clear).pack(side="right")
        self.save_btn = ttk.Menubutton(bar, text="Save")
        self.save_menu = tk.Menu(self.save_btn, tearoff=False)
        self.save_menu.add_command(label="Picture of the chart...", command=self.save_picture)
        self.save_menu.add_command(label="Marks...", command=self.save_marks, state="disabled")
        self.save_btn.configure(menu=self.save_menu)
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
        self._build_book(body)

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
    def add_replay(self, signals):
        """What a flow would have sent over an old log (Ask / commands > replay): new signals, named so that they are not taken for the log itself."""
        if self._busy:
            return
        if self.live:
            self.stop_live()
        self.signals = {n: s for n, s in self.signals.items() if not n.startswith("Replay ")}
        for name, s in signals.items():
            s = s.copy()
            s.name = "Replay " + name
            self.signals[s.name] = s
        self.status.configure(text=f"{len(signals)} signals from the replay. Open logs adds the log itself.")
        self.fill()
        self.auto()
        self._refresh_side()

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
        empty = set(self.empty) if base else set()
        self.stop_live()
        known = set(base)

        def work():
            notes = []
            for p in paths:
                name = os.path.basename(p)
                self._q.put(("say", f"Reading {name}..."))
                try:
                    notes.append(f"{name}: {ld.load(p, base, lambda n, name=name: self._q.put(('say', f'Reading {name}: {n} rows')), self._stop.is_set, empty)}")
                except (OSError, ValueError, KeyError, IndexError, csv.Error) as exc:
                    notes.append(f"{name}: not read, {str(exc)[:80]}")
            self._q.put(("done", (base, notes, bool(known), empty)))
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
                self.signals, notes, more, self.empty = value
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
        self.signals, self.empty = {}, set()
        self.chart.marks, self.chart.points, self.chart.chosen, self.chart.bounds, self.chart.over = [], [], [], {}, {}
        self._show_matches([])
        self.chart.bands = []
        self.chart.show_signals([])
        self.fill()
        self._refresh_side()
        self.info.configure(text="")
        self.status.configure(text="Live: waiting for values" if self.live else "No log open")

    # ---- live ----
    def live_changed(self):
        """Collect what the running connections read, what the lab Node-RED sends, or both on one chart. The Live values screen starts and stops the reading."""
        was, self.live = self.live, self.from_plc.get() or self.from_nodered.get()
        self.live_btn.configure(text="Live: on" if self.live else "Live chart")
        if self.live and not was:
            self.clear()
        if self.from_nodered.get() and self.listener is None:
            self.listener = lab_mqtt_view.Listener()
            self.node_note = self.listener.connect("127.0.0.1", self.broker_port, NODE_RED_TOPIC) or "waiting for Node-RED"
        elif not self.from_nodered.get():
            self._stop_listening()
        if not self.live:
            self.status.configure(text="Live stopped. The readings stay on screen.")
            return
        running = any(c.thread is not None and c.thread.is_alive() for c in self.app.connections.values())
        self.plc_note = "waiting for values" if running else "press Start All on Live values first"
        self._say_live()
        if self._tick is None:
            self._tick = self.after(1000, self._live_tick)

    broker_port, plc_note, _tick = lab.MQTT_PORT, "", None

    def stop_live(self):
        if self.live:
            self.from_plc.set(False)
            self.from_nodered.set(False)
            self.live_changed()

    def _stop_listening(self):
        listener, self.listener = self.listener, None
        if listener is not None:
            threading.Thread(target=listener.disconnect, daemon=True).start()          # it may wait for the network: never on the window's own thread

    def _say_live(self):
        """What came in from each chosen source, or what it is waiting for."""
        def count(mine):
            return max((len(s.t) for n, s in self.signals.items() if n.startswith("Node-RED ") == mine), default=0)
        parts = []
        if self.from_plc.get():
            parts.append(f"{count(False)} readings" if count(False) else self.plc_note)
        if self.from_nodered.get():
            lost = "connected" not in self.node_note and self.node_note != "waiting for Node-RED"
            parts.append("Node-RED: " + (self.node_note if lost or not count(True) else f"{count(True)} messages"))
        self.status.configure(text="Live: " + "   ".join(parts))

    def _hear(self):
        """Take in what the lab broker passed on. A kept (retained) message is an old value: not drawn."""
        while self.listener is not None and not self.listener.events.empty():
            event = self.listener.events.get_nowait()
            if event[0] == "status":
                self.node_note = ("connected, waiting for the first message" if event[2] else "no MQTT broker on this laptop: press Start in Test lab" if event[1].startswith("cannot reach")
                                  else event[1])
                continue
            _kind, when, _topic, payload, _qos, retained = event
            try:
                message = json.loads(payload.decode("utf-8"))
            except (ValueError, RecursionError):
                continue
            if isinstance(message, dict) and not retained:
                self._take("Node-RED", ld.values_of(message), when)

    def feed(self, conn_name, tags, values, now=None):
        """Called by the app for every reading of a connection."""
        if self.from_plc.get():
            self._take(conn_name, {tag: values.get(tag) for tag in tags}, now or time.time())

    def _take(self, source, values, now):
        for tag, value in values.items():
            name = f"{source} {tag}"
            s = self.signals.get(name) or self.signals.setdefault(name, ld.Signal(name))
            s.add_live(now, ld.number(value))
        self._new = True

    def _live_tick(self):
        self._tick = None
        if not self.live or not self.winfo_exists():
            return
        self._hear()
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
        self._say_live()
        self._tick = self.after(1000, self._live_tick)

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
        if self.with_book.get() and self._oee_later is None:
            self._oee_later = self.after(50, self.show_oee)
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
        if self.live and self.with_book.get() and self._oee_later is None:
            self._oee_later = self.after(1000, self.show_oee)
        self.save_menu.entryconfigure("Marks...", state="normal" if self.chart.marks else "disabled")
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

    def save_picture(self, path=None):
        """The chart, the open side panel and the A / B line below it, as they are on screen."""
        if not self.chart.signals:
            self.status.configure(text="Open a log first.")
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".png", initialfile=time.strftime("chart-%Y%m%d-%H%M.png"), filetypes=[("Picture", "*.png")])
        if not path:
            return
        self.update()                                                       # the save window is gone before the picture is taken
        sides = [s for s in (self.right, self.batch_side, self.limit_side, self.book_side) if s.winfo_ismapped()]
        try:
            picture.save([[self.chart, *sides], [self.info] if self.info.cget("text") else []], path)          # not one rectangle: the signal list stays out
            self.status.configure(text=f"Picture saved: {os.path.basename(path)}")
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
        for other, frame in ((self.with_scatter, self.right), (self.with_batches, self.batch_side), (self.with_limits, self.limit_side), (self.with_book, self.book_side)):
            if other is not var and other.get():
                other.set(False)
                frame.pack_forget()
        self.chart.chosen = []

    def _refresh_side(self):
        if self.with_batches.get():
            self.toggle_batches()
        if self.with_limits.get():
            self.toggle_limits()
        self._fill_oee()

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

    # ---- logbook and OEE ----
    def _build_book(self, body):
        self.book_side = ttk.Frame(body)
        self.matches, self.entries, self._runs, self._oee_later, self._comparing, self._next_bad = [], [], {}, None, False, 0
        row = ttk.Frame(self.book_side)
        row.pack(fill="x")
        ttk.Button(row, text="Open logbook...", command=self.open_book).pack(side="left")
        self.now_btn = ttk.Button(row, text="Start now", command=self.write_now)
        self.now_btn.pack(side="left", padx=4)
        ttk.Label(row, text="Date").pack(side="left", padx=(6, 2))
        self.book_day = tk.StringVar(self)
        ttk.Entry(row, textvariable=self.book_day, width=10).pack(side="left")
        self.compare_btn = ttk.Button(row, text="Compare", command=self.compare_book, style="Accent.TButton")
        self.compare_btn.pack(side="right")
        self.book_text = tk.Text(self.book_side, height=6, width=54, wrap="none", undo=True, font=("Consolas", 9), background=themes.colour("field"), foreground=themes.colour("fg"),
                                 insertbackground=themes.colour("fg"), relief="flat", highlightthickness=1, highlightbackground=themes.colour("border"))
        self.book_text.insert("1.0", "on, off, units\n")
        self.book_text.pack(fill="x", pady=4)
        self.book_note = ttk.Label(self.book_side, text="Type or paste the logbook: one row per entry, on and off time first.", justify="left", wraplength=430)
        self.book_note.pack(fill="x")
        self.machine_row = ttk.Frame(self.book_side)
        ttk.Label(self.machine_row, text="Machine").pack(side="left")
        self.book_machine = ttk.Combobox(self.machine_row, state="readonly", width=18)
        self.book_machine.pack(side="left", padx=4)
        self.book_machine.bind("<<ComboboxSelected>>", lambda _e: self.read_book())
        figures = ttk.Frame(self.book_side)
        figures.pack(side="bottom", fill="x", pady=(4, 0))
        self.oee_pick, self.cycle = {}, tk.StringVar(self)
        for n, name in enumerate(("Running", "Count", "Reject")):
            ttk.Label(figures, text=name).grid(row=n, column=0, sticky="w")
            self.oee_pick[name] = ttk.Combobox(figures, state="readonly", width=34)
            self.oee_pick[name].grid(row=n, column=1, sticky="w", padx=4, pady=1)
            self.oee_pick[name].bind("<<ComboboxSelected>>", lambda _e: self.show_oee())
        ttk.Label(figures, text="Ideal s / part").grid(row=0, column=2, padx=(6, 2))
        box = ttk.Entry(figures, textvariable=self.cycle, width=8)
        box.grid(row=1, column=2)
        box.bind("<KeyRelease>", lambda _e: self.show_oee())
        ttk.Button(figures, text="Save...", command=self.save_book).grid(row=2, column=2)
        self.oee_note = ttk.Label(figures, text="", justify="left", wraplength=430)
        self.oee_note.grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.match_note = ttk.Label(self.book_side, text="", justify="left", wraplength=430)
        self.match_note.pack(side="bottom", fill="x")
        row = ttk.Frame(self.book_side)
        row.pack(side="bottom", fill="x", pady=2)
        self.use_btn = ttk.Button(row, text="Use for OEE", command=self.use_match, state="disabled")
        self.use_btn.pack(side="left")
        self.bad_btn = ttk.Button(row, text="Next difference", command=self.next_difference, state="disabled")
        self.bad_btn.pack(side="left", padx=4)
        hold = ttk.Frame(self.book_side)
        hold.pack(fill="both", expand=True, pady=(4, 0))
        self.match_list = ttk.Treeview(hold, columns=("fits", "signal", "match"), show="headings", selectmode="browse", height=4)
        for key, text, width in (("fits", "Fits as", 90), ("signal", "Signal and rule", 270), ("match", "Match", 60)):
            self.match_list.heading(key, text=text)
            self.match_list.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(hold, command=self.match_list.yview)
        self.match_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.match_list.pack(side="left", fill="both", expand=True)
        self.match_list.bind("<<TreeviewSelect>>", lambda _e: self._match_picked())

    def toggle_book(self):
        if not self.with_book.get():
            self.book_side.pack_forget()
            self.chart.bands, self.chart.truth = [], []
            self.chart.redraw()
            return
        self._only(self.with_book)
        self.book_side.pack(side="right", fill="both", padx=(8, 0), before=self.chart)
        if not self.book_day.get():
            times = [s.t[0] for s in self.signals.values() if s.t]
            self.book_day.set(time.strftime("%d/%m/%Y", time.localtime(min(times) + 3600 if times else None)))          # a day file often starts a few seconds before midnight
        self._fill_oee()
        if self.entries:
            self._show_bands()

    def open_book(self, path=None):
        path = path or filedialog.askopenfilename(parent=self, title="Open logbook", filetypes=[("Logbook", "*.csv *.txt *.xlsx *.xlsm"), ("All files", "*.*")])
        if not path:
            return
        try:
            rows = lb.rows_of(path)
        except Exception as exc:  # noqa: BLE001  a damaged or foreign file says so here
            self.book_note.configure(text=f"{os.path.basename(path)}: not read, {str(exc)[:80]}")
            return
        self.book_text.delete("1.0", "end")
        self.book_text.insert("1.0", "\n".join("\t".join(c.replace("\t", " ").replace("\n", " ") for c in r) for r in rows[:5000]))
        self.read_book()

    def read_book(self):
        """The text above -> entries, drawn on the chart."""
        day = lb.day_of(self.book_day.get())
        if day is None:
            self.entries = []
            self.book_note.configure(text="Type the date of the first row, for example 23/12/2026.")
            return False
        rows = lb.split(self.book_text.get("1.0", "end"))
        names = lb.machines(rows)[1]
        self.book_machine.configure(values=names)
        if names:
            self.machine_row.pack(fill="x", after=self.book_note)
            if self.book_machine.get() not in names:
                self.book_machine.set(names[0])
        else:
            self.book_machine.set("")
            self.machine_row.pack_forget()
        self.entries, note = lb.read(rows, day, self.book_machine.get())
        self.book_note.configure(text=note)
        self._show_bands()
        return bool(self.entries)

    def _show_bands(self):
        self.chart.bands = [(e.start, e.end, str(n)) for n, e in enumerate(self.entries, 1)]
        self.chart.redraw()

    def write_now(self, now=None):
        """On site: one press when the machine starts, one when it stops. Each press writes the time in the text."""
        now = now or time.time()
        text, stamp = self.book_text.get("1.0", "end").rstrip("\n"), time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        start = self.now_btn.cget("text") == "Start now"
        self.book_text.delete("1.0", "end")
        self.book_text.insert("1.0", text + ("\n" + stamp if start else ", " + stamp))
        self.book_text.see("end")
        self.now_btn.configure(text="Stop now" if start else "Start now")
        self.read_book()

    def compare_book(self):
        if self._comparing:
            return
        self._show_matches([])
        if not self.read_book():
            return
        signals = list(self.signals.values())
        nothing = lb.why_nothing(signals, self.entries)
        if nothing:
            self.match_note.configure(text=nothing)
            return
        if self.live:                                                                  # the readings go on while it compares
            signals = [s.copy() for s in signals]
        entries, answer = list(self.entries), queue.Queue()
        self._comparing = True
        self.compare_btn.configure(state="disabled")
        self.match_note.configure(text=f"Comparing {len(signals)} signals...")

        def work():
            try:
                answer.put((lb.compare(signals, entries, self._stop.is_set), ""))
            except Exception as exc:  # noqa: BLE001
                answer.put(([], f"Not compared: {exc}"))

        def wait():
            try:
                found, error = answer.get_nowait()
            except queue.Empty:
                self.after(60, wait)
                return
            self._comparing = False
            self.compare_btn.configure(state="normal")
            self._show_matches(found)
            unsure = lb.limits_of(entries, signals)
            if error or not found:
                self.match_note.configure(text=error or "No signal follows the logbook. Check the date and am / pm. " + unsure)
            else:
                weak = "" if found[0].score >= 0.75 else "Nothing fits well: check the date and am / pm. "
                self.match_note.configure(text=(weak + unsure + " Click a row to see it on the chart.").strip())
        threading.Thread(target=work, daemon=True).start()
        self.after(60, wait)

    FITS = {"run": "Running", "start": "Start of entry", "amount": "Amount"}

    def _show_matches(self, found):
        self.matches, self.chart.truth = found[:200], []
        self.match_list.delete(*self.match_list.get_children())
        for n, m in enumerate(self.matches):
            self.match_list.insert("", "end", iid=str(n), values=(self.FITS[m.kind], f"{m.signal} {m.rule}", f"{100 * m.score:.0f} %"))
        self.use_btn.configure(state="disabled")
        self.bad_btn.configure(state="disabled")
        self.match_note.configure(text="")
        self._fill_oee()

    def _match_picked(self):
        picked = self.match_list.selection()
        if not picked:
            return
        m = self.matches[int(picked[0])]
        self._next_bad = 0
        self.chart.truth = m.parts
        drawn = [s.name for s in self.chart.signals]
        if m.signal not in drawn:
            self.select([m.signal] + drawn[:3])
        self.chart.redraw()
        self.use_btn.configure(state="normal" if m.kind == "run" or m.signal in self.oee_pick["Count"].cget("values") else "disabled")
        self.bad_btn.configure(state="normal" if m.bad else "disabled")
        self.match_note.configure(text=m.note + (f". {len(m.bad)} differences." if m.bad else "."))

    def next_difference(self):
        picked = self.match_list.selection()
        bad = self.matches[int(picked[0])].bad if picked else []
        if bad:
            a, b, what = bad[self._next_bad % len(bad)]
            self._next_bad += 1
            room = max(600.0, (b - a) * 0.5)
            self.chart.view(a - room, b + room)
            self.match_note.configure(text=f"{(self._next_bad - 1) % len(bad) + 1} of {len(bad)}:  {ld.clock(a)}" + (f", {ld.length(b - a)}" if b > a else "") + f".  {what}.")

    def _fill_oee(self):
        """What can be chosen: a running rule from the comparison, an on / off signal, a limit set on the Limits panel; and every counter."""
        if not self.with_book.get():
            return
        self._runs = {f"{m.signal} {m.rule}": m.parts for m in self.matches if m.kind == "run"}
        for name in sorted(self.signals):
            s = self.signals[name]
            if len(s.t) > 2 and s.two_state() and min(s.v) < max(s.v):
                self._runs.setdefault(f"{name} is {ld.show(max(s.v))}", None)
        for name, (limit, above) in self.chart.bounds.items():
            self._runs.setdefault(f"{name} is {'above' if above else 'below'} {ld.show(limit)}", [c[:2] for c in self.chart.over.get(name, [])])
        self.oee_pick["Running"].configure(values=[""] + list(self._runs))
        counters = [""] + [n for n in sorted(self.signals) if len(self.signals[n].t) > 2 and lb.counter(self.signals[n])]
        for key in ("Count", "Reject"):
            self.oee_pick[key].configure(values=counters)
        for box in self.oee_pick.values():
            if box.get() not in box.cget("values"):
                box.set("")
        self.show_oee()

    def use_match(self):
        picked = self.match_list.selection()
        if picked:
            m = self.matches[int(picked[0])]
            self.oee_pick["Running" if m.kind == "run" else "Count"].set(f"{m.signal} {m.rule}" if m.kind == "run" else m.signal)
            self.show_oee()

    def show_oee(self):
        self._oee_later = None
        if not self.with_book.get() or not self.chart.signals:
            self.oee_figures = {}
            self.oee_note.configure(text="")
            return
        run = self.oee_pick["Running"].get()
        parts = self._runs.get(run) if run else None
        if run and parts is None:                                                      # an on / off signal, worked out when it is chosen
            s = self.signals.get(run.rsplit(" is ", 1)[0])
            top = max(s.v) if s else 0
            parts = self._runs[run] = lb.true_parts(s, [v == top for v in s.v]) if s else None
        low, high = self.chart.limits()
        picked = sorted(self.chart.points) if len(self.chart.points) == 2 else None
        a, b = picked or (low, high)
        cycle = ld.number(self.cycle.get().replace(",", "."))
        self.oee_figures = lb.oee(a, b, parts, self.signals.get(self.oee_pick["Count"].get()), self.signals.get(self.oee_pick["Reject"].get()), cycle if cycle and cycle > 0 else None)
        lines = [f"{'From A to B' if picked else 'Whole log (click two points for a part)'}: {ld.clock(a)} to {ld.clock(b)}, all of it planned time."]
        lines += [f"{name}:  {'not known' if v is None else f'{100 * v:.1f} %'}   ({how})" for name, (v, how) in self.oee_figures.items()]
        base = next((self.signals[n] for n in self.signals if run.startswith(n + " ")), None) if run else None
        unseen = lb.blind(base, a, b) if base else 0
        if unseen >= 60:
            lines.append(f"No readings for {ld.length(unseen)}: counted as not running.")
        if any(v is not None and v > 1 for v, _how in self.oee_figures.values()):
            lines.append("Above 100 %: the ideal time or the chosen signal is not right.")
        self.oee_note.configure(text="\n".join(lines))

    def save_book(self, path=None):
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile="logbook-check.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["entry", "on", "off"])
                for n, e in enumerate(self.entries, 1):
                    w.writerow([n] + ["" if t is None else time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) for t in (e.start, e.end)])
                w.writerows([[], ["fits as", "signal", "rule", "match %", "note"]])
                w.writerows([self.FITS[m.kind], m.signal, m.rule, round(100 * m.score), m.note] for m in self.matches)
                w.writerows([[], [self.oee_note.cget("text").split("\n")[0]], ["figure", "%", "how"]])
                w.writerows([name, "not known" if v is None else round(100 * v, 1), how] for name, (v, how) in self.oee_figures.items())
                w.writerows([k, box.get()] for k, box in self.oee_pick.items())
            self.status.configure(text=f"Saved: {os.path.basename(path)}")
        except OSError as exc:
            self.status.configure(text=str(exc))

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
        self._stop_listening()
        super().destroy()
