"""support_ui.py -- Report a problem (a button on every screen): what went wrong in the person's words, plus the exact text that goes with it. Send needs the VPN;
Save and Copy work anywhere. Names and addresses are hidden unless the person switches that off. Sending needs a ticked "I have read it"."""
import os
import queue
import threading
import tkinter as tk
import zipfile
from tkinter import filedialog, ttk

import prefs
import support_send
import themes


class SendDiagnosticsWindow(tk.Toplevel):
    def __init__(self, app, app_name, version, build_text, post=support_send._post, has_capture=False):
        """build_text(hide, what, with_capture) -> the report."""
        super().__init__(app)
        self.app, self.app_name, self.version, self.build_text, self._post = app, app_name, version, build_text, post
        self.q = queue.Queue()
        self.title("Report a problem")
        self.geometry("680x620")
        self.minsize(560, 500)
        self.transient(app)
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="What went wrong?").pack(anchor="w")
        self.what = tk.Text(body, height=3, wrap="word")
        self.what.pack(fill="x", pady=(2, 6))
        self.what.bind("<KeyRelease>", lambda _e: self.refresh())
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.hide = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(row, text="Hide names and addresses", variable=self.hide, command=self.refresh).pack(side="left")
        self.with_capture = tk.BooleanVar(self, value=has_capture)
        box = ttk.Checkbutton(row, text="Add what the last capture showed" if has_capture else "No capture taken yet", variable=self.with_capture, command=self.refresh)
        box.pack(side="left", padx=14)
        if not has_capture:
            box.state(["disabled"])
        self.picture = None
        self.picture_btn = ttk.Button(row, text="Add picture...", command=self.add_picture)
        self.picture_btn.pack(side="right")
        ttk.Label(body, text="This is what goes with it:", foreground=themes.colour("muted")).pack(anchor="w", pady=(6, 2))
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.text = tk.Text(frame, height=12, wrap="none", state="disabled")
        sb = ttk.Scrollbar(frame, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        # asked only when needed: the address if none is remembered (or it does not answer), the code if the dashboard wants one
        self.form = ttk.Frame(body)
        self.form.pack(fill="x")
        self.form.columnconfigure(1, weight=1)
        self.address = tk.StringVar(self, value=self._saved_address())
        self.code = tk.StringVar(self)
        self.asked = set()
        self.agree = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(body, text="I have read this text and want to send it", variable=self.agree, command=self._sync).pack(anchor="w", pady=(8, 2))
        self.status = ttk.Label(body, text="Send needs the VPN. Without it, save the file and send it by mail or chat.", foreground=themes.colour("muted"), wraplength=640,
                                justify="left")
        self.status.pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.send_btn = ttk.Button(row, text="Send", command=self.send, state="disabled")
        self.send_btn.pack(side="left")
        ttk.Button(row, text="Save file...", command=self.save).pack(side="left", padx=6)
        ttk.Button(row, text="Copy", command=self.copy).pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
        self.refresh()
        self.what.focus_set()
        self.after(150, self._poll)

    def _saved_address(self):
        return prefs.dashboard_default(self.app.prefs_path)

    def _ask(self, what):
        """Show one more field: "address" or "code"."""
        if what in self.asked:
            return
        self.asked.add(what)
        label, var, row = ("Dashboard address", self.address, 0) if what == "address" else ("Support code", self.code, 1)
        ttk.Label(self.form, text=label).grid(row=row, column=0, sticky="w", pady=(6, 0))
        entry = ttk.Entry(self.form, textvariable=var, width=34, show="*" if what == "code" else "")
        entry.grid(row=row, column=1, sticky="we", padx=6, pady=(6, 0))
        entry.focus_set()

    def report(self):
        return self.text.get("1.0", "end").rstrip("\n")

    def refresh(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self.build_text(self.hide.get(), self.what.get("1.0", "end").strip(), self.with_capture.get()))
        self.text.configure(state="disabled")
        self.agree.set(False)                              # the text changed: read it again
        self._sync()

    def _sync(self):
        self.send_btn.configure(state="normal" if self.agree.get() else "disabled")

    def add_picture(self, path=None):
        """Choose one picture for the saved file, or take it out again."""
        if self.picture:
            self.picture = None
            self.picture_btn.configure(text="Add picture...")
            self.status.configure(text="Picture removed.", foreground=themes.colour("muted"))
            return
        path = path or filedialog.askopenfilename(parent=self, title="Add a picture", filetypes=[("Pictures", "*.png *.jpg *.jpeg")])
        if not path:
            return
        self.picture = path
        self.picture_btn.configure(text="Remove picture")
        self.status.configure(text=f"{os.path.basename(path)} goes with Save file only; Send carries the text. Names seen in a picture are not hidden: look at it first.",
                              foreground=themes.colour("warn"))

    def save(self, path=None):
        kind = (".zip", "Zip") if self.picture else (".txt", "Text")
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=kind[0], initialfile="protoprobe-problem" + kind[0], filetypes=[(kind[1], "*" + kind[0])])
        if not path:
            return
        try:
            if self.picture:
                with open(self.picture, "rb") as f:             # read first: a missing picture must not leave half a file
                    data = f.read()
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                    z.writestr("report.txt", self.report())
                    z.writestr("picture" + os.path.splitext(self.picture)[1].lower(), data)     # not its own name: that can hold a client's name
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.report())
            self.status.configure(text=f"Saved: {os.path.basename(path)}. Send this file by mail or chat.", foreground=themes.colour("ok"))
        except OSError as exc:
            self.status.configure(text=str(exc), foreground=themes.colour("fail"))

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.report())
        self.status.configure(text="Copied. Paste it into a mail or chat.", foreground=themes.colour("ok"))

    def send(self):
        text = self.report()
        address, code = self.address.get(), self.code.get().strip()
        try:
            support_send.endpoint(address)
        except ValueError as exc:
            self._ask("address")
            self.status.configure(text=str(exc), foreground=themes.colour("fail"))
            return
        prefs.remember_dashboard(self.app.prefs_path, address)        # typed once, even if this send fails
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
        else:
            if "support code" in value:
                self._ask("code")
            elif "address" in value:
                self._ask("address")
            self.status.configure(text=value, foreground=themes.colour("fail"))
            self._sync()
        self.after(150, self._poll)
