"""opcua_screen.py -- the OPC UA test screen: find endpoints, connect, browse, watch live values. Reading only: there is no write or method call."""

import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import opcua_client
import opcua_sim
import themes
import ui_style

_LATER = "..."          # the child that makes a tree row openable before its children are read


class OpcUaScreen(ttk.Frame):
    def __init__(self, parent, app, cert_dir, add_tags=None, confirm=None):
        super().__init__(parent)
        self.app = app
        self.session = opcua_client.Session(cert_dir)
        self.sim = None
        self._add_tags = add_tags
        self._confirm = confirm or (lambda title, text: messagebox.askyesno(title, text, parent=self))
        self._queue = queue.Queue()
        self._jobs = queue.Queue()
        self._pending = 0
        self._generation = 0        # goes up on connect / disconnect: an answer from the old connection is dropped
        self.rows = []              # endpoints found
        self.connected_to = None    # (address, endpoint, user) of this connection
        self.nodes = {}             # tree item -> {node_id, name, kind}
        self.watch_names = {}       # node id -> name

        ttk.Label(self, text="OPC UA test", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(12, 0))
        ttk.Label(self, text="Connect to an OPC UA server, browse it and watch values. Reading only: this screen cannot write.",
                  foreground=themes.colour("muted")).pack(anchor="w", padx=20)

        row = ttk.Frame(self)
        row.pack(fill="x", padx=20, pady=(8, 2))
        ttk.Label(row, text="Server address").pack(side="left")
        self.url = tk.StringVar(value="opc.tcp://192.168.1.70:4840")
        ttk.Entry(row, textvariable=self.url, width=44).pack(side="left", padx=6)
        ttk.Button(row, text="Find endpoints", command=self.find_endpoints).pack(side="left")
        self.sim_btn = ttk.Button(row, text="Use practice server", command=self.toggle_practice)
        self.sim_btn.pack(side="left", padx=6)
        self.url.trace_add("write", lambda *_: self._forget_endpoints())

        row = ttk.Frame(self)
        row.pack(fill="x", padx=20, pady=2)
        ttk.Label(row, text="Security").pack(side="left")
        self.endpoint_box = ttk.Combobox(row, state="readonly", width=46)
        self.endpoint_box.pack(side="left", padx=6)
        ttk.Label(row, text="User").pack(side="left")
        self.user = tk.StringVar()
        ttk.Entry(row, textvariable=self.user, width=14).pack(side="left", padx=4)
        ttk.Label(row, text="Password").pack(side="left")
        self.password = tk.StringVar()
        ttk.Entry(row, textvariable=self.password, width=14, show="*").pack(side="left", padx=4)
        ttk.Button(row, text="Connect", command=self.connect).pack(side="left", padx=4)
        ttk.Button(row, text="Disconnect", command=self.disconnect).pack(side="left")

        self.status = ttk.Label(self, text="Not connected.", wraplength=1000, justify="left")
        self.status.pack(anchor="w", padx=20, pady=(2, 4))

        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x", padx=20, pady=(4, 10))
        ttk.Button(bar, text="Add watched to Connections", command=self.add_to_connections).pack(side="left")
        ttk.Button(bar, text="Remove from watch", command=self.remove_watched).pack(side="left", padx=6)

        pane = ttk.PanedWindow(self, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=20)
        left = ttk.LabelFrame(pane, text="Server (double-click a value to watch it)")
        pane.add(left, weight=2)
        self.tree = ttk.Treeview(left, show="tree", selectmode="browse")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewOpen>>", lambda _e: self.open_node(self.tree.focus()))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_details())
        self.tree.bind("<Double-1>", lambda _e: self.watch_selected())

        right = ttk.Frame(pane)
        pane.add(right, weight=3)
        self.details = tk.Text(right, height=9, wrap="none", font=(ui_style.MONO, 9) if hasattr(ui_style, "MONO") else ("Consolas", 9), state="disabled")
        self.details.pack(side="bottom", fill="x", pady=(4, 0))
        self.watch = ttk.Treeview(right, columns=("value", "status", "time", "node"), height=6)
        for col, title, width in (("#0", "Watched", 130), ("value", "Value", 110), ("status", "Status", 70), ("time", "Time", 70), ("node", "Node id", 220)):
            self.watch.heading(col, text=title)
            self.watch.column(col, width=width, anchor="w")
        self.watch.pack(fill="both", expand=True)
        if app is not None and hasattr(app, "dark_aware_texts"):
            app.dark_aware_texts.append(self.details)
        threading.Thread(target=self._work, daemon=True).start()
        self._tick()

    # --- work off the window thread ---------------------------------------------------------------------
    def _do(self, message, work, done):
        """Jobs run one after another on one worker, so a click made while another is running is never lost."""
        self._pending += 1
        self.say(message)
        self._jobs.put((self._generation, work, done))

    def _work(self):
        while True:
            job = self._jobs.get()
            if job is None:
                return
            generation, work, done = job
            if generation != self._generation:
                self._queue.put((generation, done, None, None))
                continue
            try:
                self._queue.put((generation, done, work(), None))
            except Exception as e:
                self._queue.put((generation, done, None, str(e)))

    def pump(self):
        """Hands finished work back to the window and refreshes the watch list."""
        while not self._queue.empty():
            generation, done, result, error = self._queue.get()
            self._pending -= 1
            if generation != self._generation:
                continue
            if error:
                self.say(error, "fail")
            else:
                done(result)
        lost = self.session.lost
        if lost and self._pending == 0:
            self.say(lost, "fail")
        for node_id in self.watch_names:
            value, status, stamp = self.session.values.get(node_id, (None, "", None))
            self.watch.item(node_id, values=(opcua_client.show(value), "OLD" if lost else status, opcua_client._time(stamp), node_id))

    def _tick(self):
        self.pump()
        self.after(250, self._tick)

    def say(self, text, colour="fg"):
        self.status.configure(text=text, foreground=themes.colour(colour))

    # --- connect -----------------------------------------------------------------------------------------
    def find_endpoints(self, then=None):
        url = self.url.get().strip()
        self._do("Asking the server for its endpoints ...", lambda: self.session.endpoints(url), lambda rows: self._show_endpoints(rows, then))

    def _forget_endpoints(self):
        """The list belongs to the address it was asked from."""
        self.rows = []
        self.endpoint_box.configure(values=[])
        self.endpoint_box.set("")

    def _show_endpoints(self, rows, then=None):
        self.rows = rows
        self.endpoint_box.configure(values=[f"{r['label']}  ({', '.join(r['logins'])})" for r in rows])
        if rows:
            self.endpoint_box.current(0)
        self.say(f"{len(rows)} endpoint(s). The most secure is selected; change it if you need to, then Connect.", "ok")
        if then:
            then()

    def toggle_practice(self):
        if self.sim is not None:
            sim, self.sim = self.sim, None
            self.sim_btn.configure(text="Use practice server")
            self.disconnect()
            self._do("Stopping the practice server ...", sim.stop, lambda _r: self.say("Practice server stopped."))
            return
        sim = opcua_sim.Simulator()
        self._do("Starting the practice server on this PC ...", lambda: (sim.start(), sim)[1], self._practice_started)

    def _practice_started(self, sim):
        self.sim = sim
        self.sim_btn.configure(text="Stop practice server")
        self.url.set(sim.url)
        self.say(f"Practice server running on this PC (made-up values). Press Find endpoints. Login, if you try one: {opcua_sim.USER} / {opcua_sim.PASSWORD}.", "ok")

    def connect(self):
        url, user, password = self.url.get().strip(), self.user.get().strip(), self.password.get()
        i = self.endpoint_box.current()
        if not 0 <= i < len(self.rows):
            self.say("Press Find endpoints first, then pick the security.", "warn")
            return
        row = self.rows[i]
        self.connected_to = (url, row, user)
        if row["mode"] != "None" and not self._confirm(
                "Trust this server?", f"The server's certificate thumbprint is:\n\n{row['thumbprint']}\n\nTrust it for this connection?"):
            return
        if user and row["mode"] == "None" and not self._confirm(
                "Send the password without encryption?", "This endpoint has no security, so someone on the network may be able to read the password. Connect anyway?"):
            return
        self._generation += 1
        self._clear()
        self._do("Connecting ...", lambda: (self.session.connect(url, row, user, password), self.session.browse())[1], self._connected)

    def _connected(self, children):
        self.say("Connected. Open folders on the left.", "ok")
        self._fill("", children)

    def _clear(self):
        self.tree.delete(*self.tree.get_children())
        self.watch.delete(*self.watch.get_children())
        self.nodes, self.watch_names = {}, {}
        self._show_text("")

    def disconnect(self):
        self._generation += 1
        self._clear()
        self._do("Disconnecting ...", self.session.close, lambda _r: self.say("Not connected."))

    # --- browse and watch ------------------------------------------------------------------------------
    def _fill(self, parent, children):
        self.tree.delete(*self.tree.get_children(parent))
        for child in children:
            item = self.tree.insert(parent, "end", text=child["name"] + ("" if child["kind"] == "Object" else "   (value)"))
            self.nodes[item] = child
            self.tree.insert(item, "end", text=_LATER)

    def open_node(self, item):
        node = self.nodes.get(item)
        kids = self.tree.get_children(item)
        if node and len(kids) == 1 and self.tree.item(kids[0], "text") == _LATER:
            self._do("Reading ...", lambda: self.session.browse(node["node_id"]), lambda found: (self._fill(item, found), self.say("Connected.", "ok")))

    def show_details(self):
        node = self.nodes.get(self.tree.focus())
        if node:
            self._do("Reading ...", lambda: self.session.details(node["node_id"]),
                     lambda rows: (self._show_text("\n".join(f"{k:<30}{v}" for k, v in rows)), self.say("Connected.", "ok")))

    def _show_text(self, text):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def watch_selected(self):
        node = self.nodes.get(self.tree.focus())
        if node and node["kind"] == "Variable":
            self.watch_node(node["node_id"], node["name"])

    def watch_node(self, node_id, name):
        if node_id in self.watch_names:
            return

        def done(_r):
            if node_id in self.watch_names:
                return
            self.watch_names[node_id] = name
            self.watch.insert("", "end", iid=node_id, text=name)
            self.say(f"Watching {len(self.watch_names)} value(s).", "ok")
        self._do("Subscribing ...", lambda: self.session.watch(node_id), done)

    def remove_watched(self):
        for node_id in self.watch.selection():
            self.watch_names.pop(node_id, None)
            self.watch.delete(node_id)
            self._do("Removing ...", lambda n=node_id: self.session.unwatch(n), lambda _r: self.say(f"Watching {len(self.watch_names)} value(s)."))

    def add_to_connections(self):
        if not self.watch_names or self._add_tags is None:
            self.say("Watch at least one value first.", "warn")
            return
        names, tags = set(), []
        for node_id, name in self.watch_names.items():
            unique, n = name, 2
            while unique in names:
                unique, n = f"{name}_{n}", n + 1
            names.add(unique)
            tags.append({"name": unique, "node_id": node_id, "mqtt_key": unique, "multiplier": 1.0, "offset": 0.0})
        url, row, user = self.connected_to
        connection, new = self._add_tags(url, tags)
        secured = bool(user) or row["mode"] != "None"
        self.say(f"{new} tag(s) added to '{connection}'." + (
            " Note: Connections reads without security or a login, so this server may refuse it." if secured
            else " On Commission machine step 2, press Use a connection's tags to prove them."),
            "warn" if secured else "ok")

    def shutdown(self):
        self._generation += 1
        self._jobs.put(None)
        self.session.shutdown()
        if self.sim is not None:
            self.sim.stop()


def cert_folder(base):
    return os.path.join(base, "opcua-certificates")
