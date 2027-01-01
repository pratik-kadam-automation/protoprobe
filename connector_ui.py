"""connector_ui.py -- Help > AI connector: switch it on for a visit, see every question and answer, stop one, and copy the lines for the AI application."""
import os
import queue
import sys
import time
import tkinter as tk
from tkinter import filedialog, ttk

import connector
import problem_report
import themes


class ConnectorWindow(tk.Toplevel):
    """Closing the window leaves the connector on; the status bar says so. Quitting ProtoProbe switches it off."""

    def __init__(self, app, link):
        super().__init__(app)
        self.app, self.link, self.q = app, link, queue.Queue()
        self.title("AI connector")
        self.geometry("900x640")
        self.minsize(720, 480)
        pad = {"padx": 14}
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(12, 4), **pad)
        self.switch = ttk.Button(row, text="Switch on", command=self.toggle, style="Accent.TButton", width=12)
        self.switch.pack(side="left")
        self.state_label = ttk.Label(row, text="")
        self.state_label.pack(side="left", padx=10)
        ttk.Button(row, text="Open log folder", command=self.open_logs).pack(side="right")
        ttk.Button(row, text="Copy setup for the AI application", command=self.copy_setup).pack(side="right", padx=6)
        ttk.Label(self, wraplength=860, justify="left", foreground=themes.colour("muted"), text=(
            "Your own AI can then search the network, find out why a PLC does not connect, look for tags and read values. It cannot write to a PLC or change a setting. "
            "PLC programs, Node-RED code and captures stay in ProtoProbe: only findings go out. Tag names, comments and values do go to the company of that AI, so the client should agree. "
            "An AI that can open files on this laptop by itself can still read them without ProtoProbe.")).pack(anchor="w", **pad)
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(8, 0), **pad)
        self.hide_ip = tk.BooleanVar(self, value=True)
        self.ip_box = ttk.Checkbutton(row, text="Hide addresses", variable=self.hide_ip)
        self.ip_box.pack(side="left")
        ttk.Label(row, text="Hide these names (comma between):").pack(side="left", padx=(14, 4))
        self.names = ttk.Entry(row)
        self.names.insert(0, ", ".join(problem_report.names_of([], getattr(app.screens.get("commission"), "answers", {}))))
        self.names.pack(side="left", fill="x", expand=True)
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(8, 0), **pad)
        ttk.Button(row, text="Gateway flow...", command=self.choose_flow).pack(side="left")
        self.flow_label = ttk.Label(row, text="", foreground=themes.colour("muted"))
        self.flow_label.pack(side="left", padx=8)
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(10, 2), **pad)
        ttk.Label(row, text="Questions and what went out").pack(side="left")
        self.stop_btn = ttk.Button(row, text="Stop this question", command=link.stop_question, state="disabled")
        self.stop_btn.pack(side="right")
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, pady=(0, 12), **pad)
        bar = ttk.Scrollbar(box)
        self.out = tk.Text(box, wrap="word", state="disabled", font=("Consolas", 10), yscrollcommand=bar.set)
        bar.configure(command=self.out.yview)
        bar.pack(side="right", fill="y")
        self.out.pack(side="left", fill="both", expand=True)
        for tag, role in (("ask", "accent"), ("failed", "warn")):
            self.out.tag_configure(tag, foreground=themes.colour(role))
        link.on_event = lambda kind, text: self.q.put((kind, text))
        self.show_state()
        self._pump()

    def destroy(self):
        self.link.on_event = lambda *_a: None
        super().destroy()

    def _pump(self):
        try:
            while True:
                kind, text = self.q.get_nowait()
                self.say(("\n" + time.strftime("%H:%M:%S  ") if kind == "ask" else "") + text, kind)
                self.stop_btn.configure(state="normal" if kind == "ask" else "disabled")
        except queue.Empty:
            pass
        self.after(150, self._pump)

    def say(self, text, tag=""):
        self.out.configure(state="normal")
        self.out.insert("end", text.rstrip() + "\n", tag)
        if int(self.out.index("end-1c").split(".")[0]) > 5000:
            self.out.delete("1.0", "1000.0")
        self.out.see("end")
        self.out.configure(state="disabled")

    def show_state(self):
        on = self.link.on
        self.switch.configure(text="Switch off" if on else "Switch on")
        self.state_label.configure(text="On until you switch it off or close ProtoProbe" if on else "Off", foreground=themes.colour("ok" if on else "muted"))
        for w in (self.ip_box, self.names):
            w.configure(state="disabled" if on else "normal")
        flow = self.app.connector_flow
        self.flow_label.configure(text=os.path.basename(flow) if flow else "none chosen (only for questions about the gateway)")
        self.app.show_connector_state()

    def toggle(self):
        try:
            if self.link.on:
                self.link.stop()
                self.say("Switched off. Log: " + self.link.log_path)
            else:
                self.link.start(connector.Mask(self.names.get().split(","), self.hide_ip.get()))
                self.say("Switched on. In the AI application ask for example: use ProtoProbe, why does the PLC not connect?")
        except OSError as exc:
            self.say(f"It could not be switched: {exc}", "failed")
        self.show_state()

    def choose_flow(self):
        path = filedialog.askopenfilename(parent=self, title="The Node-RED flow (export, JSON)", filetypes=[("Node-RED flow", "*.json"), ("All files", "*.*")])
        if path:
            self.app.connector_flow = path
            self.show_state()

    def setup(self):
        here = os.path.dirname(os.path.abspath(__file__))
        if getattr(sys, "frozen", False):
            return connector.setup_text(os.path.join(os.path.dirname(sys.executable), "protoprobe-connector.exe"))
        python = os.path.join(os.path.dirname(sys.executable), "python.exe") if sys.executable.lower().endswith("pythonw.exe") else sys.executable
        return connector.setup_text("", python, os.path.join(here, "protoprobe_connector.py"))

    def copy_setup(self):
        self.clipboard_clear()
        self.clipboard_append(self.setup())
        self.say("Copied. Claude Desktop: Settings > Developer > Edit Config, paste it into the file (keep other entries under mcpServers), save, and start Claude again. "
                 "Needed once per laptop. Another AI application: add a local MCP server with the same command.")

    def open_logs(self):
        os.makedirs(self.link.log_folder, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(self.link.log_folder)
