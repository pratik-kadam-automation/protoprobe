"""deploy_step.py -- step 5 of Commission machine: take the proved tags to the gateway, by its own screens or by Node-RED, test against the real PLC on this
laptop, and keep a backup folder. Tk only; the text and files come from standard_config, gateway_guide, lab_flow, real_feed and site_backup. Read only for the PLC."""
import json
import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import commissioning as cm
import gateway_guide
import lab
import lab_flow
import plc_catalog
import real_feed
import site_backup
import standard_config
import themes


class DeployPanel(ttk.Frame):
    def __init__(self, parent, screen, client_factory=None):
        super().__init__(parent)
        self.screen, self.client_factory = screen, client_factory
        self.client, self.feeding, self.sent, self.tested, self._tested_tags = None, False, 0, None, None
        self.route = tk.StringVar(value="ui")
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="How will the gateway be set up?").pack(side="left", padx=(0, 10))
        for value, text in (("ui", "Gateway screens only"), ("nodered", "Node-RED (test here first)")):
            ttk.Radiobutton(top, text=text, value=value, variable=self.route, command=self.show_route).pack(side="left", padx=6)
        self.ui_bar, self.nr_bar = ttk.Frame(self), ttk.Frame(self)
        ttk.Label(self.ui_bar, text="Gateway PLC type").pack(side="left")
        self.plc_type = ttk.Combobox(self.ui_bar, state="readonly", width=20, values=list(plc_catalog.GATEWAY_PROTOCOLS))
        self.plc_type.pack(side="left", padx=(4, 10))
        ttk.Button(self.ui_bar, text="Show gateway settings", command=self.show_settings).pack(side="left", padx=2)
        ttk.Button(self.ui_bar, text="Copy JSON for the gateway page", command=self.copy_json).pack(side="left", padx=2)
        ttk.Button(self.nr_bar, text="1. Start test with the real PLC", command=self.start_test).pack(side="left", padx=2)
        ttk.Button(self.nr_bar, text="Open Node-RED", command=lambda: self.lab().open_tool("nodered")).pack(side="left", padx=2)
        ttk.Button(self.nr_bar, text="2. Values match the HMI", command=self.mark_tested).pack(side="left", padx=2)
        ttk.Button(self.nr_bar, text="3. Export for M300 ...", command=self.export).pack(side="left", padx=2)
        ttk.Button(self.nr_bar, text="Stop test", command=self.stop_test).pack(side="left", padx=2)
        foot = ttk.Frame(self)
        foot.pack(side="bottom", fill="x", pady=(4, 0))
        ttk.Button(foot, text="Save backup folder", command=self.backup).pack(side="left")
        ttk.Button(foot, text="AI review file ...", command=lambda: self.app() and self.app().show_screen("evidence")).pack(side="left", padx=6)
        self.status = ttk.Label(foot, text="", foreground=themes.colour("muted"), wraplength=700, justify="left")
        self.status.pack(side="left", padx=10)
        self.text = tk.Text(self, height=9, wrap="word", font=("Consolas", 10), state="disabled")
        self.text.pack(side="bottom", fill="both", expand=True, pady=6)
        self.show_route()

    # ---- helpers ------------------------------------------------------------------------------
    def app(self):
        return self.screen.app

    def lab(self):
        return self.app().screens["lab"]

    def say(self, text):
        self.status.configure(text=text)

    def show(self, text):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")

    def pack_now(self):
        if not getattr(self.screen, "tags", None):
            messagebox.showinfo("No tags yet", "Find or import the tags on step 3 first.")
            return None
        return self.screen.pack_dict()

    def show_route(self):
        on, off = (self.ui_bar, self.nr_bar) if self.route.get() == "ui" else (self.nr_bar, self.ui_bar)
        off.pack_forget()
        on.pack(fill="x", pady=(6, 0))

    # ---- proved tags become the connection's tags ---------------------------------------------
    def save_to_connection(self):
        """-> the connection's name. Existing tags are kept; each proved tag is added (or updated) and ticked for the output JSON."""
        app, pack = self.app(), self.screen.pack_dict() if getattr(self.screen, "tags", None) else None
        if app is None or pack is None or self.screen.practice_var.get():
            return None
        answers = self.screen.collect_answers()
        protocol = cm.TICKED_PROTOCOL.get(cm.derive(answers)["protocol"])
        tags, _left = cm.connection_tags(cm.derive(answers)["protocol"], pack["machines"][0]["tags"])
        ip = str(answers.get("plc_ip", "")).strip()
        if not protocol or not tags:
            return None
        conn = next((c for c in app.connections.values() if c.protocol == protocol and str((c.interface or {}).get("ip", "")) == ip), None)
        if conn is None:
            plc = pack["machines"][0]["plc"]
            iface = {"ip": ip, **{k: plc[k] for k in ("port", "unit_id", "rack", "slot", "transport", "xy_numbers") if k in plc}}
            base = standard_config.machine_id(pack)
            name, n = base, 2
            while name in app.connections:
                name, n = f"{base}_{n}", n + 1
            conn = app.connections[name] = type(app).connection_class(name, protocol, iface)
        for tag in tags:
            old = next((t for t in conn.tags if t["name"] == tag["name"]), None)
            if old is None:
                conn.tags.append(tag)
            else:
                old.update(tag)
        app.screens["connections"].refresh()
        app.refresh_dashboard()
        return conn.name

    # ---- gateway screens ----------------------------------------------------------------------
    def settings_text(self, pack):
        key = self.plc_type.get()
        if not key:
            return None
        plc = pack["machines"][0]["plc"]
        tags = "\n".join(f"  {t['name']}   {t['address']}   {t['datatype']} {t.get('byte_order', '')}   x{t.get('scale', 1)}" for t in pack["machines"][0]["tags"])
        return gateway_guide.guide_text(key, ip=plc.get("ip", "<PLC IP>"), port=plc.get("port")) + "\nTags to enter\n" + tags + "\n"

    def show_settings(self):
        pack = self.pack_now()
        if pack is None:
            return None
        text = self.settings_text(pack)
        if text is None:
            self.say("Choose the gateway PLC type first.")
            return None
        self.show(text)
        return text

    def json_text(self):
        pack = self.pack_now()
        if pack is None:
            return None
        names = {k: k for k in standard_config.message(pack)["data"]}
        return json.dumps({**standard_config.message(pack), "data": names}, indent=2)

    def copy_json(self):
        text = self.json_text()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.show(text)
            self.say("Copied. Paste it into the gateway's report page.")

    # ---- Node-RED test with the real PLC ------------------------------------------------------
    def start_test(self):
        pack = self.pack_now()
        if pack is None:
            return "no tags"
        if self.screen.practice_var.get():
            self.say("Practice mode has no real PLC. Untick it first.")
            return "practice"
        lab_screen = self.lab()
        if lab_screen.procs.running("nodered"):
            self.say("Stop Node-RED in Test lab first, then start the test again.")
            return "running"
        standard = lab_screen.standard_path(ask=True)
        if not standard:
            return "no file"
        if not lab_flow.is_empty(lab_screen.flows_path()) and not messagebox.askyesno(
                "Replace the lab flow?", "The lab Node-RED already has a flow. Replace it with the test flow for this machine?\n\nA copy of the present flow is kept beside it."):
            return "kept"
        if lab_screen.start_builtin_broker() == "busy" and not messagebox.askyesno(
                "Another MQTT broker", f"Something already answers on port {lab.MQTT_PORT} of this laptop. Use it for the test?\n\nThe PLC values will be published to it."):
            return "busy"
        name = self.save_to_connection()
        try:
            every = max(1, int(self.screen.send_every.get()))
        except ValueError:
            every = 30
        try:
            flow = lab_flow.real_copy(lab_flow.read_standard(standard), os.path.join(lab_screen.base(), "nodered", "lab-log"), lab.MQTT_PORT,
                                      standard_config.config_text(pack, every), real_feed.PREFIX)
            lab_flow.write_flow(lab_screen.flows_path(), flow)
        except (lab_flow.FlowError, OSError, ValueError) as exc:
            self.say(f"The test flow was not written: {exc}")
            return str(exc)
        err = lab_screen.start("nodered")
        if err:
            self.say("Node-RED did not start. See the log in Test lab.")
            return err
        self.tested = None
        if real_feed.fed_tags(pack):
            if name is None:
                self.say("Node-RED started, but these tags cannot be saved to a connection, so no values can be fed.")
                return "no connection"
            self.app().screens["connections"].start_all()
            self.feeding, self.sent = True, 0
            self.connect_feed()
            self.tick(name)
        else:
            self.say("Node-RED started. The flow reads the PLC itself (Modbus TCP).")
        return None

    def connect_feed(self):
        if self.client_factory:
            self.client = self.client_factory()
        else:
            import paho.mqtt.client as mqtt
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.connect_async("127.0.0.1", lab.MQTT_PORT)
        self.client.loop_start()

    def tick(self, name):
        if not self.feeding:
            return
        conn = self.app().connections.get(name)
        out = real_feed.messages(self.screen.pack_dict(), conn.latest_values if conn else {})
        for topic, payload in out:
            self.client.publish(topic, payload)
        self.sent += len(out)
        self.say(f"Test running: {len(out)} value(s) from the PLC fed this second." if out else "Test running: waiting for values from the PLC (see Live values).")
        self.after(1000, lambda: self.tick(name))

    def stop_test(self):
        self.feeding = False
        if self.client is not None:
            self.client.loop_stop()
            self.client.disconnect()
            self.client = None
        self.lab().stop("nodered")
        self.say("Test stopped. Polling on Connections is left as it is.")

    def mark_tested(self):
        pack = self.pack_now()
        if pack is None:
            return False
        if not self.lab().procs.running("nodered"):
            self.say("Start the test first: nothing is running to compare with the HMI.")
            return False
        if real_feed.fed_tags(pack) and not self.sent:
            self.say("No PLC value has reached the flow yet, so it cannot be marked as tested.")
            return False
        self.tested = {"how": "Node-RED on this laptop with the real PLC", "when": time.strftime("%Y-%m-%d %H:%M"), "note": "Engineer confirmed the values match the HMI."}
        self._tested_tags = pack["machines"][0]["tags"]
        self.say("Marked as tested.")
        return True

    def is_tested(self, pack):
        return bool(self.tested) and self._tested_tags == pack["machines"][0]["tags"]

    def export(self):
        pack = self.pack_now()
        if pack is None:
            return "no tags"
        if not self.is_tested(pack):
            reason = simpledialog.askstring("Not tested", "These tags have not passed a test here. To export anyway, write why:")
            if not (reason or "").strip():
                return "not tested"
            self.say(f"Exporting without a test: {reason.strip()}")
        return self.lab().export_m300()

    # ---- backup -------------------------------------------------------------------------------
    def backup(self, root=None):
        pack = self.pack_now()
        if pack is None:
            return None
        if root is None:
            workspace = getattr(self.app(), "workspace_file", None)
            root = os.path.join(os.path.dirname(workspace), "jobs") if workspace else filedialog.askdirectory()
        if not root:
            return None
        extra = {}
        settings = self.settings_text(pack)
        if settings:
            extra["gateway-settings.txt"] = settings
        if self.route.get() == "nodered" and self.app() is not None and os.path.exists(self.lab().flows_path()):
            with open(self.lab().flows_path(), encoding="utf-8") as f:
                extra["test-flow.json"] = f.read()
        try:
            folder = site_backup.save(root, pack, self.screen._last_values(), extra, self.tested if self.is_tested(pack) else None)
        except OSError as exc:
            self.say(f"The backup was not saved: {exc}")
            return None
        self.screen.backup_state = "tested" if self.is_tested(pack) else "NOT TESTED"
        self.screen.autosave()
        self.say(f"Backup saved in {folder}")
        return folder
