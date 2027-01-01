"""The Modbus test screen: find a device, read it and look at the traffic, all on one page. READ ONLY (modbus_scan.py has functions 1 to 4 only)."""
import csv
import ipaddress
import json
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog

import modbus_scan
import themes
import ui_style

MODES = ("Modbus TCP", "Modbus RTU (serial)", "RTU over TCP gateway")
MAX_PAIRS = 4
BAUDS = ("300", "600", "1200", "2400", "4800", "7200", "9600", "14400", "19200", "38400", "56000", "57600", "115200", "128000", "256000")
COLOURS = {"Yellow": "#f5e663", "Cyan": "#7fe0e0", "Magenta": "#e58be5", "Green": "#9be59b", "Orange": "#f5b05a", "Blue": "#9cc8f5", "Grey": "#c8c8c8"}
FLOWS = ("none", "rts/cts", "xon/xoff")
STYLES = ("Plain", "5-digit (40001)", "6-digit (400001)")
REFERENCE = {1: 0, 2: 1, 3: 4, 4: 3}             # the leading digit of a reference number, per function
SETUP_FIELDS = ("host", "port", "unit", "start", "count", "timeout", "every", "retries", "delay", "keep", "gap")
SETUP_CHECKS = ("dtr", "rts", "hex_address", "zeros", "autoscroll")

UNKNOWN_IP_STEPS = (
    "1. Search this network: press Search IP, choose the network adapter your cable is in, then Start.\n\n"
    "2. Nothing found? The device is probably on another address range. Connect the laptop straight to the device and use "
    "Network tools > Capture traffic (needs administrator): the device's address often shows in what it sends.\n\n"
    "3. Still nothing? Read the address from the machine itself: the HMI's system or network settings page, the PLC project "
    "(TIA Portal, GX Works), or the label and manual of the device.\n\n"
    "Trying factory default ranges with a temporary second IP address on this laptop is not built yet."
)


class ModbusTestScreen(ttk.Frame):
    def __init__(self, parent, app, adapters=None, add_tags=None):
        super().__init__(parent)
        self.app = app
        self._adapters_fn = adapters or (lambda: [])
        self._add_tags_fn = add_tags
        self.stats = modbus_scan.Stats()
        self._queue = queue.Queue()
        self._polling = self._busy = False
        self._stop_sweep = threading.Event()
        self._stop_search = threading.Event()
        self._searching = False
        self._tid = 0
        self._last = None
        self._record = None
        self._frame_rtu = False
        self._adapters = []
        self.notes = {}                           # (device id, function, address) -> [description, colour name]
        self._scan_words, self._scan_request = [], None
        self._address_scanning = False
        self._stop_address = threading.Event()

        ttk.Label(self, text="Modbus test", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(12, 0))
        self._wrapped(self, "Find a Modbus device and read it. Reading only: this screen cannot write.").pack(fill="x", padx=20)
        self._build_device()
        self.body = ttk.Frame(self)               # read settings and values; Search IP takes this space while it is open
        self._build_bottom()                      # packed to the bottom first, so it is never pushed off the page
        self.body.pack(fill="both", expand=True)
        self._build_search()
        self._build_read()
        self._build_actions()
        self._build_table()
        self._build_address()
        self.after(150, self._pump)

    # --- layout -----------------------------------------------------------------------------------------------
    def _wrapped(self, parent, text, colour="muted"):
        label = ttk.Label(parent, text=text, foreground=themes.colour(colour), justify="left")
        label.bind("<Configure>", lambda e: label.configure(wraplength=max(e.width - 4, 200)))
        return label

    def _row(self, parent, pady=3):
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=8, pady=pady)
        return row

    def _entry(self, parent, label, default, width):
        if label:
            ttk.Label(parent, text=label).pack(side="left")
        entry = ttk.Entry(parent, width=width)
        entry.insert(0, default)
        entry.pack(side="left", padx=(4, 10))
        return entry

    def _combo(self, parent, values, width, current=0, command=None):
        box = ttk.Combobox(parent, state="readonly", width=width, values=list(values))
        if values:
            box.current(current)
        if command:
            box.bind("<<ComboboxSelected>>", lambda e: command())
        box.pack(side="left", padx=(0, 10))
        return box

    def _button(self, parent, text, command, side="left", **kw):
        button = ttk.Button(parent, text=text, command=command, **kw)
        button.pack(side=side, padx=(0, 6))
        return button

    def _build_device(self):
        box = ttk.LabelFrame(self, text="1. Device")
        box.pack(fill="x", padx=20, pady=(4, 2))
        self.device_box = box
        row = self._row(box)
        self.mode = self._combo(row, MODES, 22, command=self._mode_changed)
        self.net = ttk.Frame(row)
        self.net.pack(side="left")
        self.host = self._entry(self.net, "IP", "", 15)
        self.search_btn = self._button(self.net, "Search IP", self.toggle_search, style="Accent.TButton")
        self.port_label = ttk.Label(self.net, text="Port")
        self.port_label.pack(side="left")
        self.port = self._entry(self.net, "", "502", 6)
        self.ser = ttk.Frame(row)
        ttk.Label(self.ser, text="COM").pack(side="left")
        self.com = ttk.Combobox(self.ser, width=26, values=[], postcommand=self.refresh_ports)
        self._known_ports = self._port_timer = None
        self.com.pack(side="left", padx=(4, 6))
        self._button(self.ser, "Refresh", self.refresh_ports)
        self.serial_scan_btn = ttk.Button(row, text="Scan serial", command=self.toggle_search, style="Accent.TButton")
        self.unit_row = ttk.Frame(row)
        self.unit_row.pack(side="left")
        self.unit = self._entry(self.unit_row, "Device ID", "1", 4)

        self.serial_row = ttk.Frame(box)
        ttk.Label(self.serial_row, text="Baud").pack(side="left", padx=(0, 4))
        self.baud = ttk.Combobox(self.serial_row, width=7, values=list(BAUDS))
        self.baud.set("9600")
        self.baud.pack(side="left", padx=(0, 10))
        ttk.Label(self.serial_row, text="Parity").pack(side="left", padx=(0, 4))
        self.parity = self._combo(self.serial_row, modbus_scan.PARITIES.values(), 6)
        ttk.Label(self.serial_row, text="Data bits").pack(side="left", padx=(0, 4))
        self.bytesize = self._combo(self.serial_row, ("8", "7"), 3)
        ttk.Label(self.serial_row, text="Stop bits").pack(side="left", padx=(0, 4))
        self.stopbits = self._combo(self.serial_row, ("1", "2"), 3)

        self.details = ttk.Frame(box)
        line = self._row(self.details, pady=0)
        self.timeout = self._entry(line, "Response timeout (s)", "2", 4)
        self.retries = self._entry(line, "Retries", "0", 3)
        self.delay = self._entry(line, "Delay between reads (ms)", "0", 5)
        self.serial_details = self._row(self.details, pady=(3, 0))
        ttk.Label(self.serial_details, text="Flow control").pack(side="left", padx=(0, 4))
        self.flow = self._combo(self.serial_details, FLOWS, 9)
        self.dtr, self.rts = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        for text, var in (("DTR on", self.dtr), ("RTS on", self.rts)):
            ttk.Checkbutton(self.serial_details, text=text, variable=var).pack(side="left", padx=(0, 10))
        self.gap = self._entry(self.serial_details, "Inter-frame delay (µs)", "0", 7)
        self.serial_details.pack_forget()

        row = self.setup_row = self._row(box)
        self._button(row, "Connection details", self.toggle_details)
        self._button(row, "Open setup", self.open_setup)
        self._button(row, "Save setup", self.save_setup)
        self.unknown_btn = self._button(row, "I don't know the IP", self.show_unknown_help, side="right")

    def _build_search(self):
        box = self.search_box = ttk.LabelFrame(self, text="Scanner")            # shown under Device in place of the values
        self.net_scan = ttk.Frame(box)
        self.net_scan.pack(fill="x")
        row = self._row(self.net_scan)
        self.scan_protocol = self._combo(row, ("Modbus TCP", "RTU over TCP"), 14)
        ttk.Label(row, text="Network adapter").pack(side="left", padx=(0, 4))
        self.adapter = self._combo(row, [], 34, command=self._adapter_chosen)
        self.parallel = self._entry(row, "Parallel", "16", 4)
        row = self._row(self.net_scan)
        self.ip_from = self._entry(row, "IP from", "", 14)
        self.ip_to = self._entry(row, "to", "", 14)
        self.ports = self._entry(row, "Ports", "502", 9)

        self.serial_scan = ttk.Frame(box)
        self.scan_bauds, self.scan_bits, self.scan_parities, self.scan_stops = {}, {}, {}, {}

        def checks(title, store, values, on):
            row = self._row(self.serial_scan, pady=0)
            ttk.Label(row, text=title, width=9).pack(side="left")
            for value in values:
                store[value] = tk.BooleanVar(value=value in on)
                ttk.Checkbutton(row, text=value, variable=store[value]).pack(side="left", padx=(0, 6))
        checks("Baud", self.scan_bauds, BAUDS[:8], ("9600",))
        checks("", self.scan_bauds, BAUDS[8:], ("19200",))
        checks("Data bits", self.scan_bits, ("8", "7"), ("8",))
        checks("Parity", self.scan_parities, ("None", "Even", "Odd"), ("None", "Even"))
        checks("Stop bits", self.scan_stops, ("1", "2"), ("1",))

        row = self.request_row = self._row(box)
        self.ids = self._entry(row, "Device IDs", "1-10", 7)
        self.scan_fn = self._combo(row, modbus_scan.FUNCTIONS.values(), 21, current=2)
        self.scan_address = self._entry(row, "address", "0", 6)
        self.scan_count = self._entry(row, "length", "1", 4)
        row = self._row(box)
        self.scan_timeout = self._entry(row, "Response timeout (s)", "0.5", 4)
        self.scan_retries = self._entry(row, "Retry on timeout", "0", 3)
        self.search_start = self._button(row, "Start", self.start_search, style="Accent.TButton")
        self._button(row, "Stop", self._stop_search.set)
        self._button(row, "Close", self.toggle_search, side="right")
        self.progress = ttk.Progressbar(box, mode="determinate")
        self.progress.pack(fill="x", padx=8, pady=2)
        self.search_status = self._wrapped(box, "No scan run yet")
        self.search_status.pack(fill="x", padx=8)
        row = ttk.Frame(box)
        row.pack(side="bottom", fill="x", padx=8, pady=3)
        self._button(row, "Use selected", self.use_selected)
        self._button(row, "Clear", self.clear_results)
        self._button(row, "Export results", self.export_results)
        self.found = ttk.Treeview(box, columns=("where", "port", "id", "note"), show="headings", height=3)
        for col, head, width in (("where", "IP address / serial", 170), ("port", "Port", 80), ("id", "Device ID", 80), ("note", "Answer", 320)):
            self.found.heading(col, text=head)
            self.found.column(col, width=width, minwidth=50, anchor="w")
        self.found.pack(fill="both", expand=True, padx=8, pady=2)
        self.found.bind("<Double-1>", lambda e: self.use_selected())

    def _build_read(self):
        box = self.read_box = ttk.LabelFrame(self.body, text="2. What to read")
        box.pack(fill="x", padx=20, pady=2)
        row = self._row(box)
        self.fn = self._combo(row, modbus_scan.FUNCTIONS.values(), 21, current=2, command=self._redraw)
        self.start = self._entry(row, "from", "0", 6)
        self.count = self._entry(row, "count", "20", 5)
        self.fmt = self._combo(row, modbus_scan.FORMATS, 8, command=self._redraw)
        self.order = self._combo(row, modbus_scan.WORD_ORDERS.values(), 21, command=self._redraw)
        self._button(row, "Display definition", self.toggle_display, side="right")
        self.display = ttk.Frame(box)
        line = self._row(self.display, pady=0)
        self.every = self._entry(line, "Scan rate (s)", "1", 4)
        ttk.Label(line, text="Address style").pack(side="left", padx=(0, 4))
        self.style = self._combo(line, STYLES, 15, command=self._redraw)
        ttk.Label(line, text="Address base").pack(side="left")
        self.base = tk.IntVar(value=0)
        for value in (0, 1):
            ttk.Radiobutton(line, text=str(value), variable=self.base, value=value, command=self._redraw).pack(side="left", padx=(4, 4))
        self.hex_address, self.zeros = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
        for text, var in (("Hex addresses", self.hex_address), ("Leading zeros", self.zeros)):
            ttk.Checkbutton(line, text=text, variable=var, command=self._redraw).pack(side="left", padx=(10, 0))
        line = self._row(self.display, pady=(3, 0))
        ttk.Label(line, text="Columns").pack(side="left", padx=(0, 4))
        self.columns = self._combo(line, [str(n) for n in range(1, MAX_PAIRS + 1)], 3, current=2, command=self._redraw)
        self.keep = self._entry(line, "Traffic lines kept", "200", 6)
        self.autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(line, text="Autoscroll traffic", variable=self.autoscroll).pack(side="left")

    def _build_actions(self):
        row = ttk.Frame(self.body)
        row.pack(fill="x", padx=20, pady=(4, 2))
        self._button(row, "Read once", self.read_once, style="Accent.TButton")
        self.poll_btn = self._button(row, "Start polling", self.toggle_poll)
        self._button(row, "Stop", self.stop_all)
        self._button(row, "Find device IDs", self.sweep)
        self._button(row, "Address scan", self.toggle_address)
        self._button(row, "Reset counters", self.reset_stats)
        self.stats_label = self._wrapped(self.body, self.stats.line())
        self.stats_label.pack(fill="x", padx=20)
        self.status = self._wrapped(self.body, "")
        self.status.pack(fill="x", padx=20)

    def _build_address(self):
        box = self.address_box = ttk.LabelFrame(self, text="Address scan")       # shown under Device in place of the values
        row = self._row(box)
        self.range_start = self._entry(row, "from", "0", 7)
        self.range_length = self._entry(row, "length", "200", 7)
        self.per_query = self._entry(row, "Registers per query", "50", 4)
        self._button(row, "Start", self.start_address_scan, style="Accent.TButton")
        self._button(row, "Stop", self._stop_address.set)
        self._button(row, "Close", self.toggle_address, side="right")
        self.range_note = self._wrapped(box, "")
        self.range_note.pack(fill="x", padx=8)
        self.range_progress = ttk.Progressbar(box, mode="determinate")
        self.range_progress.pack(fill="x", padx=8, pady=2)
        row = ttk.Frame(box)
        row.pack(side="bottom", fill="x", padx=8, pady=3)
        self.find_value = self._entry(row, "Find value", "", 12)
        self.find_value.bind("<Return>", lambda e: self.find_next())
        self._button(row, "Find next", self.find_next)
        self._button(row, "Export", self.export_scan)
        frame = ttk.Frame(box)
        frame.pack(fill="both", expand=True, padx=8, pady=2)
        self.range_tree = ttk.Treeview(frame, columns=("address", "value"), show="headings", height=3)
        for col, head in (("address", "Address"), ("value", "Value")):
            self.range_tree.heading(col, text=head)
            self.range_tree.column(col, width=200, anchor="center")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.range_tree.yview)
        self.range_tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.range_tree.pack(side="left", fill="both", expand=True)

    def toggle_address(self):
        if self.address_box.winfo_manager():
            self._close_address()
            return
        self._close_search()
        self.body.pack_forget()
        self.address_box.pack(fill="both", expand=True, padx=20, pady=2)
        order = self.order.get().split(" ")[0]
        self.range_note.configure(text=f"Reads {self.fn.get()} from device {self.unit.get()} in blocks; values shown as {self.fmt.get()} {order}.")

    def _close_address(self):
        if self.address_box.winfo_manager():
            self._stop_address.set()
            self.address_box.pack_forget()
            self.body.pack(fill="both", expand=True)

    def start_address_scan(self):
        if self._busy:
            self.range_note.configure(text="A read is still running: press Stop on it first.")
            return
        p = self._params()
        if not p:
            self.range_note.configure(text="Check the device settings: an address or a number is missing.")
            return
        try:
            start, length, per_query = self._parse_address(self.range_start.get(), p["fn"]), int(self.range_length.get()), int(self.per_query.get())
            if not (0 <= start <= 65535 and 1 <= length <= 65536 - start and 1 <= per_query <= modbus_scan.MAX_COUNT[p["fn"]]):
                raise ValueError
        except ValueError as exc:
            if str(exc).startswith("Reference"):
                self.range_note.configure(text=str(exc))
                return
            self.range_note.configure(text=f"Use addresses 0 to 65535 and 1 to {modbus_scan.MAX_COUNT[p['fn']]} registers per query.")
            return
        self._busy = self._address_scanning = True
        self._stop_address.clear()
        self._scan_words, self._scan_request = [None] * length, dict(p, start=start)
        self.range_progress.configure(maximum=length, value=0)
        self._draw_scan()
        read = self._reader(p, self.stats)
        stop = self._stop_address.is_set

        def work():
            failed = 0
            try:
                for first, count, result, error in modbus_scan.read_range(read, p["unit"], p["fn"], start, length, per_query, p["timeout"], stop):
                    failed += error is not None
                    self._queue.put(("block", p, (first, count, result, error)))
                    time.sleep(p["delay"])
            finally:
                self._queue.put(("scanned", p, ("Stopped. " if stop() else "Finished. ") + (f"{failed} block(s) failed (shown as --)." if failed else "")))
        threading.Thread(target=work, daemon=True).start()

    def scan_rows(self):
        p = self._scan_request
        if not p:
            return []
        if p["fn"] in (1, 2):
            return [(p["start"] + i + self.base.get(), "--" if v is None else str(v)) for i, v in enumerate(self._scan_words)]
        order = list(modbus_scan.WORD_ORDERS)[self.order.current()]
        return modbus_scan.format_sparse(self._scan_words, p["start"], self.base.get(), self.fmt.get(), order)

    def _draw_scan(self):
        self.range_tree.delete(*self.range_tree.get_children())
        for address, value in self.scan_rows():
            self.range_tree.insert("", "end", values=(self._address(address, self._scan_request["fn"]), value))

    def find_next(self):
        wanted = self.find_value.get().strip().lower()
        items = self.range_tree.get_children()
        if not wanted or not items:
            return
        chosen = self.range_tree.selection()
        after = items.index(chosen[0]) + 1 if chosen else 0
        for item in items[after:] + items[:after]:
            if str(self.range_tree.item(item)["values"][1]).lower() == wanted:
                self.range_tree.selection_set(item)
                self.range_tree.see(item)
                self.range_note.configure(text=f"Found at address {self.range_tree.item(item)['values'][0]}. Find next goes on from there.")
                return
        self.range_note.configure(text=f"{self.find_value.get()} is not in the values read.")

    def export_scan(self, path=None):
        if not self.scan_rows():
            self.range_note.configure(text="Run a scan first, then export it.")
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")], title="Export the address scan")
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    out = csv.writer(f)
                    out.writerow(["address", "value"])
                    out.writerows(self.scan_rows())
            except OSError as exc:
                self.range_note.configure(text=f"Could not save: {exc}")

    # --- descriptions and colours -----------------------------------------------------------------------------
    def note_key(self, address_shown):
        p = self._last[0]
        return (p.get("unit", 1), p["fn"], address_shown - self.base.get())

    def set_note(self, key, description=None, colour=None):
        """description / colour: None keeps what is there, "" removes it."""
        old = self.notes.get(key, ["", ""])
        note = [old[0] if description is None else description.strip(), old[1] if colour is None else colour]
        if any(note):
            self.notes[key] = note
        else:
            self.notes.pop(key, None)
        if colour and self.columns.current() != 0:
            self.columns.current(0)                              # a colour is a whole row, so it needs one column
            self.status.configure(text="Switched to one column so the colour marks only this register.", foreground=themes.colour("muted"))
        self._redraw()

    def _table_menu(self, event):
        item, column = self.tree.identify_row(event.y), self.tree.identify_column(event.x)
        if not item or not column or not self._last:
            return
        rows = self.rows()
        pair = (int(column[1:]) - 1) // 2
        index = self.tree.index(item) + pair * len(self.tree.get_children())
        if index >= len(rows):
            return
        key = self.note_key(rows[index][0])
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Description...", command=lambda: self._ask_note(key))
        colours = tk.Menu(menu, tearoff=False)
        for name, value in COLOURS.items():
            colours.add_command(label=name, background=value, foreground="#000000", command=lambda n=name: self.set_note(key, colour=n))
        menu.add_cascade(label="Colour", menu=colours)
        menu.add_command(label="Remove colour", command=lambda: self.set_note(key, colour=""))
        menu.tk_popup(event.x_root, event.y_root)

    def _ask_note(self, key):
        text = simpledialog.askstring("Description", f"Description for address {key[2] + self.base.get()}:",
                                      initialvalue=self.notes.get(key, ["", ""])[0], parent=self)
        if text is not None:
            self.set_note(key, description=text)

    def _explain_line(self, event):
        line = self.raw.index(f"@{event.x},{event.y}").split(".")[0]
        text = self.raw.get(f"{line}.0", f"{line}.end")
        for marker, kind in (("Request : ", "request"), ("Response: ", "answer")):
            if marker in text:
                break
        else:
            return
        try:
            said = modbus_scan.decode_message(text.split(marker, 1)[1], "rtu" in self.raw.tag_names(f"{line}.0"), kind)
        except modbus_scan.ModbusError as exc:
            said = [str(exc)]
        self.explain.configure(text="   |   ".join(said))

    def copy_traffic(self, line, only_bytes=False):
        text = self.raw.get(f"{line}.0", f"{line}.end")
        if only_bytes:
            text = text.split(": ", 1)[-1]
        self.clipboard_clear()
        self.clipboard_append(text)

    def _traffic_menu(self, event):
        line = self.raw.index(f"@{event.x},{event.y}").split(".")[0]
        if not self.raw.get(f"{line}.0", f"{line}.end"):
            return
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Copy line", command=lambda: self.copy_traffic(line))
        menu.add_command(label="Copy bytes", command=lambda: self.copy_traffic(line, True))
        menu.tk_popup(event.x_root, event.y_root)

    def _build_bottom(self):
        row = ttk.Frame(self)
        row.pack(side="bottom", fill="x", padx=20, pady=(2, 8))
        self.show_traffic = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Show traffic", variable=self.show_traffic, command=self._traffic_toggled).pack(side="left", padx=(0, 10))
        self._button(row, "Decode pasted bytes", self.open_decoder)
        self.record_btn = self._button(row, "Record to file", self.toggle_record)
        self._button(row, "Copy", self.copy_table)
        self._button(row, "Export", self.export_csv)
        self._button(row, "Add to tags", self.add_to_tags, side="right")
        self.raw = tk.Text(self.body, height=5, font=("Consolas", 9))       # the traffic, newest last
        self.raw.bind("<ButtonRelease-1>", self._explain_line)
        self.raw.bind("<Button-3>", self._traffic_menu)
        self.raw.tag_configure("bad", foreground=themes.colour("fail"))
        self.explain = self._wrapped(self.body, "Click a traffic line to see what it says.")
        self.app.dark_aware_texts.append(self.raw)

    def _build_table(self):
        self.table_frame = ttk.Frame(self.body)
        self.table_frame.pack(fill="both", expand=True, padx=20, pady=4)
        cols = [f"{kind}{i}" for i in range(MAX_PAIRS) for kind in ("a", "v")]
        self.tree = ttk.Treeview(self.table_frame, columns=cols, show="headings", height=3)
        for col in cols:
            self.tree.heading(col, text="Address" if col[0] == "a" else "Value")
            self.tree.column(col, width=80, minwidth=40, anchor="center")
        self.tree.configure(displaycolumns=cols[:6])
        for name, value in COLOURS.items():
            self.tree.tag_configure(name, background=value, foreground="#000000")
        self.tree.bind("<Button-3>", self._table_menu)
        bar = ttk.Scrollbar(self.table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

    # --- showing and hiding parts -----------------------------------------------------------------------------
    def _mode_changed(self):
        mode = self.mode.current()
        for widget in (self.net, self.ser, self.unit_row, self.serial_row, self.serial_details):
            widget.pack_forget()
        if mode == 1:
            self.ser.pack(side="left")
            self.serial_row.pack(fill="x", padx=8, pady=3, before=self.details if self.details.winfo_manager() else self.setup_row)
            self.serial_details.pack(fill="x", padx=8, pady=(3, 0))
            self.refresh_ports()
            if self._port_timer is None:
                self._port_timer = self.after(2000, self._watch_ports)
            if self.timeout.get() == "2":
                self.timeout.delete(0, "end")
                self.timeout.insert(0, "1")
        else:
            self.net.pack(side="left")
        self.unit_row.pack(side="left")
        self._close_search()
        self.search_btn.pack_forget()
        if mode != 1:
            self.search_btn.pack(in_=self.net, side="left", padx=(0, 6), before=self.port_label)
        self.serial_scan_btn.pack_forget()
        if mode == 1:
            self.serial_scan_btn.pack(side="left", padx=(0, 6))
        self.unknown_btn.state(["!disabled"] if mode == 0 else ["disabled"])
        self._close_address()

    def toggle_details(self):
        if self.details.winfo_manager():
            self.details.pack_forget()
        else:
            self.details.pack(fill="x", pady=(0, 2), before=self.setup_row)

    def toggle_display(self):
        if self.display.winfo_manager():
            self.display.pack_forget()
        else:
            self.display.pack(fill="x", pady=(0, 4))

    def _traffic_toggled(self):
        if self.show_traffic.get():
            self.explain.pack(side="bottom", fill="x", padx=20, pady=(0, 4), before=self.table_frame)
            self.raw.pack(side="bottom", fill="x", padx=20, pady=(0, 2), before=self.table_frame)
        else:
            self.raw.pack_forget()
            self.explain.pack_forget()

    def toggle_search(self):
        if self.search_box.winfo_manager():
            self._close_search()
            return
        self._close_address()
        self.body.pack_forget()
        self.search_box.pack(fill="both", expand=True, padx=20, pady=2)
        self.net_scan.pack_forget()
        self.serial_scan.pack_forget()
        if self.mode.current() == 1:
            self.serial_scan.pack(fill="x", before=self.request_row)
            return
        self.net_scan.pack(fill="x", before=self.request_row)
        self.scan_protocol.current(1 if self.mode.current() == 2 else 0)
        self._adapters = self._adapters_fn()
        names = [f"{a['name']}  {a['ip']}" for a in self._adapters]
        self.adapter.configure(values=names)
        wired = [i for i, a in enumerate(self._adapters) if a.get("kind") == "Ethernet"]
        if not names:
            self.search_status.configure(text="No network adapter found: type the two addresses yourself")
        elif len(names) == 1 or len(wired) == 1:
            self.adapter.current(wired[0] if len(wired) == 1 else 0)
            self._adapter_chosen()
        else:
            self.search_status.configure(text="Choose the adapter your device's cable is in")

    def _close_search(self):
        if self.search_box.winfo_manager():
            self._stop_search.set()
            self.search_box.pack_forget()
            self.body.pack(fill="both", expand=True)

    def _adapter_chosen(self):
        index = self.adapter.current()
        if index < 0:
            return
        chosen = self._adapters[index]
        try:                                                        # the adapter's subnet mask gives the range, at most a /24
            net = ipaddress.IPv4Network(f"{chosen['ip']}/{chosen.get('mask') or '255.255.255.0'}", strict=False)
            if net.prefixlen < 24:
                net = ipaddress.IPv4Network(f"{chosen['ip']}/24", strict=False)
        except ValueError:
            return
        first, last = net.network_address + 1, net.broadcast_address - 1
        for entry, value in ((self.ip_from, first), (self.ip_to, max(first, last))):
            entry.delete(0, "end")
            entry.insert(0, str(value))

    def show_unknown_help(self):
        win = tk.Toplevel(self)
        win.title("I don't know the IP")
        win.geometry("520x360")
        self._wrapped(win, UNKNOWN_IP_STEPS, "fg").pack(fill="x", padx=16, pady=12)
        row = ttk.Frame(win)
        row.pack(side="bottom", fill="x", padx=16, pady=12)

        def search():
            win.destroy()
            if not self.search_box.winfo_manager():
                self.toggle_search()
        self._button(row, "Search IP", search)
        self._button(row, "Close", win.destroy, side="right")
        return win

    # --- searching --------------------------------------------------------------------------------------------
    def start_search(self):
        if self._searching:
            return
        serial = self.mode.current() == 1
        try:
            ids = modbus_scan.id_range(self.ids.get())
            fn = list(modbus_scan.FUNCTIONS)[self.scan_fn.current()]
            address, count = self._parse_address(self.scan_address.get(), fn), int(self.scan_count.get())
            timeout, retries = float(self.scan_timeout.get()), max(0, min(int(self.scan_retries.get()), 5))
            modbus_scan.build_request(1, 1, fn, address, count)
            if serial:
                com = modbus_scan.port_of(self.com.get())
                bauds = [int(v) for v, on in self.scan_bauds.items() if on.get()]
                parities = [v[0] for v, on in self.scan_parities.items() if on.get()]
                stops = [int(v) for v, on in self.scan_stops.items() if on.get()]
                bits = [int(v) for v, on in self.scan_bits.items() if on.get()]
                if not com or not (bauds and bits and parities and stops):
                    raise ValueError("choose the COM port and at least one baud rate, data bits, parity and stop bits")
            else:
                hosts = modbus_scan.ip_range(self.ip_from.get(), self.ip_to.get())
                ports = modbus_scan.port_range(self.ports.get())
                workers = int(self.parallel.get())
        except ValueError as exc:
            self.search_status.configure(text=str(exc), foreground=themes.colour("fail"))
            return
        self.clear_results()
        self._searching = True
        self._stop_search.clear()
        self._scan_started = time.monotonic()
        self.search_status.configure(text="Scanning...", foreground=themes.colour("muted"))
        common = dict(timeout=timeout, stop=self._stop_search.is_set, fn=fn, address=address, count=count, retries=retries,
                      progress=lambda n, total: self._queue.put(("search", None, (n, total))))
        rtu = self.scan_protocol.current() == 1

        def work():
            error = ""
            try:
                if serial:
                    modbus_scan.search_serial(com, bauds, parities, stops, ids, bytesizes=bits,
                                              found=lambda b, d, p, s, unit, note: self._queue.put(("found", None, (com, f"{b} {d}{p}{s}", unit, note))), **common)
                else:
                    modbus_scan.search_ips(hosts, ports, ids, workers=workers, rtu=rtu,
                                           found=lambda ip, port, unit, note: self._queue.put(("found", None, (ip, port, unit, note))), **common)
            except modbus_scan.ModbusError as exc:
                error = str(exc)
            finally:
                self._queue.put(("searched", None, error or ("Stopped. " if self._stop_search.is_set() else "Finished. ")))
        threading.Thread(target=work, daemon=True).start()

    def clear_results(self):
        self.found.delete(*self.found.get_children())
        self.progress.configure(value=0)

    def results(self):
        return [[str(v) for v in self.found.item(i)["values"]] for i in self.found.get_children()]

    def export_results(self, path=None):
        if not self.results():
            self.search_status.configure(text="There are no results to export yet.", foreground=themes.colour("fail"))
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")], title="Export the scan results")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                out = csv.writer(f)
                out.writerow(["address", "port or serial settings", "device id", "answer"])
                out.writerows(self.results())
        except OSError as exc:
            self.search_status.configure(text=f"Could not save: {exc}", foreground=themes.colour("fail"))

    def use_selected(self):
        chosen = self.found.selection() or self.found.get_children()[:1]
        if not chosen:
            return
        where, port, unit, _ = [str(v) for v in self.found.item(chosen[0])["values"]]
        if self.mode.current() == 1:
            baud, _, line = port.partition(" ")                     # "9600 8N1"
            self.baud.set(baud)
            self.bytesize.current(("8", "7").index(line[0]))
            self.parity.current(list(modbus_scan.PARITIES).index(line[1]))
            self.stopbits.current(int(line[2]) - 1)
        else:
            self.mode.current(2 if self.scan_protocol.current() == 1 else 0)
            self._mode_changed()
            for entry, value in ((self.host, where), (self.port, port)):
                entry.delete(0, "end")
                entry.insert(0, value)
        if unit:
            self.unit.delete(0, "end")
            self.unit.insert(0, unit)
        self._close_search()

    # --- reading ----------------------------------------------------------------------------------------------
    def _fail(self, text):
        self.status.configure(text=text, foreground=themes.colour("fail"))

    def refresh_ports(self):
        """List the ports with their names and choose the USB adapter: at the start, when it is plugged in, and when the chosen port is gone."""
        ports = modbus_scan.list_ports()
        names, before = dict(ports), self._known_ports
        chosen = modbus_scan.port_of(self.com.get())
        self.com.configure(values=[modbus_scan.port_label(*p) for p in ports])
        plugged = [p for p in ports if before is not None and p[0] not in before and not modbus_scan.is_bluetooth(p[1])]
        self._known_ports = set(names)
        if "://" in chosen:
            return
        pick = chosen if chosen in names else ""
        if plugged and (not pick or modbus_scan.is_bluetooth(names[pick])):
            pick = plugged[0][0]
        pick = pick or modbus_scan.first_wired(ports)
        label = modbus_scan.port_label(pick, names[pick]) if pick else ""
        if label != self.com.get():
            self.com.set(label)
        if not pick and (chosen or before is None or set(before) != set(names)):
            self.status.configure(text="No USB-RS485 adapter found" + (", only Bluetooth ports" if ports else "") + ". Plug it in: it appears here by itself. Nothing appears: its driver is missing.",
                                  foreground=themes.colour("warn"))
        elif plugged and pick == plugged[0][0]:
            self.status.configure(text=f"Found {label}.", foreground=themes.colour("ok"))

    def _watch_ports(self):
        """Every 2 seconds while the serial settings are on the screen: a converter that is plugged in or pulled out shows by itself."""
        self._port_timer = None
        if self.mode.current() != 1:
            return
        if self.ser.winfo_viewable():
            self.refresh_ports()
        self._port_timer = self.after(2000, self._watch_ports)

    def _params(self):
        """The settings as a dict, or None after saying what is wrong."""
        mode = self.mode.current()
        try:
            fn = list(modbus_scan.FUNCTIONS)[self.fn.current()]
            p = dict(mode=mode, unit=int(self.unit.get()), fn=fn, start=self._parse_address(self.start.get(), fn), count=int(self.count.get()),
                     timeout=float(self.timeout.get()), retries=max(0, min(int(self.retries.get()), 10)),
                     delay=max(0, min(int(self.delay.get()), 5000)) / 1000,
                     gap=max(0, min(int(self.gap.get()), 100000)))
            if mode == 1:
                p.update(port=modbus_scan.port_of(self.com.get()), baud=int(self.baud.get()), parity=list(modbus_scan.PARITIES)[self.parity.current()],
                         stopbits=int(self.stopbits.get()), bytesize=int(self.bytesize.get()), host="",
                         flow=FLOWS[self.flow.current()], dtr=self.dtr.get(), rts=self.rts.get())
            else:
                p.update(host=self.host.get().strip(), port=int(self.port.get()))
        except ValueError as exc:
            if str(exc).startswith("Reference"):
                self._fail(str(exc))
                return None
            self._fail("Port, baud, device ID, from, count, timeout, retries and delays must be numbers.")
            return None
        if mode == 1 and not p["port"]:
            self._fail("Choose the COM port first. The USB-RS485 adapter appears there when it is plugged in.")
            return None
        if mode != 1 and not p["host"]:
            self._fail("Enter the device's IP address first, or use Search IP.")
            return None
        return p

    def _reader(self, p, stats=None):
        """-> f(unit, fn, start, count, timeout) doing one read the way the chosen connection needs."""
        if p["mode"] == 0:
            return lambda u, fn, a, c, t: modbus_scan.read(p["host"], p["port"], u, fn, a, c, t, stats, self._tid)
        if p["mode"] == 2:
            url = f"socket://{p['host']}:{p['port']}"
            return lambda u, fn, a, c, t: modbus_scan.read_rtu(url, 9600, "N", 1, u, fn, a, c, t, stats)
        return lambda u, fn, a, c, t: modbus_scan.read_rtu(p["port"], p["baud"], p["parity"], p["stopbits"], u, fn, a, c, t, stats, p["bytesize"], p["flow"], p["dtr"], p["rts"], p["gap"])

    def read_once(self):
        p = self._params()
        if not p or self._busy:
            return
        try:
            modbus_scan.build_request(1, p["unit"], p["fn"], p["start"], p["count"])
        except ValueError as exc:
            self._fail(str(exc))
            return
        self._busy = True
        self._tid += 1
        read = self._reader(p, self.stats)

        def work():
            for attempt in range(p["retries"] + 1):
                time.sleep(p["delay"])
                try:
                    self._queue.put(("ok", p, read(p["unit"], p["fn"], p["start"], p["count"], p["timeout"])))
                    return
                except modbus_scan.ModbusError as exc:
                    if attempt == p["retries"] or "exception" in str(exc):
                        self._queue.put(("error", p, exc))
                        return
        threading.Thread(target=work, daemon=True).start()

    def sweep(self):
        p = self._params()
        if not p or self._busy:
            return
        self._busy = True
        self._stop_sweep.clear()
        self.status.configure(text="Asking device IDs 1 to 247 (a silent one waits about 0.6 s). Stop ends it.", foreground=themes.colour("muted"))
        read = self._reader(p)

        def work():
            found = modbus_scan.sweep_units(p["host"], p["port"], range(1, 248), p["fn"], p["start"], 0.6, stop=self._stop_sweep.is_set, reader=read,
                                            progress=lambda n, total: self._queue.put(("sweep", p, f"Asking device IDs... {n} of {total}")) if n % 10 == 0 else None)
            text = ("Device IDs that answered: " + "; ".join(f"{u} ({why})" for u, why in found)) if found else "No device ID answered."
            self._queue.put(("swept", p, text + (" Stopped early." if self._stop_sweep.is_set() else "")))
        threading.Thread(target=work, daemon=True).start()

    def toggle_poll(self):
        self._polling = not self._polling
        self.poll_btn.configure(text="Polling..." if self._polling else "Start polling")

    def stop_all(self):
        if self._polling:
            self.toggle_poll()
        self._stop_sweep.set()
        self._stop_address.set()

    def reset_stats(self):
        self.stats = modbus_scan.Stats()
        self.stats_label.configure(text=self.stats.line())

    def _pump(self):
        try:
            while True:
                kind, p, payload = self._queue.get_nowait()
                if kind == "found":
                    where, port, unit, note = payload
                    self.found.insert("", "end", values=(where, port, "" if unit is None else unit, note))
                elif kind == "search":
                    n, total = payload
                    self.progress.configure(maximum=total, value=n)
                    self.search_status.configure(text=f"Scanning... {n} of {total}   {time.monotonic() - self._scan_started:.0f} s")
                elif kind == "searched":
                    self._searching = False
                    n = len(self.found.get_children())
                    ended = payload in ("Stopped. ", "Finished. ")
                    self.search_status.configure(
                        foreground=themes.colour("muted" if ended else "fail"),
                        text=(payload + f"Scan time {time.monotonic() - self._scan_started:.1f} s. " +
                              (f"{n} result(s): double-click one to use it" if n else "Nothing answered: check the adapter or line settings and the range"))
                        if ended else payload)
                elif kind == "block":
                    first, count, result, error = payload
                    at = first - self._scan_request["start"]
                    if result:
                        values = result["values"][:count]
                        self._scan_words[at:at + len(values)] = values
                        self._traffic(result["request"], result["response"], rtu=p["mode"] != 0)
                    else:
                        self._traffic(getattr(error, "request", b""), getattr(error, "response", b""), str(error), p["mode"] != 0)
                        self.range_note.configure(text=f"Address {first}: {error}")
                    self.range_progress.configure(value=at + count)
                    self.stats_label.configure(text=self.stats.line())
                elif kind == "scanned":
                    self._busy = self._address_scanning = False
                    self._draw_scan()
                    self.range_note.configure(text=payload)
                elif kind == "sweep":
                    self.status.configure(text=payload, foreground=themes.colour("muted"))
                elif kind == "swept":
                    self._busy = False
                    self.status.configure(text=payload, foreground=themes.colour("muted"))
                else:
                    self._busy = False
                    self._show_result(kind, p, payload)
        except queue.Empty:
            pass
        if self._polling and not self._busy:
            try:
                gap = max(0.15, float(self.every.get() or 1))
            except ValueError:
                gap = 1.0
            if time.monotonic() - getattr(self, "_last_read_at", 0.0) >= gap:        # the queue is emptied every 150 ms; only the reads follow the poll interval
                self._last_read_at = time.monotonic()
                self.read_once()
                if not self._busy:                                                   # the settings are wrong: do not keep repeating it
                    self.toggle_poll()
        self.after(150, self._pump)

    def _show_result(self, kind, p, payload):
        if kind == "ok":
            self._last = (p, payload["values"])
            self.status.configure(text=f"OK: {len(payload['values'])} value(s) in {payload['ms']:.0f} ms", foreground=themes.colour("ok"))
            self._traffic(payload["request"], payload["response"], rtu=p["mode"] != 0)
            self._redraw()
        else:
            self._fail(str(payload))
            self._traffic(getattr(payload, "request", b""), getattr(payload, "response", b""), str(payload), p["mode"] != 0)
        self.stats_label.configure(text=self.stats.line())

    def _traffic(self, request, response, error="", rtu=False):
        self._frame_rtu = rtu
        stamp = time.strftime("%H:%M:%S")
        text = (f"{stamp} Request : {modbus_scan.hexdump(request) if request else '(no frame)'}\n"
                f"{stamp} Response: {modbus_scan.hexdump(response) if response else '(none) ' + error}\n")
        self.raw.insert("end", text, "rtu" if self._frame_rtu else "tcp")
        if error:                                                   # the answer that failed, in red
            self.raw.tag_add("bad", "end-2l linestart", "end-2l lineend")
        try:
            keep = max(2, int(self.keep.get()))
        except ValueError:
            keep = 200
        extra = int(self.raw.index("end-1c").split(".")[0]) - 1 - keep
        if extra > 0:
            self.raw.delete("1.0", f"{extra + 1}.0")
        if self.autoscroll.get():
            self.raw.see("end")
        if self._record:
            try:
                with open(self._record, "a", encoding="utf-8") as f:
                    f.write(text)
            except OSError as exc:
                self._record = None
                self.record_btn.configure(text="Record to file")
                self._fail(f"Recording stopped: {exc}")

    # --- the table and what to do with it ---------------------------------------------------------------------
    def rows(self):
        """[(address, value text)] of the last read, in the chosen format and address base."""
        if not self._last:
            return []
        p, values = self._last
        if p["fn"] in (1, 2):
            return [(r["address"], str(r["value"])) for r in modbus_scan.describe_bits(values, p["start"], self.base.get())]
        order = list(modbus_scan.WORD_ORDERS)[self.order.current()]
        return modbus_scan.format_values(values, p["start"], self.base.get(), self.fmt.get(), order)

    def _parse_address(self, text, fn):
        """The address typed: 100, 0x64 or 64h; with a reference style also 40101 / 400101 (then the leading digit must match the function)."""
        text = text.strip().lower()
        if text.startswith("0x"):
            return int(text[2:], 16)
        if text.endswith("h"):
            return int(text[:-1], 16)
        digits = (0, 5, 6)[self.style.current()]
        if digits and len(text) == digits and text.isdigit():
            if int(text[0]) != REFERENCE[fn] or int(text[1:]) < 1:
                raise ValueError(f"Reference {text} does not match what you are reading: {modbus_scan.FUNCTIONS[fn]} starts at {REFERENCE[fn]}{1:0{digits - 1}d}.")
            return int(text[1:]) - 1
        return int(text)

    def _address(self, address, fn=None):
        digits = (0, 5, 6)[self.style.current()]
        if digits:
            fn = fn or (self._last[0]["fn"] if self._last else list(modbus_scan.FUNCTIONS)[self.fn.current()])
            number = address - self.base.get() + 1                     # a reference number always counts from 1
            if number >= 10 ** (digits - 1):
                digits = 6                                             # too large for 5 digits
            return f"{REFERENCE[fn]}{number:0{digits - 1}d}"
        width = (4 if self.hex_address.get() else 5) if self.zeros.get() else 0
        return f"0x{address:0{width}X}" if self.hex_address.get() else f"{address:0{width}d}"

    def _redraw(self):
        pairs = self.columns.current() + 1
        self.tree.configure(displaycolumns=[f"{kind}{i}" for i in range(pairs) for kind in ("a", "v")])
        width = max(self.tree.winfo_width() - 4, 480) // (2 * pairs)          # fill the table whatever the column count
        for column in self.tree["columns"]:
            self.tree.column(column, width=width)
        self.tree.delete(*self.tree.get_children())
        rows = self.rows()
        if not rows:
            return
        height = max(-(-len(rows) // pairs), min(len(rows), 10))       # short reads stay in one column
        tags = ()
        for i in range(height):
            cells = []
            for column in range(MAX_PAIRS):
                n = column * height + i
                if column >= pairs or n >= len(rows):
                    cells.extend(("", ""))
                    continue
                description, colour = self.notes.get(self.note_key(rows[n][0]), ["", ""])
                cells.extend((self._address(rows[n][0]), f"{rows[n][1]}  ; {description}" if description else rows[n][1]))
                if pairs == 1 and colour in COLOURS:
                    tags = (colour,)
            self.tree.insert("", "end", values=cells, tags=tags)
            tags = ()

    def copy_table(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join(["address\tvalue"] + [f"{a}\t{v}" for a, v in self.rows()]))

    def export_csv(self, path=None):
        if not self.rows():
            self._fail("Read something first, then export it.")
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")], title="Export the values")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                out = csv.writer(f)
                out.writerow(["address", "value"])
                out.writerows(self.rows())
        except OSError as exc:
            self._fail(f"Could not save: {exc}")

    def toggle_record(self, path=None):
        if self._record:
            self._record = None
            self.record_btn.configure(text="Record to file")
            return
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".log", filetypes=[("Log", "*.log")], title="Record the traffic to")
        if path:
            self._record = path
            self.record_btn.configure(text="Stop recording")

    def tags(self):
        """The last read as ProtoProbe tags, or ValueError saying why it cannot be."""
        if not self._last:
            raise ValueError("Read something first, then add it.")
        p, values = self._last
        register = {1: "coil", 3: "holding", 4: "input"}.get(p["fn"])
        if register is None:
            raise ValueError("Discrete inputs cannot be added as tags yet.")
        fmt, order = self.fmt.get(), list(modbus_scan.WORD_ORDERS)[self.order.current()]
        if register == "coil":
            fmt, step = "uint16", 1
        elif fmt == "float32":
            if order not in ("ABCD", "CDAB"):
                raise ValueError("A float tag can only use word order ABCD or CDAB.")
            fmt, step = "float32_be" if order == "ABCD" else "float32_le", 2
        elif fmt in ("int32", "uint32"):
            if order != "ABCD":
                raise ValueError("A 32-bit whole-number tag can only use word order ABCD.")
            step = 2
        elif fmt in ("int16", "uint16", "hex", "binary") and order in ("ABCD", "CDAB"):
            fmt, step = "int16" if fmt == "int16" else "uint16", 1
        else:
            raise ValueError(f"Connections cannot read {fmt} in this order yet, so it cannot be added as a tag.")
        return [{"name": f"{register}_{address}", "register_type": register, "address": address, "data_type": fmt}
                for address in range(p["start"], p["start"] + len(values) - step + 1, step)]

    def add_to_tags(self):
        try:
            tags = self.tags()
            p = self._last[0]
            if p["mode"] == 2:
                raise ValueError("Connections cannot use an RTU over TCP gateway yet, so these cannot be added.")
            if not self._add_tags_fn:
                raise ValueError("Adding tags is not available here.")
            name, added = self._add_tags_fn(p, tags)
        except ValueError as exc:
            self._fail(str(exc))
            return
        self.status.configure(text=f"Added {added} tag(s) to the connection '{name}' (Connections screen).", foreground=themes.colour("ok"))

    # --- setup files and the decoder --------------------------------------------------------------------------
    def setup(self):
        data = {name: getattr(self, name).get() for name in SETUP_FIELDS}
        data.update({name: getattr(self, name).get() for name in SETUP_CHECKS})
        data.update(flow=self.flow.current(), columns=self.columns.current(), style=self.style.current())
        data["notes"] = [[*key, *note] for key, note in sorted(self.notes.items())]
        data.update(mode=self.mode.current(), fn=self.fn.current(), fmt=self.fmt.current(), order=self.order.current(), base=self.base.get(),
                    com=modbus_scan.port_of(self.com.get()), baud=self.baud.get(), parity=self.parity.current(), bytesize=self.bytesize.current(), stopbits=self.stopbits.current())
        return data

    def apply_setup(self, data):
        for name in SETUP_CHECKS:
            if isinstance(data.get(name), bool):
                getattr(self, name).set(data[name])
        for name in ("mode", "fn", "fmt", "order", "parity", "bytesize", "stopbits", "flow", "columns", "style"):
            box = getattr(self, name)
            if isinstance(data.get(name), int) and 0 <= data[name] < len(box["values"]):
                box.current(data[name])
        self._mode_changed()
        for name in SETUP_FIELDS + ("com", "baud"):
            if name in data:
                entry = getattr(self, name)
                entry.delete(0, "end")
                entry.insert(0, str(data[name]))
        self.base.set(1 if data.get("base") == 1 else 0)
        self.notes = {}
        for item in data.get("notes") if isinstance(data.get("notes"), list) else []:
            if isinstance(item, list) and len(item) == 5 and all(isinstance(v, int) for v in item[:3]):
                self.notes[tuple(item[:3])] = [str(item[3]), str(item[4])]
        self._redraw()

    def save_setup(self, path=None):
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".json", filetypes=[("Modbus setup", "*.json")], title="Save the setup")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.setup(), f, indent=2)
        except OSError as exc:
            self._fail(f"Could not save: {exc}")

    def open_setup(self, path=None):
        path = path or filedialog.askopenfilename(parent=self, filetypes=[("Modbus setup", "*.json")], title="Open a setup")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not a setup file")
        except (OSError, ValueError) as exc:
            self._fail(f"Could not open that file: {exc}")
            return
        self.apply_setup(data)

    def open_decoder(self):
        win = tk.Toplevel(self)
        win.title("Decode pasted bytes")
        win.geometry("640x380")
        self._wrapped(win, "Paste a request or an answer as hex bytes. Nothing is sent.").pack(fill="x", padx=12, pady=(10, 4))
        source = tk.Text(win, height=4, font=("Consolas", 10))
        source.pack(fill="x", padx=12)
        row = ttk.Frame(win)
        row.pack(fill="x", padx=12, pady=6)
        rtu = tk.BooleanVar(value=self.mode.current() != 0)
        ttk.Checkbutton(row, text="RTU message (with CRC)", variable=rtu).pack(side="left", padx=(0, 10))
        result = tk.Text(win, font=("Consolas", 10), wrap="word")

        def decode():
            try:
                text = "\n".join(modbus_scan.decode_message(source.get("1.0", "end"), rtu.get()))
            except modbus_scan.ModbusError as exc:
                text = str(exc)
            result.delete("1.0", "end")
            result.insert("1.0", text)
        self._button(row, "Decode", decode)
        result.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.app.dark_aware_texts.extend([source, result])
        return win
