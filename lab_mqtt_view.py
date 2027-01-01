"""lab_mqtt_view.py -- an MQTT viewer window: connect to any broker, subscribe, read every message in full. It SUBSCRIBES ONLY: nothing here can publish.
Passwords and certificate paths are kept only while the window is open; nothing is written to disk.

It also runs on its own, beside ProtoProbe:  python lab_mqtt_view.py [host [port [topics]]]"""
import json
import os
import queue
import secrets
import sys
import time
import tkinter as tk
from tkinter import filedialog, ttk

import themes

MAX_MESSAGES = 500
MAX_SHOWN = 200000                                       # characters of one message put on screen


def pretty(payload):
    """A message's bytes -> the text to show: indented JSON, else the text, else hex."""
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return "(not text, shown as hex)\n" + payload[:MAX_SHOWN // 3].hex(" ")
    try:
        text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except (ValueError, RecursionError):
        pass
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN] + "\n... (cut: %d characters in all)" % len(text)


class Listener:
    """One subscribe-only connection. What happens arrives on .events: ('status', text, connected) and ('message', time, topic, payload, qos, retained)."""

    def __init__(self, client_factory=None):
        self.factory = client_factory
        self.client = None
        self.events = queue.Queue(maxsize=5000)
        self.dropped = 0

    def _put(self, *event):
        try:
            self.events.put_nowait(event)
        except queue.Full:
            self.dropped += 1

    def connect(self, host, port, topics, username="", password="", tls=False, ca="", cert="", key="", client_id=""):
        """-> error text, or None once the connection attempt has started."""
        self.disconnect()
        host, topics = host.strip(), [t.strip() for t in topics.split(",") if t.strip()]
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = 0
        if not host or not 0 < port < 65536:
            return "give the broker's address and a port from 1 to 65535"
        if not topics:
            return "give a topic to subscribe to, for example protoprobe-lab/# (several: separate with commas)"
        for label, path in (("CA certificate", ca), ("client certificate", cert), ("private key", key)):
            if path and not os.path.isfile(path):
                return "the %s file is not there: %s" % (label, path)
        cid = client_id.strip() or "protoprobe-view-" + secrets.token_hex(4)          # random: a copy of a device's ID would disconnect that device
        try:
            if self.factory:
                client = self.factory(cid)
            else:
                import paho.mqtt.client as mqtt
                api = getattr(mqtt, "CallbackAPIVersion", None)
                client = mqtt.Client(api.VERSION2, client_id=cid) if api else mqtt.Client(client_id=cid)
            if username:
                client.username_pw_set(username, password or None)
            if tls or ca or cert:
                client.tls_set(ca_certs=ca or None, certfile=cert or None, keyfile=key or None)

            def on_connect(c, userdata, flags, rc, *more):
                if c is not self.client:
                    return
                if getattr(rc, "is_failure", rc != 0):
                    self._put("status", "the broker refused the connection: %s" % rc, False)
                    return
                for t in topics:
                    c.subscribe(t)
                self._put("status", "connected to %s:%d, listening on %s" % (host, port, ", ".join(topics)), True)

            def on_disconnect(c, *more):
                if c is self.client:
                    self._put("status", "connection lost; trying again. If it repeats, the broker may not allow this client ID or topic.", False)

            def on_message(c, userdata, msg):
                if c is self.client:
                    self._put("message", time.time(), msg.topic, bytes(msg.payload), msg.qos, bool(msg.retain))

            client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
            client.on_connect_fail = lambda *a: self._put("status", "cannot reach %s:%d; trying again" % (host, port), False)
            self.client = client
            client.connect_async(host, port, 30)
            client.loop_start()
        except ImportError:
            self.client = None
            return "the MQTT package (paho-mqtt) is not installed"
        except (OSError, ValueError) as exc:                                            # bad certificate or key, bad address
            self.client = None
            return str(exc) or type(exc).__name__
        return None

    def disconnect(self):
        client, self.client = self.client, None
        if client is not None:
            try:
                client.disconnect()
                client.loop_stop()
            except (OSError, ValueError, RuntimeError):
                pass


class MqttViewer:
    def __init__(self, parent, host="127.0.0.1", port="1883", topic="protoprobe-lab/#", listener=None, on_check=None):
        self.listener = listener or Listener()
        self.messages = []                                # (row id, time, topic, payload, qos, retained), oldest first
        self.count = 0
        self.topics = {}                                  # topic -> (row id in the topic list, messages heard)
        self.only = None                                  # the topic being inspected, or None for all
        self._after = None
        win = self.win = tk.Toplevel(parent)
        win.title("MQTT viewer (listens only)")
        win.geometry(f"{min(1250, win.winfo_screenwidth() - 40)}x{min(700, win.winfo_screenheight() - 80)}")
        v = self.vars = {n: tk.StringVar(master=win, value=d) for n, d in (("host", host), ("port", port), ("topic", topic), ("user", ""), ("password", ""),
                                                                           ("client_id", ""), ("ca", ""), ("cert", ""), ("key", ""), ("find", ""))}
        self.tls, self.follow = tk.BooleanVar(master=win, value=False), tk.BooleanVar(master=win, value=True)

        def row(*items):
            f = ttk.Frame(win)
            f.pack(fill="x", padx=10, pady=2)
            for label, name, width, show in items:
                ttk.Label(f, text=label).pack(side="left", padx=(6, 2))
                ttk.Entry(f, textvariable=v[name], width=width, show=show).pack(side="left")
            return f
        row(("Broker:", "host", 34, ""), ("Port:", "port", 6, ""), ("Topics:", "topic", 40, ""))
        f = row(("User:", "user", 16, ""), ("Password:", "password", 16, "*"), ("Client ID:", "client_id", 24, ""))
        ttk.Checkbutton(f, text="TLS", variable=self.tls).pack(side="left", padx=8)
        f = row(("CA file:", "ca", 22, ""), ("Client certificate:", "cert", 22, ""), ("Key:", "key", 22, ""))
        for label, name in (("CA...", "ca"), ("Cert...", "cert"), ("Key...", "key")):
            ttk.Button(f, text=label, width=6, command=lambda n=name: self.browse(n)).pack(side="left", padx=1)
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=4)
        ttk.Button(bar, text="Connect", command=self.connect).pack(side="left")
        ttk.Button(bar, text="Disconnect", command=self.disconnect).pack(side="left", padx=4)
        ttk.Button(bar, text="Clear", command=self.clear).pack(side="left")
        ttk.Button(bar, text="Copy message", command=self.copy).pack(side="left", padx=4)
        if on_check:                                      # the Check sent data screen: hand over the messages that are listed now
            ttk.Button(bar, text="Check these messages", style="Accent.TButton",
                       command=lambda: on_check([(m[1], m[2], m[3]) for m in self.messages if self._matches(m[2])])).pack(side="left", padx=4)
        ttk.Label(bar, text="Show topics containing:").pack(side="left", padx=(12, 2))
        ttk.Entry(bar, textvariable=v["find"], width=22).pack(side="left")
        ttk.Checkbutton(bar, text="Follow newest", variable=self.follow).pack(side="left", padx=8)
        self.status = ttk.Label(win, text="not connected", wraplength=960, justify="left")
        self.status.pack(anchor="w", padx=10)
        ttk.Label(win, foreground=themes.colour("muted"), wraplength=960, justify="left",
                  text="Only listens. On a live system leave Client ID empty: a device's ID disconnects that device.").pack(anchor="w", padx=10)
        panes = ttk.PanedWindow(win, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=10, pady=8)
        side, left, right = ttk.Frame(panes), ttk.Frame(panes), ttk.Frame(panes)
        panes.add(side, weight=2)
        self.topic_list = ttk.Treeview(side, columns=("n",), selectmode="browse", height=8)
        self.topic_list.heading("#0", text="Topic (click one)")
        self.topic_list.heading("n", text="Count")
        self.topic_list.column("#0", width=210, stretch=True, anchor="w")
        self.topic_list.column("n", width=55, stretch=False, anchor="e")
        tscroll = ttk.Scrollbar(side, orient="vertical", command=self.topic_list.yview)
        self.topic_list.configure(yscrollcommand=tscroll.set)
        tscroll.pack(side="right", fill="y")
        self.topic_list.pack(fill="both", expand=True)
        self.topic_list.insert("", "end", iid="all", text="all topics", values=(0,))
        self.topic_list.selection_set("all")
        self.topic_list.bind("<<TreeviewSelect>>", lambda e: self.pick_topic())
        panes.add(left, weight=2)
        panes.add(right, weight=3)
        self.table = ttk.Treeview(left, columns=("time", "topic", "size"), show="headings", selectmode="browse")
        for c, w, stretch in (("time", 70, False), ("topic", 250, True), ("size", 60, False)):
            self.table.heading(c, text=c.title())
            self.table.column(c, width=w, stretch=stretch, anchor="w")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.show())
        self.table.bind("<Button-1>", lambda e: self.follow.set(False) if self.table.identify_row(e.y) else None)       # reading one: stop jumping
        self.info = ttk.Label(right, text="", wraplength=560, justify="left")
        self.info.pack(anchor="w")
        body = ttk.Scrollbar(right, orient="vertical")
        self.text = tk.Text(right, font=("Consolas", 10), wrap="word", state="disabled", yscrollcommand=body.set, width=40)
        body.configure(command=self.text.yview)
        body.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        v["find"].trace_add("write", lambda *a: self.redraw())
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    def browse(self, name):
        path = filedialog.askopenfilename(parent=self.win, title="Choose a file", filetypes=[("Certificates and keys", "*.pem *.crt *.cer *.key"), ("All files", "*.*")])
        if path:
            self.vars[name].set(path)

    def connect(self):
        g = lambda n: self.vars[n].get()
        err = self.listener.connect(g("host"), g("port"), g("topic"), g("user"), g("password"), self.tls.get(), g("ca"), g("cert"), g("key"), g("client_id"))
        self.set_status(err or "connecting...", bool(err))
        return err

    def disconnect(self):
        self.listener.disconnect()
        self.set_status("not connected")

    def set_status(self, text, problem=False):
        self.status.configure(text=text, foreground=themes.colour("warn" if problem else "muted"))

    def _matches(self, topic):
        return (self.only is None or topic == self.only) and self.vars["find"].get().strip().lower() in topic.lower()

    def _count(self, topic):
        row, n = self.topics.get(topic, (None, 0))
        if row is None:
            row = "t%d" % len(self.topics)
            self.topic_list.insert("", "end", iid=row, text=topic, values=(0,))
        self.topics[topic] = (row, n + 1)
        self.topic_list.set(row, "n", n + 1)
        self.topic_list.set("all", "n", self.count)

    def pick_topic(self):
        chosen = self.topic_list.selection()
        only = next((t for t, (row, n) in self.topics.items() if chosen and row == chosen[0]), None)
        if only == self.only:
            return
        self.only = only
        self.table.selection_set(())
        self._write("", "")
        self.redraw()
        rows = self.table.get_children()
        if rows:                                          # show that topic's latest message at once
            self.table.selection_set(rows[-1])
            self.table.see(rows[-1])
            self.show()

    def _trim(self):
        """Keep MAX_MESSAGES, but never drop a topic's only message: a quiet topic must not be pushed out by a busy one."""
        extra = len(self.messages) - MAX_MESSAGES
        if extra <= 0:
            return
        left = {}
        for m in self.messages:
            left[m[2]] = left.get(m[2], 0) + 1
        keep, gone = [], []
        for m in self.messages:
            if extra > len(gone) and left[m[2]] > 1:
                left[m[2]] -= 1
                gone.append(m)
            else:
                keep.append(m)
        cut = max(0, len(keep) - MAX_MESSAGES)            # more topics than the limit: the oldest go after all
        self.messages = keep[cut:]
        for m in gone + keep[:cut]:
            if self.table.exists(m[0]):
                self.table.delete(m[0])

    def _insert(self, m):
        self.table.insert("", "end", iid=m[0], values=(time.strftime("%H:%M:%S", time.localtime(m[1])), m[2], len(m[3])))

    def drain(self):
        newest = None
        for _ in range(300):                              # a flood must not freeze the window
            try:
                event = self.listener.events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "status":
                self.set_status(event[1], not event[2])
                continue
            self.count += 1
            m = (str(self.count),) + event[1:]
            self.messages.append(m)
            self._count(m[2])
            if self._matches(m[2]):
                self._insert(m)
                newest = m[0]
        self._trim()
        if newest and self.follow.get() and self.table.exists(newest):
            self.table.selection_set(newest)
            self.table.see(newest)

    def tick(self):
        self.drain()
        self._after = self.win.after(300, self.tick)

    def redraw(self):
        chosen = self.table.selection()
        self.table.delete(*self.table.get_children())
        for m in self.messages:
            if self._matches(m[2]):
                self._insert(m)
        if chosen and self.table.exists(chosen[0]):
            self.table.selection_set(chosen[0])
            self.table.see(chosen[0])

    def selected(self):
        chosen = self.table.selection()
        return next((m for m in self.messages if chosen and m[0] == chosen[0]), None)

    def _write(self, info, text):
        self.info.configure(text=info)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")

    def show(self):
        m = self.selected()
        if m:
            self._write("%s   QoS %d%s   %d bytes   %s" % (m[2], m[4], "   retained" if m[5] else "", len(m[3]), time.strftime("%H:%M:%S", time.localtime(m[1]))), pretty(m[3]))

    def copy(self):
        m = self.selected()
        if m:
            self.win.clipboard_clear()
            self.win.clipboard_append(pretty(m[3]))

    def clear(self):
        self.messages, self.topics, self.only, self.count = [], {}, None, 0
        self.table.delete(*self.table.get_children())
        self.topic_list.delete(*[r for r in self.topic_list.get_children() if r != "all"])
        self.topic_list.set("all", "n", 0)
        self.topic_list.selection_set("all")
        self._write("", "")

    def close(self):
        self.listener.disconnect()
        if self._after:
            self.win.after_cancel(self._after)
        self.win.destroy()


def main(argv):
    root = tk.Tk()
    root.withdraw()
    viewer = MqttViewer(root, *argv[:3])
    viewer.win.bind("<Destroy>", lambda e: root.quit() if e.widget is viewer.win else None)
    viewer.connect()
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1:])
