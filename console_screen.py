"""console_screen.py -- the Ask / commands screen: type a question or a reading command, see the answer. Commands run on a worker thread; the logic is in console.py."""
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import console
import logic_ai_ui
import themes
import problem_report
import ui_style
import where


class ConsoleScreen(ttk.Frame):
    def __init__(self, parent, app, host):
        super().__init__(parent)
        self.app, self.host = app, host
        self._q, self._stop, self.busy = queue.Queue(), threading.Event(), False
        self.history, self._at, self.next = [], 0, None             # next: what Enter on the empty line does, offered by the last answer
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(12, 4))
        ttk.Label(head, text="Ask / commands", font=(ui_style.FONT, 16)).pack(side="left")
        ttk.Label(head, text="Reads only", foreground=themes.colour("muted")).pack(side="left", padx=14)
        for text, command in (("Copy all", self.copy), ("Clear", self.clear)):
            ttk.Button(head, text=text, command=command).pack(side="right", padx=3)
        for word in ("help", "status", "list", "events"):
            ttk.Button(head, text=word, command=lambda w=word: self.run(w)).pack(side="right", padx=3)
        row = ttk.Frame(self)
        row.pack(side="bottom", fill="x", padx=20, pady=(4, 12))
        ttk.Label(row, text=">", font=("Consolas", 12)).pack(side="left")
        self.entry = ttk.Entry(row, font=("Consolas", 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=6)
        self.entry.bind("<Return>", lambda _e: self.run(self.entry.get()))
        self.entry.bind("<Up>", lambda _e: self._recall(-1))
        self.entry.bind("<Down>", lambda _e: self._recall(1))
        self.stop_btn = ttk.Button(row, text="Stop", command=self._stop.set, state="disabled")
        self.stop_btn.pack(side="right")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=20, pady=4)
        self.out = tk.Text(body, wrap="none", state="disabled", font=("Consolas", 10))
        bar = ttk.Scrollbar(body, command=self.out.yview)
        self.out.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.out.pack(side="left", fill="both", expand=True)
        self.say("Say what you want (scan my network, read NAME), or ask a question. help shows the commands.\nAnswers come from ProtoProbe's own help, not from an AI.")
        self.bind("<Map>", lambda e: self.entry.focus_set() if e.widget is self else None)

    def say(self, text):
        self.out.configure(state="normal")
        self.out.insert("end", str(text).rstrip() + "\n")
        if int(self.out.index("end-1c").split(".")[0]) > 5000:
            self.out.delete("1.0", "1000.0")
        self.out.see("end")
        self.out.configure(state="disabled")

    def text(self):
        return self.out.get("1.0", "end").strip()

    def run(self, line):
        line = line.strip()
        if self.busy or not line and not self.next:
            return
        offered, self.next = self.next, None
        if not line:
            if offered.startswith("open:"):
                self.app.show_screen(offered[5:])
                return
            line = offered
        self.entry.delete(0, "end")
        if not self.history or self.history[-1] != line:
            self.history.append(line)
        self._at = len(self.history)
        self.say("\n> " + line)
        if not self.host.places and hasattr(self.app, "screens"):
            self.host.places = where.collect(self.app)              # here, on the Tk thread; the answer is made on the worker
        self.busy = True
        self._stop.clear()
        self.stop_btn.configure(state="normal")
        history, answer = getattr(self.app, "history_add", lambda *_a: None), []
        program = line.lower().split()[0] in ("logic", "replay", "logbook", "owner")          # made from PLC programs, flows and logbooks: only the word is kept
        history("command", line.split()[0] if program else line)

        def work():
            def say(text):
                self._q.put(("say", text))
                if not program and len(answer) < 20:
                    answer.append(str(text))
            try:
                act = console.run(line, self.host, say, self._stop.is_set)
                history("answer", " ".join(answer))
            except Exception as exc:                      # shown, never lost in the thread
                history("failed", f"{line.split()[0]}: {type(exc).__name__}")
                self._q.put(("say", f"{type(exc).__name__}: {exc}"))
                act = None
            self._q.put(("done", act))
        threading.Thread(target=work, daemon=True).start()
        self.after(50, self._pump)

    def _pump(self):
        try:
            while True:
                kind, value = self._q.get_nowait()
                if kind == "say":
                    self.say(value)
                    continue
                self.busy = False
                self.stop_btn.configure(state="disabled")
                if value == "clear":
                    self.clear()
                elif value == "choose:replay":
                    self.after(10, self.choose_replay)
                elif value == "choose:logbook":
                    self.after(10, self.choose_book)
                elif value and value.startswith("ai:"):
                    self.open_logic(value[3:])
                elif value == "replayed":
                    got = self.host.replayed
                    self.app.screens["log_lab"].add_replay(got.signals)
                    self.say("Against the operator's logbook: type  logbook\nPress Enter to see it in Log lab.")
                    self.next = "open:log_lab"
                elif value == "report":
                    self.app.send_diagnostics()
                elif value and value.startswith("next:"):
                    self.next = value[5:]
                elif value and value.startswith("open:"):
                    self.app.show_screen(value[5:])
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if self.busy:
            self.after(50, self._pump)

    def choose_replay(self):
        """Ask for the files, then run the full command, so that it stands on the screen and can be repeated."""
        flow = filedialog.askopenfilename(parent=self, title="1 of 2: the Node-RED flow (export, JSON)", filetypes=[("Node-RED flow", "*.json"), ("All files", "*.*")])
        logs = flow and filedialog.askopenfilenames(parent=self, title="2 of 2: the gateway logs", filetypes=[("Logs", "*.csv *.json *.jsonl"), ("All files", "*.*")])
        if logs:
            self.run(" ".join(f'"{p}"' if i else f'replay "{p}"' for i, p in enumerate((flow, *logs))))

    def open_logic(self, rule):
        """The window for the AI request. Names of the open job are offered to hide; they are kept nowhere."""
        answers = getattr(self.app.screens.get("commission"), "answers", {})
        words = [w for w in problem_report.names_of([], answers)]

        def test(path, changes):
            if self.busy:
                return False
            self.say("\nThe AI's answer changes:")
            for label, sign, text in changes[:40]:
                self.say(f"  {label} {sign} {text.strip()[:140]}")
            if len(changes) > 40:
                self.say(f"  ... {len(changes) - 40} more lines")
            self.say(f"Saved as a new flow, yours is not touched: {path}")
            self.run(" ".join(f'"{a}"' if a.count('"') == 0 and "=" not in a else a for a in ["replay", path, *self.host.replay_args[1:]]).replace('"replay"', "replay", 1))
            return True
        self.logic_window = logic_ai_ui.LogicWindow(self, self.host, rule, words, lambda: os.path.join(self.host.folder(), "flows"), test)
        return self.logic_window

    def choose_book(self):
        path = filedialog.askopenfilename(parent=self, title="The operator's logbook", filetypes=[("Logbook", "*.csv *.xlsx"), ("All files", "*.*")])
        if path:
            self.run(f'logbook "{path}"')

    def _recall(self, step):
        if self.history:
            self._at = max(0, min(len(self.history), self._at + step))
            self.entry.delete(0, "end")
            self.entry.insert(0, self.history[self._at] if self._at < len(self.history) else "")
        return "break"

    def clear(self):
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        self.out.configure(state="disabled")

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.text())

    def destroy(self):
        self._stop.set()
        super().destroy()
