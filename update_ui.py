"""update_ui.py -- the "Check for updates" window: shows the installed and the newest version, and an Update now button that downloads the new
installer, checks it and starts it (it replaces the installed ProtoProbe in place, no second copy). The work runs in a thread; results come back
to the window through a queue it polls, so no Tk call is made from the thread."""
import os
import queue
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox

import themes
import updater


def friendly(exc):
    text = str(exc)
    if isinstance(exc, ValueError):
        return text
    return f"Could not reach GitHub ({text or exc.__class__.__name__}). Check this PC's internet connection (a proxy or firewall may block it)."


class UpdateWindow(tk.Toplevel):
    def __init__(self, app, current, popen=subprocess.Popen, fetch_json=None, download_fn=None):
        super().__init__(app)
        self.app, self.current, self._popen = app, current, popen
        self._fetch_json = fetch_json or updater._get_json
        self._download_fn = download_fn
        self.info = None
        self.q = queue.Queue()
        self.title("Check for updates")
        self.geometry("460x300")
        self.minsize(420, 260)
        self.transient(app)
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Installed version: v{current}").pack(anchor="w")
        self.status = ttk.Label(body, text="Checking GitHub for a newer version...", wraplength=420, justify="left")
        self.status.pack(anchor="w", pady=(8, 4))
        self.notes = tk.Text(body, height=6, wrap="word", state="disabled")
        self.bar = ttk.Progressbar(body, mode="determinate", maximum=100)
        row = ttk.Frame(body)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        self.update_btn = ttk.Button(row, text="Update now", command=self.start_update, state="disabled")
        self.update_btn.pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
        self.after(150, self._poll)
        self._run(lambda: updater.check(current, self._fetch_json), "checked")

    def _run(self, fn, tag):
        import threading

        def work():
            try:
                self.q.put((tag, fn(), None))
            except Exception as exc:                      # shown in words, never lost in the thread
                self.q.put((tag, None, exc))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                tag, value, exc = self.q.get_nowait()
                getattr(self, "_on_" + tag)(value, exc)
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def _on_checked(self, info, exc):
        if exc is not None:
            self.status.configure(text=friendly(exc), foreground=themes.colour("fail"))
            return
        if info is None:
            self.status.configure(text="You have the newest version.", foreground=themes.colour("ok"))
            return
        self.info = info
        size = f" ({updater.format_size(info['installer_size'])} to download)" if info.get("installer_size") else ""
        self.status.configure(text=f"Version {info['tag']} is available{size}.", foreground=themes.colour("warn"))
        if info["notes"]:
            self.notes.pack(fill="both", expand=True)
            self.notes.configure(state="normal")
            self.notes.insert("1.0", info["notes"])
            self.notes.configure(state="disabled")
        if updater.can_self_update():
            self.update_btn.configure(state="normal")
        else:
            self.status.configure(text=f"Version {info['tag']} is available{size}. This copy is not the installed Windows app, so it cannot update itself: "
                                       "download the installer from the Releases page (or git pull when you run from source).")

    def start_update(self):
        if not self.info:
            return
        self.update_btn.configure(state="disabled")
        self.bar.pack(fill="x", pady=6)
        self.status.configure(text="Downloading...", foreground=themes.colour("muted"))
        folder = os.path.join(tempfile.gettempdir(), "ProtoProbe-update")

        def progress(done, total):
            self.q.put(("progress", (done, total or self.info.get("installer_size") or 0), None))

        kwargs = {"download": self._download_fn} if self._download_fn else {}
        self._run(lambda: updater.download_verified(self.info, folder, progress, **kwargs), "downloaded")

    def _on_progress(self, value, exc):
        done, total = value
        self.bar.configure(value=(done * 100 / total) if total else 0)
        self.status.configure(text="Downloading... " + updater.progress_text(done, total), foreground=themes.colour("muted"))

    def _on_downloaded(self, path, exc):
        self.bar.pack_forget()
        if exc is not None:
            self.status.configure(text=friendly(exc), foreground=themes.colour("fail"))
            self.update_btn.configure(state="normal")
            return
        self.status.configure(text="Downloaded and checked against the release's checksum.", foreground=themes.colour("ok"))
        if not messagebox.askyesno("Update ProtoProbe", "ProtoProbe will close and install the new version over this one. "
                                   "Reopen it yourself once the installer finishes.\n\n"
                                   "Your connections and tags are saved automatically. Continue?", parent=self):
            self.update_btn.configure(state="normal")
            return
        try:
            self._popen(updater.installer_command(path))
        except OSError as exc2:
            self.status.configure(text=f"Could not start the installer: {exc2}", foreground=themes.colour("fail"))
            return
        self.app.closing_for_update = True                  # no question and no waiting: the installer needs the program closed
        self.app._on_close()
