"""tag_check_ui.py -- the Check tags view laid over step 3: AI connection, the tag table and the text that is sent."""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import drop_client
import tag_check
import themes

COLUMNS = (("signal", "Signal", 190), ("address", "Address", 100), ("read", "Read value", 90), ("hmi", "HMI value", 90),
           ("verdict", "Verified", 270), ("note", "AI note", 300))


class TagCheckView(ttk.Frame):
    def __init__(self, parent, screen):
        super().__init__(parent)
        self.screen = screen
        self.api_factory = drop_client.Api
        self.notes, self.alias_map, self._shown = {}, {}, ""
        self._q = queue.Queue()

        top = ttk.LabelFrame(self, text="AI connection (through your dashboard)")
        top.pack(fill="x", padx=14, pady=(8, 4))
        self.address = ttk.Label(top, text="")
        self.address.pack(side="left", padx=8, pady=6)
        ttk.Button(top, text="Test connection", command=self.test).pack(side="left", padx=4)
        ttk.Button(top, text="Set up ...", command=self.set_up).pack(side="left", padx=4)
        self.msg = ttk.Label(top, text="", wraplength=520, justify="left")
        self.msg.pack(side="left", padx=8)

        ttk.Label(self, text="Only your HMI readings verify a tag. An AI note is advice: it never changes a tag.",
                  foreground=themes.colour("muted")).pack(anchor="w", padx=14)
        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x", padx=14, pady=8)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True, padx=14, pady=4)
        self.tree = ttk.Treeview(self.body, columns=[c[0] for c in COLUMNS], show="headings", height=4)
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.text = tk.Text(self.body, height=8, wrap="none", state="disabled")

        ttk.Button(bar, text="Back to readings", command=screen.hide_tag_check).pack(side="left")
        ttk.Button(bar, text="Show what is sent", command=self.show_text).pack(side="left", padx=8)
        self.agree = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="I have read it", variable=self.agree, command=self._buttons).pack(side="left")
        self.btn_send = ttk.Button(bar, text="Send for AI review", command=self.send, state="disabled")
        self.btn_send.pack(side="left", padx=8)
        ttk.Button(bar, text="Get AI notes", command=self.get_notes).pack(side="left")
        ttk.Button(bar, text="Save as file ...", command=self.save).pack(side="right")

    # ---- what is shown -----------------------------------------------------------------------
    def store(self):
        guided = getattr(self.screen.app, "screens", {}).get("guided") if self.screen.app is not None else None
        if guided is not None and guided.drop is not None:
            return guided.drop.store
        folder = os.path.dirname(getattr(self.screen.app, "workspace_file", "") or "") or "."
        return drop_client.PassStore(os.path.join(folder, drop_client.PASS_FILE))

    def refresh(self):
        cfg = self.store().load()
        base = cfg["url"] or cfg["laptop_url"]
        self.address.configure(text=base or "Not set up on this laptop")
        self.rows = tag_check.rows(self.screen)
        self.tree.delete(*self.tree.get_children())
        for r in self.rows:
            self.tree.insert("", "end", values=(r["signal"], r["address"] or "-", "-" if r["read"] is None else f"{r['read']:g}",
                                                "-" if r["hmi"] is None else f"{r['hmi']:g}", tag_check.VERDICTS[r["verdict"]], self.notes.get(r["signal"], "")))
        if self.screen.job_id is None:                 # the same id the saved job gets, so the notes still fit after a restart
            self.screen.job_id = f"job-{int(time.time() * 1000)}"
        self.body_now, self.alias_map = tag_check.payload(self.rows, self.screen.collect_answers(), tag_check.machine_ref(self.screen.job_id))
        if self._shown and self._shown != tag_check.text_of(self.body_now):
            self._hide_text()                     # the tags changed: what was read is no longer what would be sent

    def reset(self):
        self.notes = {}
        self._hide_text()
        self.msg.configure(text="")

    def _hide_text(self):
        self._shown = ""
        self.agree.set(False)
        self.text.pack_forget()
        self._buttons()

    def show_text(self):
        self.refresh()
        self._shown = tag_check.text_of(self.body_now)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self._shown)
        self.text.configure(state="disabled")
        self.text.pack(fill="both", expand=True, pady=(6, 0))
        self._buttons()

    def _buttons(self):
        self.btn_send.configure(state="normal" if self._shown and self.agree.get() else "disabled")

    def set_up(self):
        if self.screen.app is not None:
            self.screen.app.show_screen("guided")

    # ---- the calls, never on the screen's thread ----------------------------------------------
    def _run(self, work, done):
        self.msg.configure(text="Working ...", foreground=themes.colour("muted"))
        if self.screen.sync:
            done(work())
            return
        threading.Thread(target=lambda: self._q.put((done, work())), daemon=True).start()
        self.after(100, self._pump)

    def _pump(self):
        try:
            done, result = self._q.get_nowait()
        except queue.Empty:
            self.after(100, self._pump)
            return
        done(result)

    def _say(self, ok, sentence):
        self.msg.configure(text=sentence, foreground=themes.colour("accent" if ok else "warn"))

    def test(self):
        store = self.store()
        self._run(lambda: tag_check.test_connection(store, self.api_factory), lambda r: self._say(*r))

    def send(self):
        self.refresh()
        if not (self._shown and self.agree.get()):
            return
        store, body = self.store(), self.body_now
        self._run(lambda: tag_check.send(store, body, self.api_factory), lambda r: self._say(*r))

    def get_notes(self):
        self.refresh()
        store, body, aliases = self.store(), self.body_now, dict(self.alias_map)

        def done(result):
            self.notes, sentence = result
            self.refresh()
            self._say(bool(self.notes), sentence)

        self._run(lambda: tag_check.fetch_notes(store, body, aliases, self.api_factory), done)

    def save(self, path=None):
        self.refresh()
        path = path or filedialog.asksaveasfilename(title="Save the tag check", defaultextension=".json", initialfile="tag-check.json")
        if not path:
            return None
        with open(path, "w", encoding="utf-8") as f:
            f.write(tag_check.text_of(self.body_now))
        self._say(True, "Saved: " + path)
        return path
