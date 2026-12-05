"""workflow_screen.py -- the Workflow tab: the commissioning path in order, each step showing from the app's real state whether it is done, with a button that opens the right tool.
Step 3 also gives the JSON to test here and the names-only template for the M300's own report page."""
import tkinter as tk
from tkinter import messagebox, ttk

import output_json
import themes
import wizard_path as workflow


class WorkflowScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.rows = {}
        self._build()
        self.refresh()
        self.after(2000, self._tick)

    def _build(self):
        ttk.Label(self, text="Workflow", font=("Segoe UI", 16)).pack(anchor="w", padx=20, pady=(16, 2))
        ttk.Label(self, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="The path from the first connection to the finished flow. A step turns green only when ProtoProbe can see you did it. Nothing is ticked for you, and nothing here writes to a PLC.").pack(anchor="w", padx=20)
        self.holder = ttk.Frame(self)
        self.holder.pack(fill="x", padx=20, pady=10)
        for key, title, text, button, _flag in workflow.STEPS:
            box = ttk.LabelFrame(self.holder, text=title)
            box.pack(fill="x", pady=4)
            head = ttk.Frame(box)
            head.pack(fill="x", padx=8, pady=(4, 0))
            dot = ttk.Label(head, text="o", width=2)
            dot.pack(side="left")
            detail = ttk.Label(head, text="")
            detail.pack(side="left")
            body = ttk.Frame(box)
            body.pack(fill="x", padx=8, pady=4)
            ttk.Label(body, text=text, wraplength=760, justify="left").pack(side="left", fill="x", expand=True)
            btns = ttk.Frame(body)
            btns.pack(side="right")
            ttk.Button(btns, text=button, command=lambda k=key: self.open(k)).pack(side="top", pady=1, anchor="e")
            if key == "map":
                ttk.Button(btns, text="Copy JSON to test", command=lambda: self.copy_json("values")).pack(side="top", pady=1, anchor="e")
                ttk.Button(btns, text="Copy template for the M300 report", command=lambda: self.copy_json("gateway")).pack(side="top", pady=1, anchor="e")
            if key == "fetch":
                ttk.Button(btns, text="Start All", command=lambda: self.app.screens["connections"].start_all()).pack(side="top", pady=1, anchor="e")
            self.rows[key] = (dot, detail)
        self.msg = ttk.Label(self, text="", wraplength=1000, justify="left")
        self.msg.pack(anchor="w", padx=20)

    def refresh(self):
        rows, first_open = workflow.steps_status(workflow.state_of(self.app))
        for i, (key, _title, _text, _button, done, detail) in enumerate(rows):
            dot, label = self.rows[key]
            colour = "ok" if done else ("warn" if i == first_open else "muted")
            dot.configure(foreground=themes.colour(colour))
            label.configure(text=detail, foreground=themes.colour(colour))

    def _tick(self):
        try:
            if self.winfo_ismapped():
                self.refresh()
            self.after(2000, self._tick)
        except tk.TclError:
            return

    def open(self, key):
        app = self.app
        if key == "connect":
            app.show_screen("connections")
            app.screens["connections"].open_quick_read()
        elif key in ("fetch", "map"):
            app.show_screen("live_values")
        elif key in ("roles", "flow"):
            app.show_screen("nodered")
        else:
            app.show_screen("evidence")

    def copy_json(self, mode):
        ids = self.app.screens["nodered"].ids() if "nodered" in self.app.screens else {}
        payload, warnings = output_json.build_output(ids, self.app.connections, mode)
        self.clipboard_clear()
        self.clipboard_append(output_json.to_text(payload))
        what = ("The JSON with the live values (test it here and on the dashboard)." if mode == "values" else
                "The M300 report template (deployment_id, gateway_id, data with names only). Paste it into the gateway's report page; the gateway fills the values in.")
        self.msg.configure(text=what + (" Notes: " + " ".join(warnings) if warnings else ""), foreground=themes.colour("warn" if warnings else "ok"))
        return payload, warnings
