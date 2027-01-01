"""send_check_screen.py -- the Check sent data screen: paste, open or listen to what the gateway sends, and see what the receiver will get wrong. The checks are in send_check.py.
It only reads: nothing is sent, and nothing typed here is saved."""
import json
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import lab_mqtt_view
import send_check as sc
import themes
import ui_style

WORDS = {"wrong": "Wrong", "check": "Check", "ok": "Fine"}
SHOWN = 300_000                                          # characters of a file put on the screen; the whole file is checked


class SendCheckScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.viewer = app, None
        self.messages, self.source, self.live = None, "", False       # messages of an opened file or the MQTT viewer; None: read the text box
        self.expected, self.findings = None, []
        self.last = None                                              # the messages of the last Check, for the AI connector; plain data, because it asks from another thread
        self._q, self.busy = queue.Queue(), False
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(12, 4))
        ttk.Label(head, text="Check sent data", font=(ui_style.FONT, 16)).pack(side="left")
        ttk.Label(head, text="Reads only", foreground=themes.colour("muted")).pack(side="left", padx=14)
        ttk.Button(head, text="Copy report", command=self.copy).pack(side="right")
        sent = ttk.Frame(self)
        sent.pack(fill="x", padx=20, pady=2)
        ttk.Label(sent, text="1. What is sent", width=22).pack(side="left")
        ttk.Button(sent, text="Listen to MQTT...", command=self.listen).pack(side="left")
        ttk.Button(sent, text="Open message or log...", command=self.choose).pack(side="left", padx=6)
        ttk.Label(sent, text="or paste a message or webhook request below", foreground=themes.colour("muted")).pack(side="left", padx=6)
        want = ttk.Frame(self)
        want.pack(fill="x", padx=20, pady=2)
        ttk.Label(want, text="2. What is expected", width=22).pack(side="left")
        ttk.Button(want, text="This job's pack", command=self.use_job).pack(side="left")
        ttk.Button(want, text="Open pack or tag list...", command=self.choose_expected).pack(side="left", padx=6)
        self.want_note = ttk.Label(want, text="nothing chosen: only general checks", foreground=themes.colour("muted"))
        self.want_note.pack(side="left", padx=6)
        act = ttk.Frame(self)
        act.pack(fill="x", padx=20, pady=(4, 2))
        self.check_btn = ttk.Button(act, text="Check", style="Accent.TButton", command=self.check)
        self.check_btn.pack(side="left")
        self.status = ttk.Label(act, text="", foreground=themes.colour("muted"), wraplength=850, justify="left")
        self.status.pack(side="left", padx=12)
        self.fix = ttk.Label(self, text="", wraplength=1050, justify="left")
        self.fix.pack(side="bottom", anchor="w", padx=20, pady=(2, 12))
        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=20, pady=4)
        left, right = ttk.Frame(panes), ttk.Frame(panes)
        panes.add(left, weight=2)
        panes.add(right, weight=3)
        bar = ttk.Scrollbar(left, orient="vertical")
        self.text = tk.Text(left, font=("Consolas", 10), wrap="char", width=40, height=8, undo=True, yscrollcommand=bar.set)
        bar.configure(command=self.text.yview)
        bar.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.text.tag_configure("bad", background=themes.colour("fail"), foreground="#ffffff")
        self.text.tag_configure("here", background=themes.colour("accent"), foreground="#000000")
        self.text.bind("<<Modified>>", self._typed)
        self.text.bind("<Control-Return>", lambda _e: (self.check(), "break")[1])
        self.table = ttk.Treeview(right, columns=("level", "tag", "text"), show="headings", selectmode="browse", height=8)
        for c, t, w, stretch in (("level", "Result", 65, False), ("tag", "Tag", 150, False), ("text", "What was seen", 420, True)):
            self.table.heading(c, text=t, anchor="w")
            self.table.column(c, width=w, stretch=stretch, anchor="w")
        for level, role in (("wrong", "fail"), ("check", "warn"), ("ok", "ok")):
            self.table.tag_configure(level, foreground=themes.colour(role))
        scroll = ttk.Scrollbar(right, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _e: self.picked())

    # ---- what is sent
    def _typed(self, _e=None):
        if self.text.edit_modified():
            self.messages, self.source, self.live = None, "", False            # the text was changed by hand: that is what is checked now
            self.last = None
            self.text.tag_remove("bad", "1.0", "end")
            self.text.edit_modified(False)

    def _show(self, text):
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text[:SHOWN])
        self.text.edit_modified(False)
        self.update_idletasks()                                                  # the <<Modified>> events of this insert are handled before messages is set

    def listen(self):
        if self.viewer is None or not self.viewer.win.winfo_exists():
            self.viewer = lab_mqtt_view.MqttViewer(self, topic="#", on_check=self.take)
        else:
            self.viewer.win.lift()
        return self.viewer

    def take(self, heard):
        """[(time, topic, bytes)] from the MQTT viewer."""
        messages, skipped = [], 0
        for when, topic, payload in heard:
            try:
                messages += [m._replace(when=when, topic=topic) for m in sc.parse(payload.decode("utf-8"))]
            except (sc.BadJson, UnicodeDecodeError):
                skipped += 1
        if not messages:
            self.say("None of these messages is JSON, so there is nothing to check." if heard else "No message heard yet.", "warn")
            return
        self._show("\n".join(json.dumps(m.body, ensure_ascii=False) for m in messages[-300:]) if len(messages) > 1 else json.dumps(messages[0].body, indent=2, ensure_ascii=False))
        topics = sorted({m.topic for m in messages})
        self.messages, self.live = messages, True
        self.source = f"MQTT: {', '.join(topics[:3])}{' ...' if len(topics) > 3 else ''}" + (f" ({skipped} without JSON left out)" if skipped else "")
        self.winfo_toplevel().lift()
        self.app.show_screen("send_check")
        self.check()

    def choose(self):
        path = filedialog.askopenfilename(parent=self, title="Open what was sent", filetypes=[("Messages and logs", "*.json *.jsonl *.ndjson *.csv *.txt *.log"), ("All files", "*.*")])
        if path:
            self.open(path)

    def open(self, path):
        def done(result):
            messages, text = result
            self._show(text)
            self.messages, self.source, self.live = messages, os.path.basename(path), False
            self.check()
        self._work(lambda: sc.load(path), done, f"Reading {os.path.basename(path)}...", path)

    # ---- what is expected
    def use_job(self):
        try:
            self.set_expected(sc.from_pack(self.app.screens["commission"].pack_dict()), "this job's pack")
        except (ValueError, KeyError, AttributeError):
            self.say("The open commissioning job has no tags yet. Open a pack or a tag list instead.", "warn")

    def choose_expected(self):
        path = filedialog.askopenfilename(parent=self, title="Open a commissioning pack or the receiver's tag list", filetypes=[("Pack or tag list", "*.json *.csv *.txt"), ("All files", "*.*")])
        if path:
            self.open_expected(path)

    def open_expected(self, path):
        try:
            self.set_expected(sc.load_expected(path), os.path.basename(path))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.say(f"{os.path.basename(path)}: {exc}", "fail")

    def set_expected(self, expected, name):
        self.expected = expected
        typed = sum(bool(t["type"]) for t in expected["tags"].values())
        self.want_note.configure(text=f"{name}: {len(expected['tags'])} tags, {typed} with a type", foreground=themes.colour("ok"))
        if self.messages or self.text.get("1.0", "end").strip():
            self.check()

    # ---- checking
    def say(self, text, role="muted"):
        self.status.configure(text=text, foreground=themes.colour(role))

    def plc_values(self):
        """{sent name: value} that ProtoProbe reads now; only useful beside live messages."""
        if not self.live:
            return {}
        out = {}
        for conn in self.app.connections.values():
            if getattr(conn, "status", "") == "connected":
                out.update({str(t["output"]).strip(): conn.latest_values[t["name"]] for t in conn.tags if str(t.get("output") or "").strip() and t["name"] in conn.latest_values})
        return out

    def check(self):
        self.text.tag_remove("bad", "1.0", "end")
        messages = self.messages
        if messages is None:
            try:
                messages = sc.parse(self.text.get("1.0", "end"))
            except sc.BadJson as exc:
                self._fill([])
                self.say(str(exc), "fail")
                self.text.tag_add("bad", f"{exc.line}.0", f"{exc.line}.end+1c")
                self.text.see(f"{exc.line}.0")
                return
        expected, plc = self.expected, self.plc_values()

        def done(findings):
            self.checked = self.last = messages
            self._fill(findings)
            wrong = any(f.level == "wrong" for f in findings)
            self.say((self.source + ".  " if self.source else "") + sc.summary(findings, messages, expected), "fail" if wrong else "ok")
        self._work(lambda: sc.check(messages, expected, plc), done, "Checking...")

    def _work(self, job, done, note, path=""):
        if self.busy:
            return
        self.busy = True
        self.check_btn.configure(state="disabled")
        self.say(note)

        def run():
            try:
                self._q.put((done, job()))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self._q.put((None, f"{os.path.basename(path) + ': ' if path else ''}{exc}"))
            except Exception as exc:                                                # never leave the button off
                self._q.put((None, f"Could not check this: {type(exc).__name__}: {exc}"))
        threading.Thread(target=run, daemon=True).start()
        self.after(30, self._pump)

    def _pump(self):
        try:
            done, result = self._q.get_nowait()
        except queue.Empty:
            self.after(50, self._pump)
            return
        self.busy = False
        self.check_btn.configure(state="normal")
        if done is None:
            self.say(result, "fail")
        else:
            done(result)

    def _fill(self, findings):
        self.findings = findings
        self.table.delete(*self.table.get_children())
        for i, f in enumerate(findings):
            self.table.insert("", "end", iid=str(i), values=(WORDS[f.level], f.tag, f.text), tags=(f.level,))
        self.fix.configure(text="Click a line: what to do about it is shown here, and the tag is marked in the message." if findings else "")

    def picked(self):
        chosen = self.table.selection()
        if not chosen:
            return
        f = self.findings[int(chosen[0])]
        self.fix.configure(text=f"{f.tag}: {f.text}" + (f"\n{f.fix}" if f.fix else ""))
        self.text.tag_remove("here", "1.0", "end")
        at = self.text.search(f'"{f.tag}"', "1.0", "end")
        if at:
            self.text.tag_add("here", at, f"{at}+{len(f.tag) + 2}c")
            self.text.see(at)

    def copy(self):
        if not self.findings:
            self.say("Nothing checked yet.", "warn")
            return
        self.clipboard_clear()
        self.clipboard_append(sc.report(self.findings, self.checked, self.expected, self.source))
        self.say("Report copied. It holds the tag names and IDs from the message.", "ok")
