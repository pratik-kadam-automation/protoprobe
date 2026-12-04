"""node_red_screen.py -- the Node-RED flow screen: pick a Modbus TCP connection you have proved, set what each tag is, ask the dashboard to build the Node-RED import
file (flow_client.py), then copy it or save it and paste it into a gateway's Node-RED (Import > Clipboard). Nothing is written to a PLC or a gateway from here."""
import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import flow_client as fc
import gateway_nodes
import lab
import prefs
import themes


class NodeRedScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.result = None
        self._q = queue.Queue()
        self._busy = False
        self.sync = False                     # tests run the request in the calling thread
        self._build()
        self.refresh()
        self.after(150, self._pump)

    def _build(self):
        ttk.Label(self, text="Node-RED flow", font=("Segoe UI", 16)).pack(anchor="w", padx=20, pady=(16, 2))
        ttk.Label(self, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Turns a Modbus TCP connection you have proved into the Node-RED import file for the gateway. The dashboard builds it (the standard node bodies live there), "
                       "so the laptop must be on the VPN and the owner must have switched the service on. Nothing is written to a PLC or a gateway from here: you copy the "
                       "flow and paste it into the gateway's Node-RED yourself. No test or dummy value is ever put in it.").pack(anchor="w", padx=20)
        top = ttk.Frame(self)
        top.pack(fill="x", padx=20, pady=8)
        ttk.Label(top, text="Connection:").pack(side="left")
        self.conn_var = tk.StringVar()
        self.conn_box = ttk.Combobox(top, textvariable=self.conn_var, state="readonly", width=28)
        self.conn_box.pack(side="left", padx=6)
        self.conn_box.bind("<<ComboboxSelected>>", lambda e: self.refresh_tags())
        ttk.Button(top, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(top, text="Open Commissioning (IDs)", command=lambda: self.app.show_screen("commission")).pack(side="left", padx=10)
        self.ids_label = ttk.Label(self, text="", wraplength=1000, justify="left")
        self.ids_label.pack(anchor="w", padx=20)
        box = ttk.LabelFrame(self, text="What each tag is (this decides how the gateway treats the number)")
        box.pack(fill="both", expand=False, padx=20, pady=6)
        self.tree = ttk.Treeview(box, columns=("name", "address", "type", "scale", "kind", "read"), show="headings", height=7, selectmode="extended")
        for c, t, w in (("name", "Tag", 220), ("address", "Register", 130), ("type", "Data type", 100), ("scale", "Scale", 70), ("kind", "Kind", 150), ("read", "Read by the flow?", 330)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(side="top", fill="x", padx=6, pady=4)
        row = ttk.Frame(box)
        row.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Label(row, text="Set the selected tags to:").pack(side="left")
        for kind in fc.KINDS:
            ttk.Button(row, text=kind, command=lambda k=kind: self.set_kind(k)).pack(side="left", padx=3)
        ttk.Button(row, text="Suggest from names", command=self.suggest_kinds).pack(side="left", padx=(14, 3))
        ttk.Label(box, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="counter = a number that only goes up (parts made, kWh): the gateway sends the change. state = on / off (running, alarm). Everything else is a measurement. "
                       "If unsure, leave measurement and check it on the dashboard.").pack(anchor="w", padx=6, pady=(0, 6))
        srv = ttk.Frame(self)
        srv.pack(fill="x", padx=20, pady=4)
        ttk.Label(srv, text="Dashboard address:").pack(side="left")
        self.address = tk.StringVar(value=self._saved_address())
        ttk.Entry(srv, textvariable=self.address, width=34).pack(side="left", padx=6)
        ttk.Label(srv, text="Flow code:").pack(side="left")
        self.code = tk.StringVar()
        ttk.Entry(srv, textvariable=self.code, width=22, show="*").pack(side="left", padx=6)
        self.store_forward = tk.BooleanVar(value=True)
        ttk.Checkbutton(srv, text="Keep data while the internet is down (queue + drain)", variable=self.store_forward).pack(side="left", padx=8)
        self.build_btn = ttk.Button(srv, text="Build flow", command=self.build)
        self.build_btn.pack(side="left", padx=8)
        self.status = ttk.Label(self, text="", wraplength=1000, justify="left")
        self.status.pack(anchor="w", padx=20)
        out = ttk.Frame(self)
        out.pack(fill="both", expand=True, padx=20, pady=6)
        self.text = tk.Text(out, height=10, wrap="word", state="disabled")
        self.text.pack(side="top", fill="both", expand=True)
        btns = ttk.Frame(out)
        btns.pack(fill="x", pady=4)
        self.copy_btn = ttk.Button(btns, text="Copy flow", command=self.copy_flow, state="disabled")
        self.copy_btn.pack(side="left")
        self.save_btn = ttk.Button(btns, text="Save as .json...", command=self.save_flow, state="disabled")
        self.save_btn.pack(side="left", padx=6)
        self.lab_btn = ttk.Button(btns, text="Copy lab flow (this laptop only)", command=self.copy_lab_flow, state="disabled")
        self.lab_btn.pack(side="left")
        ttk.Label(btns, foreground=themes.colour("muted"),
                  text="On the gateway's Node-RED: menu > Import > Clipboard > paste > Import. Then set the MQTT broker and a unique client ID. Try a TEST gateway first.").pack(side="left", padx=10)

    # ---- data --------------------------------------------------------------------------------------------------------------
    def _saved_address(self):
        return prefs.dashboard_default(getattr(self.app, "prefs_path", None))

    def modbus_connections(self):
        return [c for c in self.app.connections.values() if c.protocol == "modbus_tcp"]

    def current(self):
        name = self.conn_var.get()
        return next((c for c in self.app.connections.values() if c.name == name), None)

    def answers(self):
        scr = self.app.screens.get("commission")
        return scr.collect_answers() if scr is not None and getattr(scr, "answer_vars", None) else {}

    def ids(self):
        a = self.answers()
        return {k: a.get(k, "") for k in fc.IDS}

    def refresh(self):
        conns = self.modbus_connections()
        names = [c.name for c in conns]
        self.conn_box.configure(values=names)
        if self.conn_var.get() not in names:
            self.conn_var.set(names[0] if names else "")       # the first Modbus TCP connection is picked for you
        self.refresh_tags()

    def refresh_tags(self):
        self.tree.delete(*self.tree.get_children())
        conn = self.current()
        if conn is None:
            others = [c for c in self.app.connections.values()]
            self.ids_label.configure(text=("There is no Modbus TCP connection. The flow is only built for Modbus TCP: the gateway has no proven direct reader for "
                                           f"{', '.join(sorted({c.protocol for c in others}))} yet." if others else "Add a Modbus TCP connection first (Connections > Add Connection)."),
                                     foreground=themes.colour("warn"))
            return
        for i, t in enumerate(conn.tags):
            p, why = fc.tag_to_pack(t)
            kind = t.get("flow_kind") or fc.DEFAULT_KIND
            self.tree.insert("", "end", iid=str(i), values=(t.get("name", ""), f"{t.get('register_type', '')} {t.get('address', '')}", t.get("data_type", ""),
                                                            t.get("multiplier", 1), kind, ("yes" if p else "NO: " + why)))
        gone = fc.missing_ids(self.ids())
        self.ids_label.configure(text=("Still empty on the Commissioning screen: " + ", ".join(gone) + "." if gone else
                                       "IDs from the Commissioning screen: " + ", ".join(f"{k} = {v}" for k, v in self.ids().items())),
                                 foreground=themes.colour("warn" if gone else "muted"))

    def suggest_kinds(self):
        """Fill in run status / product count guesses from the tag names, for the engineer to check. Only tags with no choice yet are touched."""
        conn = self.current()
        if conn is None:
            return 0
        n = 0
        for t in conn.tags:
            if not t.get("flow_kind"):
                guess = fc.suggest_kind(t.get("name"))
                if guess != fc.DEFAULT_KIND:
                    t["flow_kind"] = guess
                    n += 1
        self.refresh_tags()
        self._say(f"{n} tag(s) filled in from their names. These are guesses: check each one (state = on / off, counter = only goes up).", "warn" if n else "muted")
        return n

    def set_kind(self, kind):
        conn = self.current()
        if conn is None:
            return
        for iid in self.tree.selection():
            conn.tags[int(iid)]["flow_kind"] = kind
        self.refresh_tags()

    # ---- the request --------------------------------------------------------------------------------------------------------
    def build(self):
        """-> an error text (also shown) or None when the request was started."""
        conn = self.current()
        if conn is None:
            return self._say("Add a Modbus TCP connection first.", "warn")
        try:
            pack, self.skipped_local = fc.build_pack(conn, self.ids(), self.answers(), "ProtoProbe")
            fc.endpoint(self.address.get())
        except ValueError as exc:
            return self._say(str(exc), "warn")
        prefs.remember_dashboard(getattr(self.app, "prefs_path", None), self.address.get())     # typed once
        if self._busy:
            return None
        self._busy = True
        self.build_btn.configure(state="disabled")
        self._say("Asking the dashboard...", "muted")
        job = (self.address.get(), self.code.get().strip(), pack, pack["machines"][0]["machine_id"])
        if self.sync:
            self._work(job)
            self._pump(once=True)
        else:
            threading.Thread(target=self._work, args=(job,), daemon=True).start()
        return None

    def _work(self, job):
        try:
            self._q.put(("ok", fc.request_flow(*job, **({"options": {"store_forward": True}} if self.store_forward.get() else {}))))
        except ValueError as exc:
            self._q.put(("error", str(exc)))
        except Exception as exc:                                # never let a worker die silently
            self._q.put(("error", f"Unexpected problem: {exc}"))

    def _pump(self, once=False):
        try:
            while True:
                kind, value = self._q.get_nowait()
                self._busy = False
                self.build_btn.configure(state="normal")
                if kind == "ok":
                    ok, why = gateway_nodes.verdict(value["flow"])
                    self.result = value if ok else None          # a flow with a node the gateway does not have is never offered
                    self._show(fc.describe(value))
                    self._say("Done. Copy the flow or save it." if ok else "The flow was rejected: it uses a node the M300 does not have, or one this tool never uses. Nothing can be copied.", "ok" if ok else "fail")
                    st = "normal" if ok else "disabled"
                    self.copy_btn.configure(state=st)
                    self.save_btn.configure(state=st)
                    self.lab_btn.configure(state=st)
                else:
                    self.result = None
                    self._show("")
                    self._say(value, "fail")
                    self.copy_btn.configure(state="disabled")
                    self.save_btn.configure(state="disabled")
                    self.lab_btn.configure(state="disabled")
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if not once:
            self.after(150, self._pump)

    def _say(self, text, colour):
        self.status.configure(text=text, foreground=themes.colour(colour))
        return text

    def _show(self, text):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")

    def flow_json(self):
        return fc.flow_text(self.result["flow"]) if self.result else ""

    def copy_flow(self):
        if self.result:
            self.clipboard_clear()
            self.clipboard_append(self.flow_json())
            self._say("Flow copied. Paste it with Import > Clipboard in the gateway's Node-RED.", "ok")

    def lab_flow_json(self):
        """The flow pointed at the simulated PLC and the local broker only (lab.lab_copy); raises lab.NotLocal if that cannot be guaranteed."""
        port = lab.SIM_PORT
        scr = self.app.screens.get("lab")
        if scr is not None:
            try:
                port = int(scr.sim_port.get())
            except ValueError:
                pass
        return fc.flow_text(lab.lab_copy(self.result["flow"], port))

    def copy_lab_flow(self):
        if not self.result:
            return None
        try:
            text = self.lab_flow_json()
        except lab.NotLocal as exc:
            self._say(f"Not copied: {exc}.", "fail")
            return str(exc)
        self.clipboard_clear()
        self.clipboard_append(text)
        self._say("LAB flow copied (simulated PLC 127.0.0.1, local broker 127.0.0.1:1883, SIMULATION). Paste it into the lab Node-RED on the Test lab tab. Do NOT paste it on a gateway.", "ok")
        return None

    def save_flow(self):
        if not self.result:
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", initialfile="flow.json", filetypes=[("Node-RED flow", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.flow_json())
            self._say("Saved: " + path, "ok")
