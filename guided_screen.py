"""guided_screen.py -- the Guided checklist screen: one accordion (drop-down) per step with what to do, why and how, a status (pending / done / skipped) and a notes box.
The engineer decides every status; the app only shows what it noticed (guided.hints). The logic and the steps are in guided.py."""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import drop_client
import guided
import netcheck
import interview
import phone_server
import scrollwheel
import themes


def autowrap(label, parent, margin=40):
    """Make a label's wrap width follow its container, so text is never cut off at the right edge of a narrow window."""
    parent.bind("<Configure>", lambda e, l=label: l.configure(wraplength=max(200, e.width - margin)), add="+")
    return label


def draw_qr(canvas, text, size):
    """Draw the QR code of `text` on a Tk canvas (black squares on white, with the quiet border a scanner needs). False when the segno package is missing:
    the address is then shown as text only."""
    try:
        import segno
        rows = [list(r) for r in segno.make(text, error="m").matrix]
    except Exception:
        return False
    border = 4
    n = len(rows) + 2 * border
    cell = max(1, size // n)
    canvas.delete("all")
    canvas.configure(width=cell * n, height=cell * n)
    canvas.create_rectangle(0, 0, cell * n, cell * n, fill="white", outline="white")
    for y, r in enumerate(rows):
        for x, v in enumerate(r):
            if v:
                canvas.create_rectangle((x + border) * cell, (y + border) * cell, (x + border + 1) * cell, (y + border + 1) * cell, fill="black", outline="black")
    return True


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
        self.phone = None                # the phone page server while it runs
        self.phone_q = queue.Queue()     # the server's threads put files / events here; only _tick (the Tk thread) touches the screen
        self.drop = None                 # drop_client.Worker once a profile folder is known (attach); sends the visit to the dashboard's drop box
        self._drop_next = 0.0
        self._build()
        self.refresh()
        self.after(500, self._tick)

    def attach(self, path):
        """Remember the progress in this file: load what is there now (the app starts before the workspace folder is known)."""
        self.path = path
        self.state = guided.load(path)
        self._drop_attach(path)
        self.customer_var.set(self.state.get("customer", ""))
        self.machine_var.set(self.state.get("machine", ""))
        self.folder_label.configure(text=self.state.get("folder", ""))
        self._show_files()
        for (sk, ik), (var, nvar) in self.item_vars.items():
            it = guided.item_state(self.state, sk, ik)
            var.set(it["done"])
            nvar.set(it["note"])
        self.refresh()

    # ---- layout -------------------------------------------------------------------------------------------------------------
    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(16, 2))
        ttk.Label(head, text="Site visit", font=("Segoe UI", 16)).pack(side="left")
        ttk.Label(head, text=f"Guide version {guided.GUIDE_VERSION}  ({guided.GUIDE_DATE})", foreground=themes.colour("muted")).pack(side="left", padx=12)
        self.progress = ttk.Label(head, text="")
        self.progress.pack(side="right")
        autowrap(ttk.Label(self, foreground=themes.colour("muted"), justify="left",
                  text="Work down the list. Open a step: one line says what to do, press How? for the details. You decide when a step is done: the app only shows what it noticed. "
                       "Skipping a step needs a short reason."), self, 40).pack(anchor="w", padx=20)
        self.rules_btn = ttk.Button(self, text="Show the safety rules and the no-dummy-values rule", command=self.toggle_rules)
        self.rules_btn.pack(anchor="w", padx=20, pady=6)
        self.rules = ttk.LabelFrame(self, text="Safety and rules that apply to every step")
        for line in guided.SAFETY_LINES + ["No dummy values: " + guided.NO_DUMMY]:
            autowrap(ttk.Label(self.rules, text="- " + line, justify="left"), self.rules, 30).pack(anchor="w", padx=8, pady=1)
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
        scrollwheel.attach(self.canvas)
        for s in guided.STEPS:
            self._build_step(s)
        self.apply_palette()
        self.bind("<Map>", lambda _e: self.fill_names())

    def apply_palette(self):
        """The plain Tk canvas follows the colour scheme."""
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            canvas.configure(background=ttk.Style(self).lookup("TFrame", "background") or canvas.cget("background"))

    def fill_names(self):
        """Client and machine are typed once, on Commission machine: an empty box here takes them from there."""
        commission = getattr(self.app, "screens", {}).get("commission")
        if commission is None or not hasattr(self, "customer_var"):
            return
        answers = commission.collect_answers()
        for var, key in ((self.customer_var, "client"), (self.machine_var, "machine_name")):
            if not var.get().strip() and str(answers.get(key, "")).strip():
                var.set(str(answers[key]).strip())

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
        detail = ttk.Frame(body)
        autowrap(ttk.Label(detail, text="Why: " + s["why"], justify="left", foreground=themes.colour("muted")), detail, 40).pack(anchor="w", pady=(2, 4))
        for line in s["how"]:
            autowrap(ttk.Label(detail, text="- " + line, justify="left"), detail, 40).pack(anchor="w")
        sec["detail"], sec["detail_open"] = detail, False
        sec["how_btn"] = ttk.Button(body, text="How? (show details)", command=lambda k=key: self.toggle_detail(k))
        sec["how_btn"].pack(anchor="w", pady=(4, 0))
        hint = autowrap(ttk.Label(body, text="", foreground=themes.colour("accent"), justify="left"), body, 40)
        hint.pack(anchor="w", pady=(6, 0))
        self.hint_labels[key] = hint
        kind = s.get("kind")
        if kind == "evidence":
            self._clock_widget(body)
            self._folders_widget(body)
            self._files_widget(body)
        elif kind == "events":
            self._events_widget(body)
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

    def toggle_rules(self):
        if self.rules.winfo_manager():
            self.rules.pack_forget()
            self.rules_btn.configure(text="Show the safety rules and the no-dummy-values rule")
        else:
            self.rules.pack(fill="x", padx=20, pady=4, after=self.rules_btn)
            self.rules_btn.configure(text="Hide the safety rules")

    def toggle_detail(self, key):
        sec = self.sections[key]
        sec["detail_open"] = not sec["detail_open"]
        if sec["detail_open"]:
            sec["detail"].pack(anchor="w", fill="x", after=sec["how_btn"])
        else:
            sec["detail"].pack_forget()
        sec["how_btn"].configure(text="Hide details" if sec["detail_open"] else "How? (show details)")

    def _files_widget(self, body):
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(8, 0))
        ttk.Button(row, text="Add photos / clips / audio...", command=self.add_files).pack(side="left")
        self.files_label = ttk.Label(row, text="", foreground=themes.colour("muted"))
        self.files_label.pack(side="left", padx=10)
        autowrap(ttk.Label(body, text="The files are copied into this visit's folder on THIS PC (photos, clips, audio, logs). Nothing is uploaded to the dashboard from here.",
                           foreground=themes.colour("muted"), justify="left"), body, 40).pack(anchor="w")
        self._phone_widget(body)
        self._drop_widget(body)
        self._interview_widget(body)
        self._show_files()

    # ---- the interview list: what is still to collect on site (fixed rules, no network, no AI) ---------------------------------
    def _interview_widget(self, body):
        box = ttk.LabelFrame(body, text="Site interview list: what is still missing")
        box.pack(anchor="w", fill="x", pady=(12, 0))
        self.iv_summary = ttk.Label(box, text="", foreground=themes.colour("muted"))
        self.iv_summary.pack(anchor="w", padx=6, pady=(4, 0))
        cols = ("state", "title")
        self.iv_tree = ttk.Treeview(box, columns=cols, show="headings", height=9, selectmode="browse")
        self.iv_tree.heading("state", text="State")
        self.iv_tree.heading("title", text="To collect")
        self.iv_tree.column("state", width=110, stretch=False)
        self.iv_tree.column("title", width=520)
        self.iv_tree.pack(fill="x", padx=6, pady=4)
        self.iv_tree.bind("<<TreeviewSelect>>", lambda e: self._iv_detail())
        self.iv_detail = ttk.Label(box, text="Pick a line to see what to ask or do.", foreground=themes.colour("muted"), justify="left")
        autowrap(self.iv_detail, box, 40).pack(anchor="w", padx=6)
        row = ttk.Frame(box)
        row.pack(anchor="w", padx=6, pady=(2, 6))
        ttk.Button(row, text="Add photo / file for this line...", command=self.iv_add_files).pack(side="left")
        ttk.Button(row, text="Type the answer...", command=self.iv_type_answer).pack(side="left", padx=6)
        ttk.Button(row, text="Skip this one (give a reason)...", command=self.iv_skip).pack(side="left")
        ttk.Button(row, text="Undo skip", command=self.iv_unskip).pack(side="left", padx=6)
        self.iv_phone = ttk.Label(row, text="", foreground=themes.colour("muted"))
        self.iv_phone.pack(side="left", padx=10)
        autowrap(ttk.Label(box, text="A line turns to 'have' only when a file or note with that label is really in the visit folder. If the phone goes out of reach it keeps what it records "
                                     "and sends it later; the line ticks by itself when it arrives. Videos and files stay on this PC.",
                           foreground=themes.colour("muted"), justify="left"), box, 40).pack(anchor="w", padx=6, pady=(0, 6))
        self._iv_rows = {}
        self._iv_next = 0.0
        self._iv_refresh()

    def _iv_refresh(self):
        counts = interview.coverage(self.state.get("folder", ""))
        rows = interview.status(counts, self.state.get("interview_skipped"))
        sel = self.iv_tree.selection()
        for iid in self.iv_tree.get_children():
            self.iv_tree.delete(iid)
        word = {"have": "have", "missing": "MISSING", "skipped": "skipped"}
        for r in rows:
            self.iv_tree.insert("", "end", iid=r["key"], values=(word[r["state"]] + (f" ({r['count']})" if r["count"] else ""), r["title"]))
        self._iv_rows = {r["key"]: r for r in rows}
        if sel and sel[0] in self._iv_rows:
            self.iv_tree.selection_set(sel[0])
        self.iv_summary.configure(text=interview.summary(rows))
        srv = self.phone
        if srv is None:
            self.iv_phone.configure(text="")
        elif srv.last_contact is None:
            self.iv_phone.configure(text="Phone page is on; no phone has connected yet.")
        else:
            ago = int(max(0, time.time() - srv.last_contact))
            self.iv_phone.configure(text=("Phone in touch just now." if ago < 15 else f"Phone last in touch {ago // 60} min {ago % 60} s ago (out of reach? it keeps its recordings and sends them later)." if ago >= 60
                                          else f"Phone last in touch {ago} s ago."))

    def _iv_detail(self):
        sel = self.iv_tree.selection()
        r = self._iv_rows.get(sel[0]) if sel else None
        if r:
            self.iv_detail.configure(text=f"{r['title']}\nDo / ask: {r['ask']}\nWhy: {r['why']}" + (f"\nSkipped because: {r['reason']}" if r["state"] == "skipped" else ""))

    def _iv_label(self):
        sel = self.iv_tree.selection()
        r = self._iv_rows.get(sel[0]) if sel else None
        return (r["labels"][0], r) if r else (None, None)

    def iv_add_files(self, paths=None):
        """Copies the chosen photos / files into the visit folder named for the selected line (`<label>_<time>_<name>`), so the line turns to 'have' and the sender knows what each file is.
        Returns an error sentence, or ''."""
        label, r = self._iv_label()
        if not label:
            return "Pick a line first."
        root = self.state.get("folder", "")
        if not root:
            return "Choose or create the visit folder first (step 4)."
        if paths is None:
            from tkinter import filedialog
            paths = filedialog.askopenfilenames(parent=self, title="Photo or file for: " + r["title"])
            if not paths:
                return ""
        copied, problems = guided.import_labelled(self.state, root, list(paths), label)
        self._save()
        self._iv_refresh()
        self._drop_refresh()
        self.msg.configure(text=(f"{len(copied)} file(s) added for: {r['title']}. " if copied else "") + ("; ".join(problems)),
                           foreground=themes.colour("warn") if problems else themes.colour("ok"))
        return "; ".join(problems)

    def iv_type_answer(self, text=None):
        """A typed answer for the selected line is saved as `note_<label>_<time>.txt` in the visit folder (the phone page does the same): it counts for the line and is sent like a note."""
        label, r = self._iv_label()
        if not label:
            return "Pick a line first."
        root = self.state.get("folder", "")
        if not root:
            return "Choose or create the visit folder first (step 4)."
        if text is None:
            from tkinter import simpledialog
            text = simpledialog.askstring("Answer", r["ask"], parent=self)
        if not text or not text.strip():
            return ""
        err = guided.save_note(root, label, text)
        self._iv_refresh()
        self._drop_refresh()
        self.msg.configure(text=err or f"Answer saved for: {r['title']}.", foreground=themes.colour("warn") if err else themes.colour("ok"))
        return err

    def send_help_data(self, hide_ips=True):
        """Writes the diagnostics text (IP and MAC hidden) into the visit folder as help_<time>.txt, so the automatic sender takes it to the dashboard. For when something does not work and
        the person who runs the dashboard wants to look. Returns '' or a sentence."""
        root = self.state.get("folder", "")
        if not root:
            return "Choose or create the visit folder first (step 4)."
        try:
            folder = os.path.join(root, "logs")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "help_" + time.strftime("%H%M%S") + "_diagnostics.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.app.diagnostics_text(hide_ips=hide_ips))
        except (OSError, AttributeError) as e:
            self.msg.configure(text="Could not save the help data: " + str(e), foreground=themes.colour("warn"))
            return str(e)
        self._drop_refresh()
        self.msg.configure(text="Help data saved in the visit folder and sent with the visit (IP and MAC addresses hidden).", foreground=themes.colour("ok"))
        return ""

    def iv_skip(self, reason=None):
        sel = self.iv_tree.selection()
        if not sel:
            return "Pick a line first."
        key = sel[0]
        if reason is None:
            from tkinter import simpledialog
            reason = simpledialog.askstring("Skip", "Why can this not be collected on this visit?", parent=self)
        if not reason or not reason.strip():
            return "A skipped line needs a reason."
        self.state.setdefault("interview_skipped", {})[key] = reason.strip()
        self._save()
        self._iv_refresh()
        self._iv_detail()
        return None

    def iv_unskip(self):
        sel = self.iv_tree.selection()
        if sel and sel[0] in self.state.get("interview_skipped", {}):
            del self.state["interview_skipped"][sel[0]]
            self._save()
            self._iv_refresh()
            self._iv_detail()

    def _phone_widget(self, body):
        """Start / Stop of the phone page, its address and the QR code. The phone sends files straight into the visit folder; the laptop keeps its VPN."""
        box = ttk.Frame(body)
        box.pack(anchor="w", fill="x", pady=(10, 0))
        row = ttk.Frame(box)
        row.pack(anchor="w")
        self.phone_btn = ttk.Button(row, text="Use my phone (QR code)", command=self.phone_toggle)
        self.phone_btn.pack(side="left")
        self.phone_label = ttk.Label(row, text="", foreground=themes.colour("muted"))
        self.phone_label.pack(side="left", padx=10)
        self.phone_detail = ttk.Frame(box)              # filled while the page runs: QR code, address, hints
        autowrap(ttk.Label(box, text="The phone must be on the same Wi-Fi as this PC (or the phone's hotspot). Files go to this PC only; this PC can stay on the VPN. "
                                     "Windows may ask once to allow ProtoProbe on the network: choose Private networks.",
                           foreground=themes.colour("muted"), justify="left"), box, 40).pack(anchor="w", pady=(4, 0))

    # ---- sending the visit to the dashboard's drop box (drop_client.py): off until the person sets a pass AND presses Start sending ----
    def _drop_attach(self, state_path):
        """The visit pass lives in the person's profile next to the progress file; nothing starts sending by itself."""
        if self.drop is not None:
            self.drop.stop()
        store = drop_client.PassStore(os.path.join(os.path.dirname(state_path) or ".", drop_client.PASS_FILE))
        self.drop = drop_client.Worker(store, lambda: self.state.get("folder") if self.state.get("folder") and os.path.isdir(self.state["folder"]) else "")
        self.drop.start()
        self._drop_refresh()

    def _drop_widget(self, body):
        box = ttk.Frame(body)
        box.pack(anchor="w", fill="x", pady=(12, 0))
        ttk.Label(box, text="Send this visit to the dashboard (without the VPN)", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        self.drop_label = autowrap(ttk.Label(box, text="", justify="left"), box, 40)
        self.drop_label.pack(anchor="w", pady=(2, 4))
        row = ttk.Frame(box)
        row.pack(anchor="w")
        ttk.Button(row, text="Enrol this laptop...", command=self.drop_enrol_dialog).pack(side="left")
        ttk.Button(row, text="Set visit key...", command=self.drop_pass_dialog).pack(side="left", padx=6)
        self.drop_btn = ttk.Button(row, text="Start sending", command=self.drop_toggle)
        self.drop_btn.pack(side="left", padx=6)
        ttk.Button(row, text="Try failed ones again", command=self.drop_retry).pack(side="left")
        ttk.Button(row, text="Forget pass", command=self.drop_forget).pack(side="left", padx=6)
        ttk.Button(row, text="Phone over the internet (QR)", command=self.drop_phone_link).pack(side="left")
        ttk.Button(row, text="Send help data", command=self.send_help_data).pack(side="left", padx=6)
        ttk.Button(row, text="What is still missing?", command=self.drop_visit_review).pack(side="left", padx=6)
        ttk.Button(row, text="Ask for a review", command=self.drop_ask_review).pack(side="left")
        autowrap(ttk.Label(box, text="Sends the photos, clips, audio and logs of this visit folder, in small pieces that carry on after a break, and your event buttons. Nothing is sent "
                                     "until you press Start sending. The pass and the address come from the person who runs the dashboard.",
                           foreground=themes.colour("muted"), justify="left"), box, 40).pack(anchor="w", pady=(4, 0))

    def _drop_refresh(self):
        if self.drop is None or not hasattr(self, "drop_label"):
            return
        if self.drop.outbox is not None:                  # events pressed before a pass existed are queued now (the same event is never queued twice)
            for ev in self.state.get("events", []):
                self._drop_event(ev.get("what", ""), ev.get("note", ""), ev.get("at"))
        st = self.drop.status()
        self.drop_label.configure(text=drop_client.describe(st), foreground=themes.colour("warn") if st["blocked"] else themes.colour("muted"))
        self.drop_btn.configure(text="Pause sending" if st["enabled"] else "Start sending")

    def _drop_event(self, what, note, at=None):
        if self.drop is not None:
            try:
                self.drop.queue_event(what, note, at)
            except Exception:
                pass                                      # an event is still in the checklist; the sender must never break the screen

    def drop_set_pass(self, address, token):
        """'' when saved, else the reason in words. Setting a visit key (or an address and a pass) starts sending by itself: nothing else has to be pressed. Pause is still there."""
        if self.drop is None:
            return "The profile folder is not known yet."
        key = drop_client.parse_visit_key(token) or drop_client.parse_visit_key(address)
        if key:
            address, token = key
        try:
            url = drop_client.normalise_url(address)
        except ValueError as exc:
            return str(exc)
        token = (token or "").strip()
        if not drop_client.decode_pass(token):
            return "That does not look like a visit key (it is one long text from the dashboard's Visits page)."
        if not self.drop.store.save(url=url, token=token, enabled=True):
            return "The key could not be saved in your profile folder."
        self.drop.unblock()
        self._drop_refresh()
        return ""

    def drop_enrol(self, key, address=""):
        """'' when saved, else the reason. Enrols THIS laptop once (the key comes from the dashboard's Visits > Laptops); after that each visit folder gets its own visit by itself."""
        if self.drop is None:
            return "The profile folder is not known yet."
        got = drop_client.parse_enrol_key(key)
        if got:
            address, secret = got
        else:
            secret = (key or "").strip()
            if not secret.startswith("lk_"):
                return "That does not look like an enrolment key (one long text from the dashboard's Visits page, Laptops)."
        try:
            url = drop_client.normalise_url(address)
        except ValueError as exc:
            return str(exc)
        if not self.drop.store.save(laptop_url=url, laptop_secret=secret, token="", pass_root="", enabled=True):
            return "The key could not be saved in your profile folder."
        self._drop_refresh()
        return ""

    def drop_enrol_dialog(self):
        win = tk.Toplevel(self)
        win.title("Enrol this laptop")
        win.transient(self.winfo_toplevel())
        ttk.Label(win, text="Enrolment key (paste the one long text from the dashboard, Visits > Laptops; shown as dots):").pack(anchor="w", padx=12, pady=(12, 2))
        key = tk.StringVar()
        ttk.Entry(win, textvariable=key, width=60, show="*").pack(anchor="w", padx=12)
        ttk.Label(win, text="Only if the key has no address in it:", foreground=themes.colour("muted")).pack(anchor="w", padx=12, pady=(10, 2))
        addr = tk.StringVar(value=os.environ.get("PROTOPROBE_DROP", ""))
        ttk.Entry(win, textvariable=addr, width=60).pack(anchor="w", padx=12)
        ttk.Label(win, text="Done once, at the desk of the person who runs the dashboard. After this, every visit folder you choose opens its own visit and what you collect is sent by itself.",
                  foreground=themes.colour("muted"), justify="left", wraplength=440).pack(anchor="w", padx=12, pady=(8, 0))
        msg = ttk.Label(win, text="", foreground=themes.colour("warn"), wraplength=420, justify="left")
        msg.pack(anchor="w", padx=12, pady=(8, 0))

        def save():
            err = self.drop_enrol(key.get(), addr.get())
            if err:
                msg.configure(text=err)
            else:
                win.destroy()
        row = ttk.Frame(win)
        row.pack(anchor="e", padx=12, pady=12)
        ttk.Button(row, text="Save", command=save).pack(side="left")
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="left", padx=6)
        return win

    def drop_pass_dialog(self):
        win = tk.Toplevel(self)
        win.title("Visit key")
        win.transient(self.winfo_toplevel())
        ttk.Label(win, text="Visit key (paste the one long text from the dashboard; it is kept only in your profile):").pack(anchor="w", padx=12, pady=(12, 2))
        tok = tk.StringVar()
        ttk.Entry(win, textvariable=tok, width=60, show="*").pack(anchor="w", padx=12)
        ttk.Label(win, text="Only if you were given an address and a separate pass:", foreground=themes.colour("muted")).pack(anchor="w", padx=12, pady=(10, 2))
        addr = tk.StringVar(value=(self.drop.store.load()["url"] if self.drop else "") or os.environ.get("PROTOPROBE_DROP", ""))
        ttk.Entry(win, textvariable=addr, width=60).pack(anchor="w", padx=12)
        ttk.Label(win, text="After this, what you collect on this visit is sent to the dashboard by itself. You do not need the key to collect: everything is saved on this PC first, "
                            "so you can add the key later.", foreground=themes.colour("muted"), justify="left", wraplength=440).pack(anchor="w", padx=12, pady=(8, 0))
        msg = ttk.Label(win, text="", foreground=themes.colour("warn"), wraplength=420, justify="left")
        msg.pack(anchor="w", padx=12, pady=(8, 0))

        def save():
            err = self.drop_set_pass(addr.get(), tok.get())
            if err:
                msg.configure(text=err)
            else:
                win.destroy()
        row = ttk.Frame(win)
        row.pack(anchor="e", padx=12, pady=12)
        ttk.Button(row, text="Save", command=save).pack(side="left")
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="left", padx=6)
        return win

    def _drop_no_key_text(self):
        if self.drop is not None and self.drop.store.load()["laptop_secret"]:
            return "This laptop is enrolled: choose the visit folder first (step 4) and the visit opens by itself."
        return "Set the visit key first (Set visit key...)."

    def drop_toggle(self, confirm=None):
        """Pause or resume sending. Setting the key already starts it; resuming asks nothing."""
        if self.drop is None:
            return None
        cfg = self.drop.store.load()
        if not cfg["token"]:
            self.msg.configure(text="Set the visit key first.", foreground=themes.colour("warn"))
            return None
        if not cfg["enabled"]:
            self.drop.unblock()                                # no question: the key itself was the consent
        self.drop.store.save(enabled=not cfg["enabled"])
        self._drop_refresh()
        return not cfg["enabled"]

    def drop_retry(self):
        if self.drop is not None and self.drop.outbox is not None:
            self.drop.outbox.retry_failed()
            self.drop.unblock()
            self._drop_refresh()

    def drop_forget(self, confirm=None):
        if self.drop is None:
            return
        ask = confirm or (lambda text: messagebox.askokcancel("Forget pass", text, parent=self))
        if ask("Forget the visit key and this laptop's enrolment on this PC? What is still waiting stays in the visit folder and is not sent until you set a pass again."):
            self.drop.store.forget()
            self._drop_refresh()

    def drop_phone_link(self, show=None):
        """Asks the server for the phone's link (needs a pass and internet), in a thread; the answer is shown by _tick in a small window with a QR code. The link holds a phone token:
        it is shown only there and kept in the pass file in the profile, never in the progress file, a log or the report."""
        if self.drop is None or not self.drop.store.load()["token"]:
            self.msg.configure(text=self._drop_no_key_text(), foreground=themes.colour("warn"))
            return False
        cfg = self.drop.store.load()
        api = drop_client.Api(cfg["url"], lambda: self.drop.store.load()["token"], timeout=20)
        self.msg.configure(text="Asking the drop box for the phone link...", foreground=themes.colour("muted"))
        self._drop_show = show

        def work():
            self.phone_q.put(("phonelink",) + drop_client.phone_link(api, self.drop.store))
        threading.Thread(target=work, daemon=True).start()
        return True

    def drop_visit_review(self, show=None):
        """Asks the drop box for the review an administrator chose to share (questions and the list of what is missing, nothing else), in a thread; shown by _tick."""
        if self.drop is None or not self.drop.store.load()["token"]:
            self.msg.configure(text=self._drop_no_key_text(), foreground=themes.colour("warn"))
            return False
        cfg = self.drop.store.load()
        api = drop_client.Api(cfg["url"], lambda: self.drop.store.load()["token"], timeout=20)
        self.msg.configure(text="Asking the drop box what is still missing...", foreground=themes.colour("muted"))
        self._review_show = show

        def work():
            self.phone_q.put(("visitreview",) + drop_client.visit_review_state(api))
        threading.Thread(target=work, daemon=True).start()
        return True

    def drop_ask_review(self, note=None):
        """Leaves a request for a review at the dashboard (in a thread). A short note for the person there is optional. Nothing is read by an AI because of this: a person on the dashboard
        still looks at what would be sent first. `note` is for tests; without it a small question box asks."""
        if self.drop is None or not self.drop.store.load()["token"]:
            self.msg.configure(text="Set the visit pass first (Set visit pass...).", foreground=themes.colour("warn"))
            return False
        if note is None:
            from tkinter import simpledialog
            note = simpledialog.askstring("Ask for a review", "This only leaves a request for the person who runs the dashboard: nothing is read by an AI until they look at what\n"
                                          "was sent and decide. A short note for them is optional (up to 200 characters, no passwords):", parent=self.winfo_toplevel())
            if note is None:
                return False
        cfg = self.drop.store.load()
        api = drop_client.Api(cfg["url"], lambda: self.drop.store.load()["token"], timeout=20)
        self.msg.configure(text="Asking for a review...", foreground=themes.colour("muted"))

        def work():
            self.phone_q.put(("reviewasked",) + drop_client.ask_review(api, note))
        threading.Thread(target=work, daemon=True).start()
        return True

    def _drop_review_asked(self, text, error):
        if error:
            self.msg.configure(text="Could not ask for a review: " + error, foreground=themes.colour("warn"))
        else:
            self.msg.configure(text=text, foreground=themes.colour("ok"))

    def _drop_review_window(self, review, error, state="none"):
        if error:
            self.msg.configure(text="No review: " + error, foreground=themes.colour("warn"))
            return None
        if not review:
            extra = drop_client.REVIEW_STATES.get(state, "")
            self.msg.configure(text="No review has been shared with this laptop yet (the person who runs the dashboard shares it after reading what you sent)." + (" " + extra if extra else ""),
                               foreground=themes.colour("muted"))
            return None
        self.msg.configure(text="Review received.", foreground=themes.colour("ok"))
        if getattr(self, "_review_show", None):
            return self._review_show(review)
        win = tk.Toplevel(self)
        win.title("What is still missing")
        win.transient(self.winfo_toplevel())
        box = tk.Text(win, width=70, height=22, wrap="word")
        box.pack(padx=10, pady=10)
        lines = ["Still missing from this visit:"] + ["  - " + m for m in review["missing"]] + ["", "Questions to ask on site:"]
        lines += [f"  {i}. {q['text']}" + (f"  ({q['why']})" if q["why"] else "") for i, q in enumerate(review["questions"], 1)]
        lines += ["", "This is a suggestion from a review of what you sent, not a check of the machine. Confirm on site."]
        box.insert("1.0", "\n".join(lines))
        box.configure(state="disabled")
        return win

    def _drop_phone_window(self, url, error):
        if error:
            self.msg.configure(text="No phone link: " + error, foreground=themes.colour("warn"))
            return None
        self.msg.configure(text="Phone link ready.", foreground=themes.colour("ok"))
        if getattr(self, "_drop_show", None):
            return self._drop_show(url)
        win = tk.Toplevel(self)
        win.title("Phone over the internet")
        win.transient(self.winfo_toplevel())
        canvas = tk.Canvas(win, width=230, height=230, bg="white", highlightthickness=0)
        canvas.pack(side="left", padx=12, pady=12)
        drawn = draw_qr(canvas, url, 230)
        side = ttk.Frame(win)
        side.pack(side="left", padx=(0, 12), pady=12, anchor="n")
        ttk.Label(side, text="Scan with the phone camera." if drawn else "Open this address on the phone (no QR code available):").pack(anchor="w")
        e = ttk.Entry(side, width=46)
        e.insert(0, url)
        e.configure(state="readonly")
        e.pack(anchor="w", pady=4)
        autowrap(ttk.Label(side, text="This link is the phone's pass for this visit: do not post it anywhere. The phone saves everything on itself first and sends it to the "
                                      "server by itself, even if this PC is out of reach.", foreground=themes.colour("muted"), justify="left"), side, 30).pack(anchor="w")
        return win

    def phone_toggle(self):
        if self.phone is not None:
            self.phone_stop()
            return None
        return self.phone_start()

    def phone_start(self, port=0):
        root = self.visit_folder()
        if not root:
            self.msg.configure(text="Could not make the visit folder, so the phone page was not started.", foreground=themes.colour("warn"))
            return None
        srv = phone_server.PhoneServer(self.visit_folder,
                                       lambda dest, kind, label, size: self.phone_q.put(("file", os.path.basename(dest), kind, size)),
                                       lambda what, note, at=None: self.phone_q.put(("event", what, note, at)), port=port,
                                       skipped_fn=lambda: dict(self.state.get("interview_skipped", {})))
        try:
            srv.start()
        except OSError as exc:
            self.msg.configure(text=f"The phone page could not start: {exc}", foreground=themes.colour("warn"))
            return None
        self.phone = srv
        urls = phone_server.lan_urls(netcheck.local_adapters(), srv.port, srv.token)
        self.phone_btn.configure(text="Stop the phone page")
        self.phone_label.configure(text="running" if urls else "running, but this PC has no private network address: join the Wi-Fi first")
        for w in self.phone_detail.winfo_children():
            w.destroy()
        self.phone_detail.pack(anchor="w", pady=(6, 0))
        if urls:
            canvas = tk.Canvas(self.phone_detail, width=190, height=190, bg="white", highlightthickness=0)
            canvas.pack(side="left")
            self.qr_drawn = draw_qr(canvas, urls[0], 190)
            side = ttk.Frame(self.phone_detail)
            side.pack(side="left", padx=12, anchor="n")
            ttk.Label(side, text="Scan with the phone camera, or type:" if self.qr_drawn else "Type this on the phone (no QR code available):").pack(anchor="w")
            for u in urls:
                e = ttk.Entry(side, width=44)
                e.insert(0, u)
                e.configure(state="readonly")
                e.pack(anchor="w", pady=2)
            ttk.Label(side, text="Stop the page when the visit is over.", foreground=themes.colour("muted")).pack(anchor="w", pady=(4, 0))
        self.msg.configure(text="Phone page is on. Files from the phone land in this visit's folder.", foreground=themes.colour("ok"))
        return urls

    def phone_stop(self):
        if self.phone is not None:
            self.phone.stop()
            self.phone = None
        self._phone_drain()
        if hasattr(self, "phone_btn"):
            self.phone_btn.configure(text="Use my phone (QR code)")
            self.phone_label.configure(text="")
            self.phone_detail.pack_forget()

    def _phone_drain(self):
        """Take what the phone sent (from the server's threads) and put it in the checklist state: one place, the Tk thread."""
        changed = False
        try:
            while True:
                item = self.phone_q.get_nowait()
                if item[0] == "visitreview":
                    self._drop_review_window(item[1], item[3], item[2])
                    continue
                if item[0] == "reviewasked":
                    self._drop_review_asked(item[1], item[2])
                    continue
                if item[0] == "phonelink":
                    self._drop_phone_window(item[1], item[2])
                    continue
                if item[0] == "file":
                    _, name, kind, size = item
                    self.state.setdefault("files", []).append({"name": name, "kind": kind, "bytes": size, "at": time.time()})
                else:
                    guided.add_event(self.state, item[1], (item[2] or "") + " (from the phone)", now=item[3] if len(item) > 3 else None)
                    self._drop_event(item[1], (item[2] or "") + " (from the phone)", item[3] if len(item) > 3 else None)
                changed = True
        except queue.Empty:
            pass
        if changed:
            self._save()
            self._show_files()
            if hasattr(self, "event_list"):
                self._fill_events()

    def destroy(self):
        if self.phone is not None:
            self.phone.stop()
            self.phone = None
        if self.drop is not None:
            self.drop.stop()
            self.drop = None
        super().destroy()

    def _show_files(self):
        counts = {}
        for f in self.state.get("files", []):
            counts[f["kind"]] = counts.get(f["kind"], 0) + 1
        self.files_label.configure(text=(", ".join(f"{n} {k}" for k, n in sorted(counts.items())) + " added") if counts else "no files added yet")

    def visit_folder(self):
        """The folder of this visit: the one made by Create folders, or a default one made now."""
        if self.state.get("folder") and os.path.isdir(self.state["folder"]):
            return self.state["folder"]
        err = self.create_folders(default=True)
        return self.state.get("folder") if not err else ""

    def add_files(self, paths=None):
        from tkinter import filedialog
        if paths is None:
            paths = filedialog.askopenfilenames(title="Add photos, clips or audio", filetypes=[("Photos, video, audio", "*.jpg *.jpeg *.png *.heic *.mp4 *.mov *.avi *.mkv *.3gp *.m4a *.mp3 *.wav *.aac"), ("All files", "*.*")])
        if not paths:
            return None
        root = self.visit_folder()
        if not root:
            return "no folder"
        copied, problems, warnings = guided.import_files(self.state, root, list(paths))
        self._save()
        self._show_files()
        text = f"{len(copied)} file(s) copied to {root}." + ("".join(" " + w for w in warnings)) + ("".join(" Could not copy " + p + "." for p in problems))
        self.msg.configure(text=text, foreground=themes.colour("warn" if problems or warnings else "ok"))
        return copied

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
        self._drop_event(what, ev.get("note", "") if isinstance(ev, dict) else "", ev.get("at") if isinstance(ev, dict) else None)
        self.event_note.set("")
        self._save()
        self._fill_events()
        return ev

    def _fill_events(self):
        self.event_list.delete(0, "end")
        for e in self.state["events"][-50:]:
            self.event_list.insert("end", f"{e['clock']}  {e['what']}" + (f"  - {e['note']}" if e.get("note") else ""))
        self.event_list.see("end")

    def create_folders(self, default=False):
        base = os.path.join(os.path.dirname(self.app.workspace_file), "evidence") if getattr(self.app, "workspace_file", None) else os.path.join(os.path.expanduser("~"), "ProtoProbe-evidence")
        cust, mach = self.customer_var.get(), self.machine_var.get()
        if default and not (cust.strip() and mach.strip()):
            cust, mach = cust.strip() or "visit", mach.strip() or "machine"
        path, err = guided.make_folders(base, cust, mach)
        if err:
            self.msg.configure(text=err, foreground=themes.colour("warn"))
            return err
        self.state["customer"], self.state["machine"], self.state["folder"] = cust, mach, path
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
            self._phone_drain()
            if time.time() >= self._drop_next:
                self._drop_next = time.time() + 3
                self._drop_refresh()
            if hasattr(self, "iv_tree") and time.time() >= self._iv_next:
                self._iv_next = time.time() + 3
                self._iv_refresh()
            self.after(500, self._tick)
        except tk.TclError:
            return
