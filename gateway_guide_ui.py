"""gateway_guide_ui.py -- the window of the gateway setup guide (Help > Gateway setup guide). Tk only; the text comes from gateway_guide.py.

It reads nothing from a PLC and changes nothing on a gateway: the engineer picks the gateway protocol and reads the steps.
"""
import tkinter as tk
from tkinter import ttk

import gateway_guide
import themes
import plc_catalog


class GatewayGuideWindow(tk.Toplevel):
    def __init__(self, master, initial=None):
        super().__init__(master)
        self.title("Gateway setup guide (PUSR M300)")
        self.geometry("820x640")
        self.minsize(560, 420)
        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(top, text="Gateway protocol (the 'Acquisition protocol' of the slave):").pack(side="left")
        keys = list(plc_catalog.GATEWAY_PROTOCOLS)
        self.choice = tk.StringVar(value=initial if initial in keys else keys[1])
        self.combo = ttk.Combobox(top, textvariable=self.choice, values=keys, state="readonly", width=28)
        self.combo.pack(side="left", padx=8)
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        ttk.Label(self, text="From screenshots of the gateway (firmware V1.1.90); not tried on a gateway. Read only: nothing here writes to a PLC.",
                  foreground=themes.colour("muted"), wraplength=780, justify="left").pack(fill="x", padx=10)
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, padx=10, pady=6)
        self.text = tk.Text(frame, wrap="word", font=("Segoe UI", 10), padx=8, pady=6)
        scroll = ttk.Scrollbar(frame, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bar, text="Copy text", command=self.copy).pack(side="left")
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        self.refresh()

    def current_text(self):
        return gateway_guide.guide_text(self.choice.get())

    def refresh(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self.current_text())
        self.text.configure(state="disabled")

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.current_text())
