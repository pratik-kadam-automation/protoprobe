"""logic_ai_ui.py -- the window of Ask / commands > logic: the rule in plain words -> a request to read and copy -> the AI's answer pasted back -> tested on the old log.
No AI is called from here and nothing is sent."""
import json
import tkinter as tk
from tkinter import ttk

import logic_ai
import themes


class LogicWindow:
    def __init__(self, parent, host, rule, hide, folder, test):
        """host: console.Host with a replay in it. hide: words to take out. folder() -> where tested flows are kept. test(path) runs the replay of a new flow."""
        self.host, self.folder, self.test, self.back, self.flow, self.base = host, folder, test, {}, None, ""
        win = self.win = tk.Toplevel(parent)
        win.title("Logic with an AI")
        win.geometry("980x720")
        win.minsize(760, 560)
        pad = {"padx": 14}
        ttk.Label(win, text="1. The rule, in your own words").pack(anchor="w", pady=(10, 2), **pad)
        row = ttk.Frame(win)
        row.pack(fill="x", **pad)
        self.rule = ttk.Entry(row)
        self.rule.insert(0, rule)
        self.rule.pack(side="left", fill="x", expand=True)
        self.rule.bind("<Return>", lambda _e: self.make())
        ttk.Button(row, text="Make the request", command=self.make).pack(side="left", padx=(6, 0))
        row = ttk.Frame(win)
        row.pack(fill="x", pady=(6, 0), **pad)
        ttk.Label(row, text="Also hide these names (comma between):").pack(side="left")
        self.hide = ttk.Entry(row)
        self.hide.insert(0, ", ".join(hide))
        self.hide.pack(side="left", fill="x", expand=True, padx=6)
        row = ttk.Frame(win)
        row.pack(fill="x", pady=(10, 2), **pad)
        ttk.Label(row, text="2. Read it: this leaves the laptop when you paste it into the AI").pack(side="left")
        self.copy_btn = ttk.Button(row, text="Copy", command=self.copy, state="disabled", style="Accent.TButton")
        self.copy_btn.pack(side="right")
        self.asked = self._text(win, 12)
        row = ttk.Frame(win)
        row.pack(fill="x", pady=(10, 2), **pad)
        ttk.Label(row, text="3. Paste the AI's whole answer").pack(side="left")
        self.test_btn = ttk.Button(row, text="Test it on the log", command=self.take, state="disabled", style="Accent.TButton")
        self.test_btn.pack(side="right")
        ttk.Button(row, text="Paste", command=self.paste).pack(side="right", padx=6)
        self.answer = self._text(win, 7)
        self.note = ttk.Label(win, text="", wraplength=920, justify="left", foreground=themes.colour("muted"))
        self.note.pack(anchor="w", pady=(4, 12), **pad)
        if rule:
            self.make()
        else:
            self.rule.focus_set()

    def _text(self, parent, height):
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True, padx=14)
        bar = ttk.Scrollbar(box)
        text = tk.Text(box, height=height, wrap="word", font=("Consolas", 10), yscrollcommand=bar.set, undo=True)
        bar.configure(command=text.yview)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return text

    def say(self, text, role="muted"):
        self.note.configure(text=text, foreground=themes.colour(role))

    def make(self):
        h = self.host
        try:
            self.base = h.replay_args[0]
            with open(self.base, encoding="utf-8-sig") as f:
                self.flow = json.load(f)
            text = logic_ai.request(self.rule.get(), self.flow, h.replayed.points, h.log_columns, h.compared, h.differences)
            text, self.back = logic_ai.hide(text, self.hide.get().split(","))
        except (OSError, ValueError) as exc:
            self.say(str(exc), "fail")
            return
        self.asked.delete("1.0", "end")
        self.asked.insert("1.0", text)
        self.copy_btn.configure(state="normal")
        self.test_btn.configure(state="normal")
        hidden = ", ".join(sorted(set(self.back.values()))[:12])
        self.say((f"Hidden: {hidden}. " if hidden else "Nothing was hidden. ") + "People or company names in the code's comments are not found by themselves: look for them, add them above and make the request again.")

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.asked.get("1.0", "end-1c"))
        self.say("Copied. Paste it into the AI, then paste its whole answer below.", "ok")

    def paste(self):
        try:
            text = self.win.clipboard_get()
        except tk.TclError:
            self.say("The clipboard has no text.", "warn")
            return
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", text)

    def take(self):
        try:
            codes = logic_ai.read_answer(logic_ai.show_again(self.answer.get("1.0", "end-1c"), self.back), logic_ai.labels(self.flow))
            new, changes = logic_ai.apply(self.flow, codes)
            path = logic_ai.save(new, self.folder(), self.base)
        except (OSError, ValueError) as exc:
            self.say(str(exc), "fail")
            return
        if self.test(path, changes) is False:
            self.say("Ask / commands is still busy. Press Stop there, or wait.", "warn")
            return
        self.win.destroy()
