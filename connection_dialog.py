"""Add / Edit connection window, and the Test connection check behind it (read-only: it opens a link, or reads one word, and closes it again).
`host` is the protoprobe module (labels, fields, drivers): passed in, because protoprobe.py may run as __main__."""
import asyncio
import queue
import threading
import tkinter as tk
import uuid
from tkinter import ttk, messagebox

import help_content
import help_ui
import modbus_scan
import plc_catalog
import slmp_probe
import themes
import workspace

LABELS = {"ip": "PLC IP address", "port": "Port", "unit_id": "Unit ID", "baudrate": "Speed (baud)", "parity": "Parity", "stopbits": "Stop bits",
          "bytesize": "Data bits", "rack": "Rack", "slot": "Slot", "transport": "Send over", "xy_numbers": "X / Y numbers", "endpoint": "Server address", "local_ip": "This PC's IP",
          "device_instance": "Our device number", "device_ip": "Device IP address", "remote_device_instance": "Its device number", "device_port": "Port"}
CHOICES = {"baudrate": ("4800", "9600", "19200", "38400", "57600", "115200"), "parity": ("N", "E", "O"), "stopbits": ("1", "2"), "bytesize": ("7", "8"),
           "xy_numbers": ("not set", "octal", "hex")}
NUMBERS = {"port": (1, 65535), "device_port": (1, 65535), "unit_id": (0, 255), "rack": (0, 7), "slot": (0, 31), "baudrate": (300, 4000000),
           "device_instance": (0, 4194303), "remote_device_instance": (0, 4194303)}


def label_of(protocol, field):
    return "COM port" if (protocol, field) == ("modbus_rtu", "port") else LABELS.get(field, field)


def address_text(protocol, iface):
    """The connection's address the way an engineer writes it."""
    g = iface.get
    if protocol == "s7comm":
        return f"{g('ip', '')}, rack {g('rack', 0)}, slot {g('slot', 1)}" + (f", port {g('port')}" if g("port") else "")
    if protocol == "mc_protocol_3e":
        return f"{g('ip', '')}:{g('port', '')} {str(g('transport', 'tcp')).upper()}"
    if protocol == "modbus_tcp":
        return f"{g('ip', '')}:{g('port', 502)}, unit {g('unit_id', 1)}"
    if protocol == "modbus_rtu":
        return f"{g('port', '')}, {g('baudrate', 9600)} {g('bytesize', 8)}{g('parity', 'N')}{g('stopbits', 1)}, unit {g('unit_id', 1)}"
    if protocol == "opcua":
        return str(g("endpoint", ""))
    if protocol == "bacnet_ip":
        return f"{g('device_ip', '')}, device {g('remote_device_instance', '')}"
    return ", ".join(f"{k} {v}" for k, v in iface.items())


def problem(protocol, iface):
    """What is wrong with the typed settings, in words, or None."""
    for field, value in iface.items():
        name = label_of(protocol, field)
        if str(value).strip() == "":
            return f"{name} is empty."
        if field in NUMBERS and not (protocol == "modbus_rtu" and field == "port"):
            low, high = NUMBERS[field]
            if not isinstance(value, int) or not low <= value <= high:
                return f"{name} must be a whole number from {low} to {high}."
    if iface.get("transport", "tcp") not in ("tcp", "udp"):
        return "Send over must be tcp or udp (the one chosen under Open settings in the PLC)."
    return None


def check(protocol, iface, host, timeout=2.0):
    """(level, sentence, fix). level: ok / warn / fail. fix: {field: value} that made the PLC answer, or None. Runs in a worker thread."""
    if protocol == "mc_protocol_3e":
        used = str(iface.get("transport", "tcp"))
        res = slmp_probe.probe_one(iface["ip"], int(iface["port"]), used, iface.get("local_ip"), timeout)
        if res["status"] == "ok":
            return "ok", f"The PLC answered over {used.upper()} on port {iface['port']}.", None
        if res["status"] == "answered":
            return "warn", f"The PLC is reached, but {res['text']}.", None
        other = "udp" if used == "tcp" else "tcp"
        if slmp_probe.probe_one(iface["ip"], int(iface["port"]), other, iface.get("local_ip"), timeout)["status"] in ("ok", "answered"):
            return "fail", f"No answer over {used.upper()}, but the PLC answers over {other.upper()}.", {"transport": other}
        why = {"timeout": "No answer", "refused": "The port is closed"}.get(res["status"], res["text"] or "No answer")
        return "fail", f"{why} (TCP and UDP tried). Check the IP, and the port under Open settings in the PLC.", None
    if protocol in ("modbus_tcp", "modbus_rtu"):
        unit = int(iface.get("unit_id", 1))
        try:
            if protocol == "modbus_tcp":
                modbus_scan.read(iface["ip"], int(iface["port"]), unit, 3, 0, 1, timeout)
            else:
                modbus_scan.read_rtu(str(iface["port"]), int(iface["baudrate"]), iface["parity"], int(iface["stopbits"]), unit, 3, 0, 1, timeout,
                                     bytesize=int(iface["bytesize"]))
        except modbus_scan.ModbusError as exc:
            if "exception" in str(exc):          # it understood us and refused address 0: the link is fine
                return "ok", f"The device answered as unit {unit}. It has no register at address 0, which is normal.", None
            return "fail", f"Not connected: {exc}.", None
        return "ok", f"The device answered as unit {unit}.", None
    if protocol in ("s7comm", "opcua"):
        async def link():
            driver = host.DRIVER_FACTORY[protocol]({"interface": iface, "tags": []})
            try:
                await asyncio.wait_for(driver.connect(), 10)
            finally:
                await driver.disconnect()
        try:
            asyncio.run(link())
        except Exception as exc:                 # snap7 and asyncua raise their own kinds
            return "fail", "Not connected: " + str(host.explain_exception(exc, protocol, ip=iface.get("ip"))), None
        if protocol == "s7comm":
            return "ok", "The PLC accepted the link with this rack and slot. Read a Value shows if it also allows reading.", None
        return "ok", "The OPC UA server accepted the link without a login.", None
    return "warn", "This type cannot be tested here. Save it, then use Read a Value.", None


class ConnectionDialog(tk.Toplevel):
    def __init__(self, screen, host, existing=None, checker=check):
        super().__init__(screen)
        self.screen, self.app, self.host, self.existing, self.checker = screen, screen.app, host, existing, checker
        self.title("Edit Connection" if existing else "Add Connection")
        self.geometry("560x660")
        self.minsize(480, 540)
        self.grab_set()
        self.results, self.run, self.fix = queue.Queue(), 0, None
        self.vars, self.type_overrides, self._job = {}, {}, None
        self._build()
        self.render_fields()

    def _build(self):
        bottom = ttk.Frame(self)                 # packed first, at the bottom: a long hint can never push Save out of sight
        bottom.pack(side="bottom", fill="x", padx=12, pady=(4, 12))
        self.verdict = ttk.Label(bottom, text="", wraplength=520, justify="left")
        self.verdict.pack(anchor="w", pady=(0, 6))
        bar = ttk.Frame(bottom)
        bar.pack(fill="x")
        ttk.Button(bar, text="Save", command=self.save, style="Accent.TButton").pack(side="right")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        self.btn_test = ttk.Button(bar, text="Test connection", command=self.test)
        self.btn_test.pack(side="left")
        self.btn_fix = ttk.Button(bar, text="", command=self.apply_fix)
        ttk.Button(bar, text="Help", command=self.help).pack(side="left", padx=6)

        ex = self.existing
        top = ttk.Frame(self)
        top.pack(fill="x", padx=12, pady=(12, 0))
        top.columnconfigure(1, weight=1)

        def line(r, text):
            ttk.Label(top, text=text, width=17).grid(row=r, column=0, sticky="w", pady=3)
        line(0, "Name")
        self.name_entry = ttk.Entry(top)
        self.name_entry.insert(0, ex.name if ex else f"conn_{uuid.uuid4().hex[:4]}")
        self.name_entry.grid(row=0, column=1, sticky="ew")
        if ex:
            self.name_entry.configure(state="disabled")
        line(1, "PLC type")
        entries = plc_catalog.dropdown_entries()
        self.type_texts = ["(not in the list: choose the protocol)"] + [t for t, _ in entries]
        self.type_key_of = {t: k for t, k in entries}
        self.type_cb = ttk.Combobox(top, values=self.type_texts, state="readonly")
        self.type_cb.set(next((t for t, k in entries if ex and k == ex.plc_type), self.type_texts[0]))
        self.type_cb.grid(row=1, column=1, sticky="ew")
        line(2, "Protocol")
        labels = self.host.PROTOCOL_LABELS
        self.key_of = {v: k for k, v in labels.items()}
        self.protocol_cb = ttk.Combobox(top, values=list(labels.values()), state="readonly")
        self.protocol_cb.set(labels[ex.protocol if ex else "mc_protocol_3e"])
        self.protocol_cb.grid(row=2, column=1, sticky="ew")

        self.fields = ttk.Frame(self)
        self.fields.pack(fill="x", padx=12, pady=(8, 0))

        extra = ttk.Frame(self)
        extra.pack(fill="x", padx=12, pady=(8, 0))
        ttk.Label(extra, text="Read every", width=17).pack(side="left")
        self.poll_var = tk.StringVar(self, value=str(ex.poll_interval_s if ex else 2.0))
        ttk.Entry(extra, textvariable=self.poll_var, width=7).pack(side="left")
        ttk.Label(extra, text="seconds").pack(side="left", padx=6)
        self.enabled_var = tk.BooleanVar(self, value=ex.enabled if ex else True)
        ttk.Checkbutton(extra, text="Include in Start All", variable=self.enabled_var).pack(side="left", padx=12)
        self.hint = ttk.Label(self, text="", foreground=themes.colour("muted"), wraplength=520, justify="left")
        self.hint.pack(anchor="w", padx=12, pady=(8, 0))
        self.type_cb.bind("<<ComboboxSelected>>", self.type_chosen)
        self.protocol_cb.bind("<<ComboboxSelected>>", self.protocol_chosen)

    @property
    def chosen_protocol(self):
        return self.key_of[self.protocol_cb.get()]

    def render_fields(self):
        typed_ip = self.vars["ip"].get().strip() if "ip" in self.vars else None      # an IP already typed survives a change of PLC type
        if typed_ip in {dict(f).get("ip") for f in self.host.INTERFACE_FIELDS.values()}:
            typed_ip = None
        for child in self.fields.winfo_children():
            child.destroy()
        self.vars.clear()
        protocol, ex = self.chosen_protocol, self.existing
        old = ex.interface if ex and ex.protocol == protocol else {}
        for field, default in self.host.INTERFACE_FIELDS[protocol]:
            value = self.type_overrides.get(field, old.get(field, default))
            if field == "ip" and (typed_ip or ex):
                value = typed_ip or ex.interface.get("ip", default)
            self._field(protocol, field, str(value))
        chosen = self.type_key_of.get(self.type_cb.get())
        self.hint.configure(text=plc_catalog.describe(chosen) if chosen else "")
        self.forget_test()

    def _field(self, protocol, field, value):
        row = ttk.Frame(self.fields)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label_of(protocol, field), width=17).pack(side="left")
        var = self.vars[field] = tk.StringVar(self, value=value)
        var.trace_add("write", lambda *_: self.forget_test())
        com = protocol == "modbus_rtu" and field == "port"
        if field == "transport":
            for key in ("tcp", "udp"):
                ttk.Radiobutton(row, text=key.upper(), value=key, variable=var).pack(side="left", padx=(0, 12))
        elif com:
            def labels():
                return [modbus_scan.port_label(*p) for p in modbus_scan.list_ports()]
            box = ttk.Combobox(row, textvariable=var, values=labels(), width=30, postcommand=lambda: box.configure(values=labels()))
            box.pack(side="left")
            ports = modbus_scan.list_ports()
            if self.existing is None and value not in dict(ports):
                var.set(modbus_scan.first_wired(ports) or value)                     # a new connection: the USB adapter that is plugged in
            var.set(next((label for label in labels() if modbus_scan.port_of(label) == var.get()), var.get()))
        elif field in CHOICES:
            ttk.Combobox(row, textvariable=var, values=CHOICES[field], width=23, state="readonly" if field in ("parity", "xy_numbers") else "normal").pack(side="left")
        else:
            ttk.Entry(row, textvariable=var, width=36 if field == "endpoint" else 25).pack(side="left")
        words = ("The USB-RS485 adapter on this PC. It is chosen by itself when it is plugged in; open the list after plugging it in later." if com
                 else help_content.FIELD_HELP.get(field))
        if words:
            note = ttk.Label(self.fields, text=words, foreground=themes.colour("muted"), wraplength=500, justify="left")
            ttk.Button(row, text="?", width=2, command=lambda: note.pack_forget() if note.winfo_manager() else note.pack(anchor="w", after=row)).pack(
                side="left", padx=6)

    def type_chosen(self, *_):
        self.type_overrides.clear()
        key = self.type_key_of.get(self.type_cb.get())
        plc = plc_catalog.get(key) if key else None
        if plc and plc.driver:
            self.protocol_cb.set(self.host.PROTOCOL_LABELS[plc.driver])
            self.type_overrides.update(plc.interface)
            if key in plc_catalog.XY_NUMBERS:
                self.type_overrides["xy_numbers"] = plc_catalog.XY_NUMBERS[key]
        self.render_fields()

    def protocol_chosen(self, *_):
        self.type_cb.set(self.type_texts[0])     # choosing a protocol by hand means no PLC type
        self.type_overrides.clear()
        self.render_fields()

    def interface(self):
        """The typed settings; what this form has no field for (a timeout, this PC's IP for Mitsubishi, the Test lab's S7 port) is kept."""
        out = {}
        if self.existing and self.existing.protocol == self.chosen_protocol:
            out.update(self.existing.interface)
        out.update({k: self.host.coerce(modbus_scan.port_of(v.get()) if k == "port" else v.get().strip()) for k, v in self.vars.items()})
        return out

    # ---- test

    def forget_test(self):
        """A result belongs to the settings that were tested: any change removes it."""
        self.run += 1
        self.fix = None
        self.verdict.configure(text="")
        self.btn_fix.pack_forget()
        self.btn_test.configure(state="normal")

    def say(self, text, role):
        self.verdict.configure(text=text, foreground=themes.colour(role))

    def test(self):
        self.forget_test()
        protocol, iface = self.chosen_protocol, self.interface()
        wrong = problem(protocol, iface)
        if wrong:
            return self.say(wrong, "fail")
        run = self.run
        self.btn_test.configure(state="disabled")
        self.say("Testing...", "muted")

        def work():
            try:
                result = self.checker(protocol, iface, self.host)
            except Exception as exc:             # a driver library can raise anything; the window must not stay on "Testing..."
                result = ("fail", f"Not connected: {exc}", None)
            self.results.put((run, result))
        threading.Thread(target=work, daemon=True).start()
        self._job = self.after(100, self._pump)

    def _pump(self):
        waiting = str(self.btn_test["state"]) == "disabled"
        while not self.results.empty():
            run, (level, text, fix) = self.results.get()
            if run != self.run:
                continue
            waiting = False
            self.btn_test.configure(state="normal")
            self.say(text, level)
            self.fix = fix
            if fix:
                self.btn_fix.configure(text="Use " + ", ".join(str(v).upper() for v in fix.values()))
                self.btn_fix.pack(side="left", padx=6)
        if waiting:
            self._job = self.after(100, self._pump)

    def destroy(self):
        if self._job:
            self.after_cancel(self._job)
        super().destroy()

    def apply_fix(self):
        for field, value in (self.fix or {}).items():
            self.vars[field].set(value)
        self.test()

    def help(self):
        self.grab_release()                      # else the Help window could not be clicked
        self.app.show_help("connections")

    # ---- save

    def save(self):
        name = self.name_entry.get().strip()
        if not name:
            return self.say("Type a name for this connection.", "fail")
        if not self.existing and name in self.app.connections:
            return self.say(f"There is already a connection called {name}.", "fail")
        plc_type = self.type_key_of.get(self.type_cb.get())
        if plc_type and not plc_catalog.get(plc_type).driver:
            messagebox.showinfo("Not supported yet", f"ProtoProbe cannot connect to {plc_catalog.get(plc_type).label} yet.\n"
                                "Pick another PLC type, or choose the protocol by hand below.")
            return
        protocol, iface = self.chosen_protocol, self.interface()
        wrong = problem(protocol, iface)
        if wrong:
            return self.say(wrong, "fail")
        try:
            poll = float(self.poll_var.get())
            if not workspace.POLL_MIN_S <= poll <= workspace.POLL_MAX_S:
                raise ValueError
        except ValueError:
            return self.say(f"Read every must be from {workspace.POLL_MIN_S} to {workspace.POLL_MAX_S:g} seconds.", "fail")
        if self.existing:
            c = self.existing
            c.protocol, c.interface, c.plc_type, c.poll_interval_s, c.enabled = protocol, iface, plc_type, poll, self.enabled_var.get()
            if c.thread is not None and c.thread.is_alive():      # it is being read now: carry on with the new settings
                if c.enabled:
                    c.thread.interval_s = poll
                    self.app.restart_poller(c)
                else:
                    c.thread.stop()
        else:
            self.app.connections[name] = self.host.Connection(name, protocol, iface, plc_type, self.enabled_var.get(), poll)
        self.screen.refresh()
        self.screen.conn_tree.selection_set(name)
        self.screen.show_selected()
        self.app.refresh_dashboard()
        self.destroy()
