"""connector_ui.py -- the AI button at the top right: switch it on for a visit, see every question and answer, stop one, allow a program to open, and copy the lines for the AI application."""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import codex_setup
import connector
import problem_report
import themes


APPS = {  # name: (form of the lines, where they go)
    "Claude Desktop": ("json", "Settings > Developer > Edit Config, paste it into the file (keep other entries under mcpServers), save, and start Claude again."),
    "ChatGPT desktop app": ("toml", "paste it at the end of the file .codex\\config.toml in your user folder, save, and start ChatGPT again. Or Settings > MCP servers > Add server > STDIO with the same command. Then use Work or Codex inside that app: its plain Chat, and ChatGPT in the browser, cannot do this."),
    "Gemini CLI": ("json", "paste it into the file .gemini\\settings.json in your user folder (keep other entries), save, and start it again. The Gemini app (Customise > Connectors > Custom) takes only an https address, so it cannot do this."),
    "Another application": ("json", "Add a local MCP server (STDIO) with this command. An AI that only takes web addresses cannot use it."),
}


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
        ttk.Button(row, text="Set up ChatGPT", command=self.set_up_chatgpt).pack(side="right")
        setup = ttk.Menubutton(row, text="Other AI")
        menu = tk.Menu(setup, tearoff=False)
        for name in APPS:
            menu.add_command(label=name, command=lambda n=name: self.copy_setup(n))
        setup.configure(menu=menu)
        setup.pack(side="right", padx=6)
        ttk.Button(row, text="Report a problem", command=app.send_diagnostics).pack(side="right")
        ttk.Label(self, wraplength=860, justify="left", foreground=themes.colour("muted"), text=(
            "Your own AI can then search the network, find out why a PLC does not connect, look for tags and read values. It cannot write to a PLC or change a setting. It opens PLC software only after you press the button here. Tags that match the maker's register list are saved in ProtoProbe by themselves; for others it asks here. "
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
        self.ask_bar = ttk.Frame(self)
        self.ask_bar.pack(fill="x", **pad)
        self.asked, self.ask_row = None, None
        self.sample_row = ttk.Frame(self)
        self.sample_row.pack(fill="x", **pad)
        self.sample_label, self.sample_stop = ttk.Label(self.sample_row, text=""), ttk.Button(self.sample_row, text="Stop recording", command=link.work.stop_samples)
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
        link.work.allow, self.closed = self.allow, False
        self.show_state()
        self._pump()

    def destroy(self):
        self.link.on_event = lambda *_a: None
        self.link.work.allow, self.closed = (lambda *_a, **_k: None), True
        super().destroy()

    def _pump(self):
        try:
            while True:
                kind, text = self.q.get_nowait()
                if kind == "allow":
                    self.show_question(text)
                    continue
                self.say(("\n" + time.strftime("%H:%M:%S  ") if kind == "ask" else "") + text, kind)
                self.stop_btn.configure(state="normal" if kind == "ask" or self.asked else "disabled")
        except queue.Empty:
            pass
        if self.asked and self.asked["done"].is_set():
            self.hide_question()
        self.show_sample()
        self.after(150, self._pump)

    def show_sample(self):
        s = next((s for s in list(self.link.work.samples.values()) if s.running), None)
        if s:
            self.sample_label.configure(text=f"Recording {len(s.tags)} tags of {s.name}: {s.left() // 60}:{s.left() % 60:02d} to go")
        if bool(s) != bool(self.sample_label.winfo_manager()):
            for w, side in ((self.sample_label, "left"), (self.sample_stop, "right")):
                w.pack(side=side, pady=(8, 0)) if s else w.pack_forget()
            if not s:
                self.sample_row.configure(height=1)
                last = max(self.link.work.samples.values(), key=lambda x: x.path, default=None)
                if last:
                    self.say(f"Recorded {last.rows} readings of {last.name}: {last.path}" + (f" ({last.failed} with a value missing)" if last.failed else ""))

    # ---- may this program open? ----
    def allow(self, question, stopped, seconds=60, yes="Open", run=None):
        """Called from the connector's thread; waits for the button. True, False, or None without an answer."""
        q = {"text": question, "yes": yes, "run": run, "answer": None, "done": threading.Event()}
        self.q.put(("allow", q))
        end = time.time() + seconds
        while time.time() < end and not stopped() and not self.closed and not q["done"].wait(0.1):
            pass
        q["done"].set()
        return q["answer"]

    def show_question(self, q):
        self.hide_question()
        self.asked, self.ask_row = q, ttk.Frame(self.ask_bar)
        self.ask_row.pack(fill="x", pady=(8, 0))
        ttk.Label(self.ask_row, text=q["text"], foreground=themes.colour("warn"), wraplength=640, justify="left").pack(side="left")
        ttk.Button(self.ask_row, text="No", command=lambda: self.reply(False)).pack(side="right")
        ttk.Button(self.ask_row, text=q["yes"], command=lambda: self.reply(True), style="Accent.TButton").pack(side="right", padx=6)
        self.lift()
        self.bell()

    def reply(self, yes):
        if self.asked and not self.asked["done"].is_set():
            self.asked["answer"] = yes
            if yes and self.asked["run"]:
                self.asked["run"]()                                      # here, because it changes screens
            self.asked["done"].set()
        self.hide_question()

    def hide_question(self):
        if self.ask_row is not None:
            self.ask_row.destroy()
            self.ask_bar.configure(height=1)
        self.asked = self.ask_row = None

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

    def setup(self, kind="json"):
        here = os.path.dirname(os.path.abspath(__file__))
        if getattr(sys, "frozen", False):
            return connector.setup_text(os.path.join(os.path.dirname(sys.executable), "protoprobe-connector.exe"), kind=kind)
        python = os.path.join(os.path.dirname(sys.executable), "python.exe") if sys.executable.lower().endswith("pythonw.exe") else sys.executable
        return connector.setup_text("", python, os.path.join(here, "protoprobe_connector.py"), kind)

    def set_up_chatgpt(self):
        try:
            done, text = codex_setup.set_up(self.setup("toml"))
        except OSError as exc:
            done, text = False, f"ChatGPT's settings file could not be written, nothing was changed: {exc}"
        self.say(text, "" if done else "failed")

    def copy_setup(self, name="Claude Desktop"):
        kind, where = APPS[name]
        self.clipboard_clear()
        self.clipboard_append(self.setup(kind))
        self.say(f"Copied. {name}: {where} Needed once per laptop.{'' if name.startswith('ChatGPT') else ' Not yet tried with this application.'}" if name != "Another application" else f"Copied. {where}")

    def open_logs(self):
        os.makedirs(self.link.log_folder, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(self.link.log_folder)
