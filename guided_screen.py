"""guided_screen.py -- the Guided checklist screen: one accordion (drop-down) per step with what to do, why and how, a status (pending / done / skipped) and a notes box.
The engineer decides every status; the app only shows what it noticed (guided.hints). The logic and the steps are in guided.py."""
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

import guided
import themes


def autowrap(label, parent, margin=40):
    """Make a label's wrap width follow its container, so text is never cut off at the right edge of a narrow window."""
    parent.bind("<Configure>", lambda e, l=label: l.configure(wraplength=max(200, e.width - margin)), add="+")
    return label


class GuidedScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.path = None                 # set by attach(): a plain App() in a test never reads or writes a profile
        self.state = guided.new_state()
        self.sections = {}               # step key -> dict(header, body, status_label, note, open)
        self.item_vars = {}              # (set, item) -> (BooleanVar, StringVar)
        self.hint_labels = {}
        self._clock_labels = []
        self._build()
        self.refresh()
        self.after(500, self._tick)

    def attach(self, path):
        """Remember the progress in this file: load what is there now (the app starts before the workspace folder is known)."""
        self.path = path
        self.state = guided.load(path)
        self.customer_var.set(self.state.get("customer", ""))
        self.machine_var.set(self.state.get("machine", ""))
        self.folder_label.configure(text=self.state.get("folder", ""))
        for (sk, ik), (var, nvar) in self.item_vars.items():
            it = guided.item_state(self.state, sk, ik)
            var.set(it["done"])
            nvar.set(it["note"])
        self.refresh()

    # ---- layout -------------------------------------------------------------------------------------------------------------
    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(16, 2))
        ttk.Label(head, text="Guided checklist", font=("Segoe UI", 16)).pack(side="left")
        ttk.Label(head, text=f"Guide version {guided.GUIDE_VERSION}  ({guided.GUIDE_DATE})", foreground=themes.colour("muted")).pack(side="left", padx=12)
        self.progress = ttk.Label(head, text="")
        self.progress.pack(side="right")
        autowrap(ttk.Label(self, foreground=themes.colour("muted"), justify="left",
                  text="Work down the list. Open a step to see what to do, why, and how. You decide when a step is done: the app only shows what it noticed. "
                       "Skipping a step needs a short reason."), self, 40).pack(anchor="w", padx=20)
        box = ttk.LabelFrame(self, text="Safety and rules that apply to every step")
        box.pack(fill="x", padx=20, pady=8)
        for line in guided.SAFETY_LINES + ["No dummy values: " + guided.NO_DUMMY]:
            autowrap(ttk.Label(box, text="- " + line, justify="left"), box, 30).pack(anchor="w", padx=8, pady=1)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20)
        self.next_btn = ttk.Button(bar, text="Go to the next step", command=self.open_next)
        self.next_btn.pack(side="left")
        ttk.Button(bar, text="Copy site report", command=self.copy_report).pack(side="left", padx=6)
        ttk.Button(bar, text="Save site report...", command=self.save_report).pack(side="left")
        self.msg = ttk.Label(bar, text="", foreground=themes.colour("warn"))
        self.msg.pack(side="left", padx=12)

        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True, padx=20, pady=8)
        self.canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas)
        win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))
        for s in guided.STEPS:
            self._build_step(s)

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)) if event.delta else 0, "units")

    def _build_step(self, s):
        key = s["key"]
        frame = ttk.Frame(self.inner)
        frame.pack(fill="x", pady=2)
        head = ttk.Frame(frame)
        head.pack(fill="x")
        btn = ttk.Button(head, text="+  " + s["title"], command=lambda k=key: self.toggle(k))
        btn.pack(side="left", fill="x", expand=True)
        status = ttk.Label(head, text="", width=26, anchor="e")
        status.pack(side="right", padx=8)
        body = ttk.Frame(frame, padding=(18, 6, 8, 8))
        sec = {"frame": frame, "button": btn, "body": body, "status": status, "open": False}
        self.sections[key] = sec
        autowrap(ttk.Label(body, text=s["what"], font=("Segoe UI", 10, "bold"), justify="left"), body, 40).pack(anchor="w")
        autowrap(ttk.Label(body, text="Why: " + s["why"], justify="left", foreground=themes.colour("muted")), body, 40).pack(anchor="w", pady=(2, 4))
        for line in s["how"]:
            autowrap(ttk.Label(body, text="- " + line, justify="left"), body, 40).pack(anchor="w")
        if s.get("fallback"):
            ttk.Label(body, text="If you have not found it within the first hour:", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(6, 0))
            for line in s["fallback"]:
                autowrap(ttk.Label(body, text="- " + line, justify="left"), body, 40).pack(anchor="w")
        hint = autowrap(ttk.Label(body, text="", foreground=themes.colour("accent"), justify="left"), body, 40)
        hint.pack(anchor="w", pady=(6, 0))
        self.hint_labels[key] = hint
        kind = s.get("kind")
        if kind == "clock":
            self._clock_widget(body)
        elif kind == "events":
            self._events_widget(body)
        elif kind == "folders":
            self._folders_widget(body)
        elif kind == "items":
            self._items_widget(body, s["items_key"])
        if s.get("open"):
            ttk.Button(body, text=s.get("open_label", "Open"), command=lambda sc=s["open"]: self.app.show_screen(sc)).pack(anchor="w", pady=(8, 0))
        ttk.Label(body, text="Notes:").pack(anchor="w", pady=(8, 0))
        note = tk.Text(body, height=3, width=100, wrap="word")
        note.pack(anchor="w", fill="x")
        note.bind("<KeyRelease>", lambda e, k=key, n=note: self._note_changed(k, n))
        sec["note"] = note
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(6, 0))
        ttk.Button(row, text="Mark done", command=lambda k=key: self.mark(k, "done")).pack(side="left")
        ttk.Button(row, text="Skip (needs a reason in the notes)", command=lambda k=key: self.mark(k, "skipped")).pack(side="left", padx=6)
        ttk.Button(row, text="Back to pending", command=lambda k=key: self.mark(k, "pending")).pack(side="left")

    # ---- special step widgets -----------------------------------------------------------------------------------------------
    def _clock_widget(self, body):
        lab = ttk.Label(body, text="", font=("Consolas", 40, "bold"))
        lab.pack(anchor="w", pady=(8, 0))
        ttk.Label(body, text="Hold the camera on this laptop screen for about 2 seconds at the start of each batch. The clock is this laptop's.", foreground=themes.colour("muted")).pack(anchor="w")
        self._clock_labels.append(lab)

    def _events_widget(self, body):
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(8, 0))
        self.event_note = tk.StringVar(value="")
        for what in guided.EVENT_BUTTONS:
            ttk.Button(row, text=what, command=lambda w=what: self.log_event(w)).pack(side="left", padx=2)
        r2 = ttk.Frame(body)
        r2.pack(anchor="w", pady=4)
        ttk.Label(r2, text="Short note for the next press (optional):").pack(side="left")
        ttk.Entry(r2, textvariable=self.event_note, width=50).pack(side="left", padx=6)
        self.event_list = tk.Listbox(body, height=5, width=110)
        self.event_list.pack(anchor="w", pady=4)

    def _folders_widget(self, body):
        self.customer_var = tk.StringVar(value=self.state.get("customer", ""))
        self.machine_var = tk.StringVar(value=self.state.get("machine", ""))
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(8, 0))
        ttk.Label(row, text="Customer:").pack(side="left")
        ttk.Entry(row, textvariable=self.customer_var, width=22).pack(side="left", padx=4)
        ttk.Label(row, text="Machine:").pack(side="left")
        ttk.Entry(row, textvariable=self.machine_var, width=22).pack(side="left", padx=4)
        ttk.Button(row, text="Create folders", command=self.create_folders).pack(side="left", padx=6)
        self.folder_label = ttk.Label(body, text=self.state.get("folder", ""), foreground=themes.colour("muted"), wraplength=940)
        self.folder_label.pack(anchor="w")

    def _items_widget(self, body, set_key):
        for ik, text in guided.ITEM_SETS[set_key]:
            it = guided.item_state(self.state, set_key, ik)
            var, nvar = tk.BooleanVar(value=it["done"]), tk.StringVar(value=it["note"])
            self.item_vars[(set_key, ik)] = (var, nvar)
            row = ttk.Frame(body)
            row.pack(anchor="w", fill="x", pady=1)
            ttk.Checkbutton(row, text=text, variable=var, command=lambda s=set_key, i=ik: self._item_changed(s, i)).pack(side="left")
            ttk.Label(row, text=" why missing / note:").pack(side="left")
            e = ttk.Entry(row, textvariable=nvar, width=40)
            e.pack(side="left", padx=4)
            e.bind("<KeyRelease>", lambda ev, s=set_key, i=ik: self._item_changed(s, i))

    # ---- actions ------------------------------------------------------------------------------------------------------------
    def toggle(self, key, open_=None):
        sec = self.sections[key]
        want = (not sec["open"]) if open_ is None else open_
        if want and not sec["open"]:
            sec["body"].pack(fill="x")
        elif not want and sec["open"]:
            sec["body"].pack_forget()
        sec["open"] = want
        title = guided.step(key)["title"]
        sec["button"].configure(text=("-  " if want else "+  ") + title)

    def open_next(self):
        k = guided.next_step(self.state)
        if k is None:
            self.msg.configure(text="Every step is finished. Copy or save the site report.", foreground=themes.colour("ok"))
            return
        for other in self.sections:
            self.toggle(other, open_=(other == k))
        self.update_idletasks()
        self.canvas.yview_moveto(0)
        self.canvas.yview_moveto(max(0.0, (self.sections[k]["frame"].winfo_y() - 40) / max(1, self.inner.winfo_height())))

    def mark(self, key, status):
        note = self.sections[key]["note"].get("1.0", "end").strip()
        err = guided.set_status(self.state, key, status, note)
        if err:
            self.msg.configure(text=err, foreground=themes.colour("warn"))
            return err
        self.msg.configure(text="")
        self._save()
        self.refresh()
        return None

    def _note_changed(self, key, widget):
        guided.set_note(self.state, key, widget.get("1.0", "end").strip())
        self._save()

    def _item_changed(self, set_key, item_key):
        var, nvar = self.item_vars[(set_key, item_key)]
        guided.set_item(self.state, set_key, item_key, var.get(), nvar.get())
        self._save()
        self.refresh()

    def log_event(self, what):
        ev = guided.add_event(self.state, what, self.event_note.get().strip())
        self.event_note.set("")
        self._save()
        self._fill_events()
        return ev

    def _fill_events(self):
        self.event_list.delete(0, "end")
        for e in self.state["events"][-50:]:
            self.event_list.insert("end", f"{e['clock']}  {e['what']}" + (f"  - {e['note']}" if e.get("note") else ""))
        self.event_list.see("end")

    def create_folders(self):
        base = os.path.join(os.path.dirname(self.app.workspace_file), "evidence") if getattr(self.app, "workspace_file", None) else os.path.join(os.path.expanduser("~"), "ProtoProbe-evidence")
        path, err = guided.make_folders(base, self.customer_var.get(), self.machine_var.get())
        if err:
            self.msg.configure(text=err, foreground=themes.colour("warn"))
            return err
        self.state["customer"], self.state["machine"], self.state["folder"] = self.customer_var.get(), self.machine_var.get(), path
        self.folder_label.configure(text="Created: " + path)
        self._save()
        return None

    def report(self):
        return guided.report_text(self.state)

    def copy_report(self):
        self.clipboard_clear()
        self.clipboard_append(self.report())
        self.msg.configure(text="Site report copied.", foreground=themes.colour("ok"))

    def save_report(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="site-report.txt", filetypes=[("Text", "*.txt")])
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.report())
            except OSError as e:
                messagebox.showerror("Save site report", str(e))

    def _save(self):
        if self.path and guided.save(self.path, self.state) is False and self.state.get("read_only"):
            self.msg.configure(text="This progress file is from a newer ProtoProbe: it is shown but not changed.", foreground=themes.colour("warn"))

    # ---- showing ------------------------------------------------------------------------------------------------------------
    def facts(self):
        a = self.app
        conns = list(a.connections.values())
        facts = {"connections": len(conns), "tags": any(c.tags for c in conns),
                 "polling": sum(1 for c in conns if c.thread is not None and c.thread.is_alive()), "answers_missing": None}
        try:
            import commissioning as cm
            import protoprobe
            facts["reads_ok"] = bool(protoprobe.READS_OK["seen"])
            scr = a.screens.get("commission")
            if scr is not None and getattr(scr, "answer_vars", None):
                facts["answers_missing"] = len(cm.derive(scr.collect_answers())["missing"])
        except Exception:
            facts.setdefault("reads_ok", False)
        return facts

    def refresh(self):
        done, total = guided.progress(self.state)
        self.progress.configure(text=f"{done} of {total} steps finished")
        nxt = guided.next_step(self.state)
        self.next_btn.configure(text="Go to the next step" if nxt else "All steps finished")
        for s in guided.STEPS:
            key = s["key"]
            e = self.state["steps"].get(key, {"status": "pending", "note": ""})
            word = {"pending": "pending", "done": "DONE", "skipped": "skipped"}[e["status"]]
            colour = {"pending": themes.colour("muted"), "done": themes.colour("ok"), "skipped": themes.colour("warn")}[e["status"]]
            sec = self.sections[key]
            sec["status"].configure(text=word, foreground=colour)
            cur = sec["note"].get("1.0", "end").strip()
            if cur != e["note"]:
                sec["note"].delete("1.0", "end")
                sec["note"].insert("1.0", e["note"])
        hints = guided.hints(self.facts())
        for key, label in self.hint_labels.items():
            label.configure(text=("The app noticed: " + hints[key]) if key in hints else "")
        if hasattr(self, "event_list"):
            self._fill_events()

    def _tick(self):
        try:
            text = time.strftime("%H:%M:%S")
            for lab in self._clock_labels:
                lab.configure(text=text)
            self.after(500, self._tick)
        except tk.TclError:
            return
