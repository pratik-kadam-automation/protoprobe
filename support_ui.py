"""support_ui.py -- Help > Send diagnostics to the dashboard: shows the EXACT text that would be sent, and only a ticked "I have read it" box
enables Send. IP and MAC addresses are hidden by default. The work runs in a thread; the result comes back through a queue the window polls."""
import queue
import threading
import tkinter as tk
from tkinter import ttk

import prefs
import support_send
import themes


class SendDiagnosticsWindow(tk.Toplevel):
    def __init__(self, app, app_name, version, build_text, post=support_send._post):
        super().__init__(app)
        self.app, self.app_name, self.version, self.build_text, self._post = app, app_name, version, build_text, post
        self.q = queue.Queue()
        self.title("Send diagnostics to the dashboard")
        self.geometry("620x560")
        self.minsize(520, 460)
        self.transient(app)
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="This is exactly what will be sent: the version, this PC's network settings, the connections' settings and the last log "
                             "lines. No tag values, no passwords.", wraplength=580, justify="left").pack(anchor="w")
        self.hide = tk.BooleanVar(value=True)
        ttk.Checkbutton(body, text="Hide IP and MAC addresses (recommended)", variable=self.hide, command=self.refresh).pack(anchor="w", pady=(6, 4))
        box = ttk.Frame(body)
        box.pack(fill="both", expand=True)
        self.text = tk.Text(box, height=14, wrap="none", state="disabled")
        sb = ttk.Scrollbar(box, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        form = ttk.Frame(body)
        form.pack(fill="x", pady=(8, 0))
        ttk.Label(form, text="Dashboard address").grid(row=0, column=0, sticky="w")
        self.address = tk.StringVar(value=self._saved_address())
        ttk.Entry(form, textvariable=self.address, width=34).grid(row=0, column=1, sticky="we", padx=6, pady=2)
        ttk.Label(form, text="Support code (if you were given one)").grid(row=1, column=0, sticky="w")
        self.code = tk.StringVar()
        ttk.Entry(form, textvariable=self.code, show="*", width=34).grid(row=1, column=1, sticky="we", padx=6, pady=2)
        form.columnconfigure(1, weight=1)
        self.agree = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="I have read this text and want to send it", variable=self.agree, command=self._sync).pack(anchor="w", pady=(8, 2))
        self.status = ttk.Label(body, text="The laptop must be connected to the VPN.", foreground=themes.colour("muted"), wraplength=580, justify="left")
        self.status.pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.send_btn = ttk.Button(row, text="Send", command=self.send, state="disabled")
        self.send_btn.pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
        self.refresh()
        self.after(150, self._poll)

    def _saved_address(self):
        return prefs.load(self.app.prefs_path)["support_url"] if self.app.prefs_path else ""

    def refresh(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self.build_text(self.hide.get()))
        self.text.configure(state="disabled")
        self.agree.set(False)                              # the text changed: read it again
        self._sync()

    def _sync(self):
        self.send_btn.configure(state="normal" if self.agree.get() else "disabled")

    def send(self):
        text = self.text.get("1.0", "end").rstrip("\n")
        address, code = self.address.get(), self.code.get().strip()
        try:
            support_send.endpoint(address)
        except ValueError as exc:
            self.status.configure(text=str(exc), foreground=themes.colour("fail"))
            return
        self.send_btn.configure(state="disabled")
        self.status.configure(text="Sending...", foreground=themes.colour("muted"))

        def work():
            try:
                self.q.put(("ok", support_send.send(address, self.app_name, self.version, text, code, self._post)))
            except ValueError as exc:
                self.q.put(("fail", str(exc)))
            except Exception as exc:                        # never lost in the thread
                self.q.put(("fail", f"Unexpected error: {exc}"))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            kind, value = self.q.get_nowait()
        except queue.Empty:
            self.after(150, self._poll)
            return
        if kind == "ok":
            self.status.configure(text=f"Sent. The report number is {value}; tell the owner.", foreground=themes.colour("ok"))
            if self.app.prefs_path:                         # remember the address (not the code)
                d = prefs.load(self.app.prefs_path)
                d["support_url"] = self.address.get().strip()
                prefs.save(self.app.prefs_path, d)
        else:
            self.status.configure(text=value, foreground=themes.colour("fail"))
            self._sync()
        self.after(150, self._poll)
