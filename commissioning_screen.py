"""
commissioning_screen.py -- the "Commissioning" wizard screen. Thin Tk layer over commissioning.py.

Tabs:  1 Questions  ->  2 Readings  ->  3 Review  ->  4 Export

  Readings: at each reading you type what the HMI shows right now and the PLC memory is read once.
            Readings 1-2 FIND each signal's address, readings 3-4 VERIFY it (a tag is only "confirmed" by
            fresh readings that were not used to find it). Wait at least 30 s between readings and let the
            values move: two readings of the same value prove nothing.

Practice mode runs the whole flow against a simulated PLC so an engineer can rehearse without hardware.
Only Modbus, S7 and MC/SLMP are scanned (OPC UA and BACnet expose real tag names: use Connections > Browse).
"""

import scrollwheel
import asyncio
import json
import queue
import struct
import threading
import time
import tkinter as tk
from tag_check_ui import TagCheckView
import data_estimate
import jobs
import tag_check
import themes
from tkinter import ttk, messagebox, filedialog

import commissioning as cm
import deploy_step
import slmp_probe
import standard_config
from plc_reader import DriverReader, PROTOCOL_KEY   # noqa: F401  (the reader lives in plc_reader so the command line tool can use it too)

READINGS_PLAN = ["find", "find", "verify", "verify"]       # the guided sequence; more verify readings can follow
BATCH = 200
STEPS = ("1 Machine", "2 PLC", "3 Tags", "4 Cloud data", "5 Deploy")
PLC_QUESTIONS = ("plc_make", "plc_model", "plc_ip", "plc_port", "opcua_endpoint", "slmp_transport", "xy_numbers", "local_ip", "unit_id", "rack", "slot", "db_numbers",
                 "byte_order_known", "hmi", "hmi_make")                                   # step 2; every other question is step 1
MAKE_OF = {"modbus_tcp": "modbus", "modbus_rtu": "modbus_rtu", "s7comm": "siemens", "mc_protocol_3e": "mitsubishi", "opcua": "opcua", "bacnet_ip": "bacnet"}


def found_plcs(connections, devices, own=()):
    """[(label, answers)] for every PLC ProtoProbe already knows: the saved connections first, then what the last network scan found and can read.
    `answers` are the step 2 fields to fill in. This laptop's own addresses are left out."""
    out, seen = [], set()

    def add(source, protocol, iface):
        make = MAKE_OF.get(protocol)
        ip = str(iface.get("ip") or iface.get("device_ip") or "").strip()
        port = str(iface.get("device_port") if protocol == "bacnet_ip" else iface.get("port") or "").strip()
        if not make or ip in own or (not ip and protocol != "modbus_rtu") or (make, ip, port) in seen:
            return
        seen.add((make, ip, port))
        answers = {"plc_make": make, "plc_ip": ip, "plc_port": "" if protocol == "modbus_rtu" else port}
        for key, name in (("rack", "rack"), ("slot", "slot"), ("unit_id", "unit_id"), ("transport", "slmp_transport"), ("local_ip", "local_ip"),
                          ("endpoint", "opcua_endpoint")):
            if str(iface.get(key, "")).strip():
                answers[name] = str(iface[key]).strip()
        if make == "mitsubishi" and iface.get("xy_numbers") in ("octal", "hex"):
            answers["xy_numbers"] = iface["xy_numbers"]
        where = f"{ip}:{port}" if port and ip else ip or str(iface.get("port", ""))
        out.append((f"{where}   {dict(cm.QUESTIONS_BY_KEY['plc_make'].choices)[make].split(' (')[0]}   ({source})", answers))

    for c in connections:
        add(f"connection {c.name}", c.protocol, c.interface or {})
    for d in devices:
        for s in d.get("suggestions", []):
            if s.get("can_add"):
                add("network scan", s["protocol"], s["interface"])
    return out


# --------------------------------------------------------------------------- where the memory comes from

class PracticePLC:
    """A simulated machine for rehearsal: noise in memory, a few hidden tags, and an HMI you read values from."""
    SPEED = [1.25, 1.8, 1.5, 0.9, 1.1, 1.4]
    MOULD = [3.2, -1.5, 2.0, 0.4, 1.0, -0.6]
    RUN = [1, 0, 1, 0, 1, 0]
    BILLETS = [41, 42, 44, 45, 47, 48]
    TEMP = [1520, 1590, 1555, 1610, 1500, 1575]

    def __init__(self, seed=7):
        import random
        rnd = random.Random(seed)
        self.base = {a: rnd.randrange(0, 65536) for a in range(0, 2000)}
        for a in range(0, 2000, 7):
            self.base[a] = rnd.randrange(0, 60)
        self.k = -1

    def advance(self):
        self.k = min(self.k + 1, len(self.SPEED) - 1)

    def hmi_text(self, k=None):
        k = max(self.k, 0) if k is None else min(max(k, 0), len(self.SPEED) - 1)
        return {"run": "ON" if self.RUN[k] else "OFF", "speed": f"{self.SPEED[k]:.2f}", "mould": f"{self.MOULD[k]:.1f}",
                "billets": str(self.BILLETS[k]), "tundish": str(self.TEMP[k])}

    def read_region(self, region, stop=None):
        if region.name != "D":
            return {}
        k = max(self.k, 0)
        w = dict(self.base)
        b = struct.pack(">f", self.SPEED[k])
        w[100], w[101] = (b[2] << 8) | b[3], (b[0] << 8) | b[1]            # float32, word-swapped (CDAB)
        w[102] = int(round(self.MOULD[k] * 10)) & 0xFFFF                    # int16 x0.1
        w[50] = (w.get(50, 0) & ~(1 << 3)) | (self.RUN[k] << 3)             # run = bit 3
        w[200] = self.BILLETS[k]                                            # counter
        w[300] = self.TEMP[k]                                               # temperature
        return w

    # the practice machine's hidden answers, for the self-test
    ANSWERS = {"speed": ("D", 100), "mould": ("D", 102), "billets": ("D", 200), "tundish": ("D", 300), "run": ("D", 50, 3)}


# --------------------------------------------------------------------------- the screen

class CommissioningScreen(ttk.Frame):
    opening = False                          # True while open_job fills the screen
    def __init__(self, parent, app, driver_factory=None, build_range_tags=None):
        super().__init__(parent)
        self.app = app
        self.driver_factory, self.build_range_tags = driver_factory, build_range_tags
        self.answers = {}
        self.answer_vars = {}
        self.moments = []                 # cm.Moment, in order
        self.cands = {}                   # signal key -> [Candidate] (numbers/counters) or [(region, addr, bit)] (bool)
        self.chosen = {}                  # signal key -> the chosen candidate
        self.hmi_vars = {}                # signal key -> StringVar (what the HMI shows now)
        self.pick_vars = {}               # signal key -> StringVar (chosen candidate label)
        self.regions = []
        self.mode = "search"              # "search" (find addresses from readings) or "verify" (the programmer's addresses, proved by readings)
        self.signals = []
        self.practice = None
        self.practice_var = tk.BooleanVar(value=False)
        self.sync = False                 # tests read synchronously
        self._q = queue.Queue()
        self._busy = False
        self.q_page = "machine"
        self._found, self._filling, self._plan, self.from_ticked = [], False, None, False
        self.job_id, self.backup_state, self._restored = None, "none", False
        self._build()
        self._blank = {k: v.get() for k, v in self.answer_vars.items()}      # what New machine goes back to
        self.after(150, self._pump)

    # ---- layout -------------------------------------------------------------------------------
    # ---- saved jobs (the Home page) ----------------------------------------------------------
    def job_path(self):
        return jobs.path_for(getattr(self.app, "workspace_file", None)) if self.app is not None else None

    def job_record(self):
        """What is on this screen as a job, or None when there is nothing worth keeping (no machine name, or practice)."""
        a = self.collect_answers()
        name = a.get("machine_name") or a.get("machine_id") or ""
        if not name or self.practice_var.get():
            return None
        rows = tag_check.rows(self) if self.signals else []
        state = {"answers": a, "mode": self.mode, "from_ticked": self.from_ticked, "rename": getattr(self, "rename", {}),
                 "point_tags": getattr(self, "point_tags", []), "imported": [s["imported"] for s in self.signals if "imported" in s],
                 "tested": self.deploy.tested, "tested_tags": self.deploy._tested_tags}
        state.update(jobs.pack_readings(self.regions, self.moments, self.chosen))
        if self.job_id is None:
            self.job_id = f"job-{int(time.time() * 1000)}"
        return {"id": self.job_id, "machine": name, "plc": str(a.get("plc_make", "")).title(), "step": self.current_step(), "updated": time.time(),
                "total": len(rows), "proved": sum(1 for r in rows if r["verdict"] == "confirmed"), "backup": self.backup_state, "state": state}

    def autosave(self):
        path = self.job_path()
        if not path or self._filling:
            return
        record = self.job_record()
        if record is not None:
            jobs.upsert(path, record)

    def new_job(self, save=True):
        """An empty form. The job that was open stays saved."""
        if save:
            self.autosave()
        self.job_id, self.backup_state, self._restored = None, "none", False
        self.practice_var.set(False)
        self._practice_toggled()
        for k, v in self.answer_vars.items():
            v.set(self._blank.get(k, ""))
        self.answers, self.regions, self.signals, self.moments, self.chosen, self.cands = {}, [], [], [], {}, {}
        self.tags, self.point_tags, self._plan, self.from_ticked, self.mode = [], [], None, False, "search"
        if hasattr(self, "rename"):
            self.rename = {}
        self.deploy.tested, self.deploy._tested_tags = None, None
        self.check.reset()
        self.hide_tag_check()
        self._render_grid()
        self.tree.delete(*self.tree.get_children())
        self.go_step(1)

    def open_job(self, job):
        """Carry on with a saved job: its answers, readings and chosen addresses."""
        self.opening = True                              # the visit stays where it is until the new machine is filled in
        self.new_job(save=self.job_id != job["id"])
        state = job.get("state", {})
        self.job_id, self.backup_state = job["id"], job.get("backup", "none")
        for k, v in state.get("answers", {}).items():
            if k in self.answer_vars:
                self.answer_vars[k].set(v)
        self.answers = self.collect_answers()
        if state.get("moments") or state.get("imported"):
            self.regions, self.moments, self.chosen = jobs.unpack_readings(state)
            self.mode, self.from_ticked = state.get("mode", "search"), state.get("from_ticked", False)
            imported = state.get("imported") or []
            self.signals = [cm.imported_signal(t) for t in imported] if imported else cm.derive(self.answers)["machine"]["signals"]
            self.cands = {k: [c] for k, c in self.chosen.items()}
            self._plan, self._restored = self._plan_of(self.answers), True
            self._render_grid()
            self.btn_read.configure(state="normal")
            self.btn_find.configure(state="normal" if self.mode == "search" and len(self.moments) >= 2 else "disabled")
            self._update_info()
        if hasattr(self, "rename"):
            self.rename = dict(state.get("rename", {}))
        self.point_tags = state.get("point_tags", [])
        self.deploy.tested, self.deploy._tested_tags = state.get("tested"), state.get("tested_tags")
        self.opening = False
        self.go_step(job.get("step", 1))
        if self._guided() is not None:
            self._guided().follow_job()

    def apply_palette(self):
        """The review table's row colours and the plain Tk canvases follow the colour scheme (called by the app after a change)."""
        for canvas in (getattr(self, "q_canvas", None), getattr(self, "_canvas", None)):
            if canvas is not None:
                canvas.configure(background=ttk.Style(self).lookup("TFrame", "background") or canvas.cget("background"))
        if hasattr(self, "tree"):
            self.tree.tag_configure("confirmed", foreground=themes.colour("ok"))
            self.tree.tag_configure("probable", foreground=themes.colour("warn"))
            self.tree.tag_configure("unverified", foreground=themes.colour("fail"))

    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(18, 4))
        ttk.Label(head, text="Commission machine", font=("Segoe UI", 16)).pack(side="left")
        ttk.Checkbutton(head, text="Practice mode (simulated PLC, no hardware)", variable=self.practice_var,
                        command=self._practice_toggled).pack(side="right")
        ttk.Label(self, wraplength=980, foreground=themes.colour("muted"), justify="left",
                  text="Find each tag, prove it against the HMI, then deploy.").pack(anchor="w", padx=20, pady=(0, 6))
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20)
        self.step_buttons, self.step_notes = [], []
        for i, title in enumerate(STEPS):
            bar.columnconfigure(i, weight=1, uniform="step")
            button = ttk.Button(bar, text=title, command=lambda n=i + 1: self.go_step(n))
            button.grid(row=0, column=i, sticky="ew", padx=(0, 4))
            note = ttk.Label(bar, text="", foreground=themes.colour("muted"))
            note.grid(row=1, column=i)
            self.step_buttons.append(button)
            self.step_notes.append(note)
        ttk.Style(self).layout("Steps.TNotebook.Tab", [])                    # the step buttons above replace the tabs
        self.nb = ttk.Notebook(self, style="Steps.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=20, pady=(4, 12))
        self.t_q, self.t_r, self.t_v, self.t_c, self.t_e = (ttk.Frame(self.nb) for _ in range(5))
        for f in (self.t_q, self.t_r, self.t_v, self.t_c, self.t_e):
            self.nb.add(f)
        self.send_every = tk.StringVar(value="30")
        self._build_questions()
        self._build_readings()
        self._build_review()
        self._build_cloud()
        self._build_export()
        self.apply_palette()
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._update_steps())
        self.bind("<Map>", lambda _e: self._update_steps())
        self._update_steps()

    # ---- the five steps -----------------------------------------------------------------------
    def current_step(self):
        tab = self.nb.index("current")
        if tab == 0:
            return 1 if self.q_page == "machine" else 2
        return {1: 3, 2: 3, 3: 4, 4: 5}[tab]

    def go_step(self, n):
        if n <= 2:
            self.q_page = "machine" if n == 1 else "plc"
            self._render_questions()
            self.nb.select(self.t_q)
        elif n == 3:
            self._show_tags()
        else:
            if self.signals:
                self.build_tags()
            self.nb.select(self.t_c if n == 4 else self.t_e)
            if n == 5:
                self.deploy.save_to_connection()
        self._update_steps()

    def _show_tags(self):
        """Step 3 always opens. With something still missing it lists the tags of this machine and says what to fill in before a reading."""
        if self.moments or (self.mode == "verify" and not self.from_ticked):   # readings or an imported list exist: never start them again from here
            self.nb.select(self.t_r)
            return
        answers = self.collect_answers()
        missing = cm.derive(answers)["missing"]
        if not missing:
            self._questions_done()
            return
        self.answers = answers
        self._fill_readings()
        self.regions, self._plan = [], None
        labels = {q.key: q.text.split(" (")[0] for q in cm.QUESTIONS}
        self.r_info.configure(text="These are the tags for this machine. Before you can record a reading, fill in: " + "; ".join(labels[k] for k in missing)
                                   + " (steps 1 and 2).")
        self.btn_read.configure(state="disabled")
        self.nb.select(self.t_r)
        self._load_ticked()

    # ---- PLCs ProtoProbe already knows --------------------------------------------------------
    def _refresh_found(self):
        """Fill the step 2 list from the saved connections and the last network scan; with one choice and no IP yet, use it."""
        if self.app is None or self._filling:
            return
        screens = getattr(self.app, "screens", {})
        scanner = getattr(screens.get("network"), "scanner", None)
        devices = getattr(scanner, "devices", [])
        own = scanner.own_addresses() if scanner else ()
        self._found = found_plcs(getattr(self.app, "connections", {}).values(), devices, own)
        self.found_box.configure(values=[label for label, _a in self._found])
        if not self._found:
            self.found_box.set("")
            self.found_note.configure(text="Nothing yet: scan under Network tools, or add a connection.")
            return
        ip = self.answer_vars["plc_ip"].get().strip()
        match = [n for n, (_l, a) in enumerate(self._found) if a["plc_ip"] == ip and a["plc_make"] == self.answer_vars["plc_make"].get()]
        if match:
            self.found_box.current(match[0])
            self.found_note.configure(text="")
        elif not ip and len(self._found) == 1:
            self.found_box.current(0)
            self.use_found(0)
        else:
            self.found_box.set("")
            self.found_note.configure(text=f"{len(self._found)} found: choose one to fill in the fields.")

    def use_found(self, n):
        answers = self._found[n][1]
        self._filling = True
        try:
            self.answer_vars["xy_numbers"].set("")                     # never the last PLC's
            for key in ("plc_make", "plc_ip", "plc_port", "rack", "slot", "unit_id", "slmp_transport", "xy_numbers", "local_ip", "opcua_endpoint"):
                if key in answers:
                    self.answer_vars[key].set(answers[key])
        finally:
            self._filling = False
        self.found_note.configure(text="Filled in. Check it, then Next: tags.")
        self._render_questions(force=True)
        self._update_steps()

    def _guided(self):
        return getattr(self.app, "screens", {}).get("guided") if self.app is not None else None

    def _set_permission(self):
        guided_screen = self._guided()
        if guided_screen is not None:
            guided_screen.follow_job()
            guided_screen.mark("safety", "done" if self.permission.get() else "pending")

    def _show_permission(self):
        guided_screen = self._guided()
        if guided_screen is None or self.q_page != "machine":
            self.permission_box.pack_forget()
            return
        guided_screen.follow_job()
        self.permission.set(guided_screen.state.get("steps", {}).get("safety", {}).get("status") == "done")
        self.permission_box.pack(side="top", anchor="w", padx=12, pady=(8, 0), before=self.q_holder)

    def _update_steps(self):
        if not hasattr(self, "step_buttons") or not hasattr(self, "nb") or self._filling:
            return
        self._show_permission()
        if self.q_page == "plc" and self.nb.index("current") == 0:
            self.found_row.pack(side="top", fill="x", padx=12, pady=(8, 0), before=self.q_holder)
            self._refresh_found()
        else:
            self.found_row.pack_forget()
        a = self.collect_answers()
        missing = cm.derive(a)["missing"]
        tags = getattr(self, "tags", [])
        proved = sum(1 for t in tags if t["confidence"] == "confirmed")
        notes = ["needed" if any(k not in PLC_QUESTIONS for k in missing) else "filled in",
                 "needed" if any(k in PLC_QUESTIONS for k in missing) else "filled in",
                 f"{proved} of {len(tags)} proved" if tags else "no tags yet",
                 f"{len(tags)} value(s)" if tags else "", ""]
        here = self.current_step()
        for i, (button, note) in enumerate(zip(self.step_buttons, self.step_notes), 1):
            button.configure(style="Accent.TButton" if i == here else "TButton")
            note.configure(text=notes[i - 1], foreground=themes.colour("ok" if notes[i - 1] == "filled in" or (i == 3 and tags and proved == len(tags)) else "muted"))
        if self.q_page == "plc":                              # the connection test belongs to the PLC step
            self.btn_test.pack(side="left", before=self.test_msg)
        else:
            self.btn_test.pack_forget()
        if self.nb.index("current") == 0:
            self.btn_next.configure(text="Next: PLC" if self.q_page == "machine" else "Next: tags")
        if here == 4:
            self._show_message()

    def _next_from_questions(self):
        if self.q_page == "machine":
            self.go_step(2)
        else:
            self._questions_done()

    # ---- cloud data ---------------------------------------------------------------------------
    def _build_cloud(self):
        row = ttk.Frame(self.t_c)
        row.pack(fill="x", padx=14, pady=(10, 4))
        ttk.Label(row, text="Send every (s)").pack(side="left")
        entry = ttk.Entry(row, textvariable=self.send_every, width=6)
        entry.pack(side="left", padx=(4, 12))
        entry.bind("<KeyRelease>", lambda _e: self._show_message())
        ttk.Label(row, text="Key = machine prefix + tag name. Rename a tag on step 3.",
                  foreground=themes.colour("muted")).pack(side="left")
        bar = ttk.Frame(self.t_c)
        bar.pack(side="bottom", fill="x", padx=14, pady=8)
        ttk.Button(bar, text="Back", command=lambda: self.go_step(3)).pack(side="left")
        ttk.Button(bar, text="Next: deploy", command=lambda: self.go_step(5)).pack(side="right")
        self.data_use = ttk.Label(self.t_c, text="", wraplength=980, justify="left")
        self.data_use.pack(side="bottom", anchor="w", padx=14)
        self.msg_text = tk.Text(self.t_c, height=8, wrap="none", font=("Consolas", 10), state="disabled")
        self.msg_text.pack(fill="both", expand=True, padx=14, pady=4)
        if self.app is not None and hasattr(self.app, "dark_aware_texts"):
            self.app.dark_aware_texts.append(self.msg_text)

    def _last_values(self):
        """{tag name: the last value typed from the HMI}, so the preview looks like this machine."""
        out = {}
        for s in self.signals:
            name = self.rename.get(s["key"]) or s["name"]
            for m in self.moments:
                if s["key"] in m.hmi:
                    out[name] = m.hmi[s["key"]][0]
        return out

    def data_use_text(self):
        """About how much mobile data this message uses at the chosen interval (MQTT, TLS and VPN counted). "" with no tags."""
        if not getattr(self, "tags", None):
            return ""
        try:
            every = float(self.send_every.get())
            body = data_estimate.fill_missing(standard_config.message(self.pack_dict(), self._last_values()))
            est = data_estimate.estimate(len(json.dumps(body).encode("utf-8")), "iiot/telemetry", every)
        except ValueError:
            return "Data use: type a send interval above 0 seconds."
        return (f"Data use at one message every {every:g} s: about {data_estimate.month_mb(est)} MB in 30 days "
                "(MQTT, TLS and VPN counted, about plus or minus 20%).")

    def _show_message(self):
        self.data_use.configure(text=self.data_use_text())
        if not getattr(self, "tags", None):
            text = "No tags yet: find or import them on step 3."
        else:
            text = ("What the gateway will send (values are the last ones typed from the HMI, 0 where none):\n\n"
                    + json.dumps(standard_config.message(self.pack_dict(), self._last_values()), indent=2))
        self.msg_text.configure(state="normal")
        self.msg_text.delete("1.0", "end")
        self.msg_text.insert("1.0", text)
        self.msg_text.configure(state="disabled")

    def save_standard(self, path=None):
        """CONFIG and SOURCES for the standard flow, as one text file."""
        if not getattr(self, "tags", None):
            messagebox.showinfo("No tags yet", "Find or import the tags on step 3 first.")
            return None
        try:
            every = max(1, int(self.send_every.get()))
        except ValueError:
            every = 30
        pack = self.pack_dict()
        path = path or filedialog.asksaveasfilename(defaultextension=".js", initialfile=f"{standard_config.machine_id(pack)}-config.js",
                                                    filetypes=[("CONFIG for the standard flow", "*.js")])
        if not path:
            return None
        with open(path, "w", encoding="utf-8") as f:
            f.write(standard_config.export_text(pack, every))
        messagebox.showinfo("Saved", f"Saved {path}\n\nIt has the CONFIG text and the list of SOURCES points. MQTT is off in it until you switch it on.")
        return path

    def _build_questions(self):
        # Bottom bar first, so it is always visible; the questions scroll above it.
        self.q_msg = ttk.Label(self.t_q, text="", foreground=themes.colour("fail"))
        bar = ttk.Frame(self.t_q)
        bar.pack(side="bottom", fill="x", padx=14, pady=10)
        self.q_msg.pack(side="bottom", anchor="w", padx=14)
        self.btn_test = ttk.Button(bar, text="Test connection (Mitsubishi SLMP)", command=self.test_connection)
        self.btn_test.pack(side="left")
        self.test_msg = ttk.Label(bar, text="", foreground=themes.colour("muted"), wraplength=620, justify="left")
        self.test_msg.pack(side="left", padx=12)
        self.btn_next = ttk.Button(bar, text="Next: PLC", command=self._next_from_questions)
        self.btn_next.pack(side="right")

        self.found_row = ttk.Frame(self.t_q)                  # shown on step 2 only
        ttk.Label(self.found_row, text="Found PLCs").pack(side="left")
        self.found_box = ttk.Combobox(self.found_row, state="readonly", width=62, postcommand=self._refresh_found)
        self.found_box.pack(side="left", padx=8)
        self.found_box.bind("<<ComboboxSelected>>", lambda _e: self.use_found(self.found_box.current()))
        self.found_note = ttk.Label(self.found_row, text="", foreground=themes.colour("muted"))
        self.found_note.pack(side="left")

        self.permission = tk.BooleanVar(value=False)          # step 1: the Site visit's safety step, ticked here or there
        self.permission_box = ttk.Checkbutton(self.t_q, text="Permission for photos, video and audio is confirmed (Site visit, step 1)",
                                              variable=self.permission, command=self._set_permission)
        holder = self.q_holder = ttk.Frame(self.t_q)
        holder.pack(side="top", fill="both", expand=True, padx=(12, 0), pady=(10, 0))
        self.q_canvas = tk.Canvas(holder, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=self.q_canvas.yview)
        self.q_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.q_canvas.pack(side="left", fill="both", expand=True)
        self.q_body = ttk.Frame(self.q_canvas)
        win = self.q_canvas.create_window((0, 0), window=self.q_body, anchor="nw")
        self.q_body.bind("<Configure>", lambda e: self.q_canvas.configure(scrollregion=self.q_canvas.bbox("all")))
        self.q_canvas.bind("<Configure>", lambda e: self.q_canvas.itemconfigure(win, width=e.width))

        scrollwheel.attach(self.q_canvas)
        self._q_shown = None
        self._q_combos = {}
        for q in cm.QUESTIONS:
            self.answer_vars[q.key] = tk.StringVar(value=q.default)
            self.answer_vars[q.key].trace_add("write", lambda *_: (self._render_questions(), self._update_steps()))
        self._render_questions()

    def _render_questions(self, force=False):
        a = self.collect_answers()
        visible = tuple(q.key for q in cm.QUESTIONS if q.visible(a) and (q.key in PLC_QUESTIONS) == (self.q_page == "plc"))
        # Typing in a field must not rebuild the form (that would drop the cursor): only rebuild when the set of questions changes.
        if visible == self._q_shown and not force:
            for k, (cb, choices) in self._q_combos.items():  # a value set from code (practice mode) must show
                cb.set(dict(choices).get(self.answer_vars[k].get(), self.answer_vars[k].get()))
            return
        self._q_shown = visible
        self._q_combos = {}
        for w in self.q_body.winfo_children():
            w.destroy()
        self.q_body.columnconfigure(1, weight=1)
        r = 0
        for q in cm.QUESTIONS:
            if q.key not in visible:
                continue
            ttk.Label(self.q_body, text=q.text + (" *" if q.required else ""), wraplength=430, justify="left", anchor="w").grid(
                row=r, column=0, sticky="w", padx=(0, 12), pady=4)
            var = self.answer_vars[q.key]
            cell = ttk.Frame(self.q_body)
            cell.grid(row=r, column=1, sticky="ew", pady=4)
            if q.kind == "choice":
                labels = [lab for _, lab in q.choices]
                cb = ttk.Combobox(cell, state="readonly", width=38, values=labels)
                cb.set(dict(q.choices).get(var.get(), var.get()))
                cb.bind("<<ComboboxSelected>>", lambda e, k=q.key, c=q.choices, w=cb: self._set_choice(k, c, w.get()))
                cb.pack(side="top", anchor="w")
                self._q_combos[q.key] = (cb, q.choices)
            elif q.kind == "bool":
                ttk.Checkbutton(cell, variable=var, onvalue="yes", offvalue="no").pack(side="top", anchor="w")
            else:
                ttk.Entry(cell, textvariable=var, width=40).pack(side="top", anchor="w")
            if q.help:
                ttk.Label(cell, text=q.help, foreground=themes.colour("muted"), wraplength=420, justify="left").pack(side="top", anchor="w")
            r += 1

    def _set_choice(self, key, choices, label):
        for value, lab in choices:
            if lab == label:
                self.answer_vars[key].set(value)
                return

    def collect_answers(self):
        return {k: v.get().strip() for k, v in self.answer_vars.items()}

    def _questions_done(self):
        self.answers = self.collect_answers()
        d = cm.derive(self.answers)
        if d["missing"]:
            self.q_page = "plc" if all(k in PLC_QUESTIONS for k in d["missing"]) else "machine"
            self._render_questions()
            labels = {q.key: q.text for q in cm.QUESTIONS}
            self.q_msg.configure(text="Still needed: " + "; ".join(labels[k].split(" (")[0] for k in d["missing"]))
            return
        self.q_msg.configure(text="")
        plan = self._plan_of(self.answers)
        if not (self.moments and plan == self._plan):          # same PLC and machine: keep the readings already taken
            self.regions = cm.scan_plan(self.answers)
            self._fill_readings()
        self._plan = plan
        if not self.moments:
            self._load_ticked()
        self.btn_read.configure(state="normal")
        self.nb.select(self.t_r)

    @staticmethod
    def _plan_of(answers):
        """What makes readings belong together: change any of these and they are of another PLC or machine."""
        d = cm.derive(answers)
        return (d["protocol"], d["machine_key"], d["port"], d["byte_orders"]) + tuple(str(answers.get(k, "")) for k in ("plc_ip", "unit_id", "rack", "slot", "db_numbers"))

    # ---- readings ----------------------------------------------------------------------------
    def _build_readings(self):
        self.r_info = ttk.Label(self.t_r, text="Answer the questions first.", wraplength=980, justify="left")
        self.r_info.pack(anchor="w", padx=14, pady=(10, 4))
        self.practice_hint = ttk.Label(self.t_r, text="", foreground=themes.colour("accent"), wraplength=980, justify="left")
        self.practice_hint.pack(anchor="w", padx=14)
        holder = ttk.Frame(self.t_r)
        holder.pack(fill="both", expand=True, padx=14, pady=6)
        self._canvas = tk.Canvas(holder, highlightthickness=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self.grid_frame = ttk.Frame(self._canvas)
        self._canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind("<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        scrollwheel.attach(self._canvas)
        bar = ttk.Frame(self.t_r)
        bar.pack(fill="x", padx=14, pady=8)
        self.btn_read = ttk.Button(bar, text="Record reading", command=self.record_reading)
        self.btn_read.pack(side="left")
        self.btn_find = ttk.Button(bar, text="Find tags", command=self.find_tags, state="disabled")
        self.btn_find.pack(side="left", padx=8)
        self.btn_review = ttk.Button(bar, text="Next: review", command=self._to_review)
        self.btn_review.pack(side="right")
        ttk.Button(bar, text="Import tag list ...", command=self.import_tag_list).pack(side="left", padx=8)
        self.btn_conn_tags = ttk.Button(bar, text="Use a connection's tags ...", command=self.use_connection_tags, state="disabled")
        self.btn_conn_tags.pack(side="left", padx=8)
        ttk.Button(bar, text="Check tags and AI ...", command=self.show_tag_check).pack(side="left", padx=8)
        self.check = TagCheckView(self.t_r, self)          # laid over the readings while open
        self.status = ttk.Label(bar, text="", foreground=themes.colour("muted"))
        self.status.pack(side="left", padx=12)

    def show_tag_check(self):
        if self.chosen:
            self.build_tags()                              # so the step buttons above count the same tags as the table
        self.check.place(x=0, y=0, relwidth=1, relheight=1)
        self.check.lift()
        self.check.refresh()

    def hide_tag_check(self):
        self.check.place_forget()

    def _fill_readings(self):
        self.check.reset()
        self.hide_tag_check()
        for w in self.grid_frame.winfo_children():
            w.destroy()
        d = cm.derive(self.answers)
        self.mode, self.from_ticked, self._restored = "search", False, False
        self.signals = d["machine"]["signals"]
        self.chosen, self.cands, self.moments = {}, {}, []
        self.point_tags = []
        proto = d["protocol"]
        self.btn_conn_tags.configure(state="normal" if proto in ("opcua", "bacnet") else "disabled")
        if proto in ("opcua", "bacnet"):
            self.r_info.configure(text="OPC UA and BACnet expose real tag names, so there is nothing to scan. Add the connection on Connections, pick the "
                                       "points with Browse and read them there, then press Use a connection's tags. Those tags come in as 'unverified' "
                                       "(no HMI readings behind them): check each value against the HMI or the BMS screen before you leave site.")
        elif not self.regions:
            self.r_info.configure(text="No memory regions to read for this answer set.")
        self._render_grid()
        self._update_info()
        self._practice_toggled(refresh_only=True)

    def _render_grid(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        for i, h in enumerate(("Signal", "HMI shows now", "Chosen address", "Readings (HMI vs PLC)")):
            ttk.Label(self.grid_frame, text=h, font=("Segoe UI", 9, "bold")).grid(row=0, column=i, sticky="w", padx=6, pady=(0, 4))
        self.hmi_vars, self.pick_vars, self.read_labels, self.pick_boxes = {}, {}, {}, {}
        for r, s in enumerate(self.signals, start=1):
            ttk.Label(self.grid_frame, text=s["label"]).grid(row=r, column=0, sticky="w", padx=6, pady=2)
            self.hmi_vars[s["key"]] = tk.StringVar()
            ttk.Entry(self.grid_frame, textvariable=self.hmi_vars[s["key"]], width=14).grid(row=r, column=1, sticky="w", padx=6)
            self.pick_vars[s["key"]] = tk.StringVar()
            cb = ttk.Combobox(self.grid_frame, textvariable=self.pick_vars[s["key"]], state="readonly", width=34, values=[])
            cb.grid(row=r, column=2, sticky="w", padx=6)
            cb.bind("<<ComboboxSelected>>", lambda e, k=s["key"]: self._pick(k))
            self.pick_boxes[s["key"]] = cb
            if (self.mode == "verify" or self._restored) and s["key"] in self.chosen:
                c = self.chosen[s["key"]]
                if s["kind"] == "bool":                       # an on/off address is (region, address, bit)
                    region, addr, kind = c[0], c[1], "on/off"
                else:
                    region, addr, kind = c.region, c.addr, c.datatype + (f" {c.byte_order}" if c.datatype.endswith("32") else "")
                place = cm.format_address("mc", region, addr, "") if region.xy else f"DB{region.db}.{addr}" if region.area == "DB" else f"{region.area}[{addr}]" if region.area in ("holding", "input", "coil") else f"{region.area}{addr}"
                lab = f"{place}  {kind}  ({'from the list' if self.mode == 'verify' else 'saved'})"
                cb.configure(values=[lab]); cb.current(0)
            self.read_labels[s["key"]] = ttk.Label(self.grid_frame, text="", foreground=themes.colour("muted"))
            self.read_labels[s["key"]].grid(row=r, column=3, sticky="w", padx=6)

    def _next_phase(self):
        if self.mode == "verify":
            return "verify"           # the address came from the programmer, not from these readings, so every reading can prove it
        n = len(self.moments)
        return READINGS_PLAN[n] if n < len(READINGS_PLAN) else "verify"

    def _update_info(self):
        n = len(self.moments)
        nxt = self._next_phase()
        if self.mode == "verify":
            txt = (f"Verifying the imported tag list ({len(self.signals)} tags). Type what the HMI shows for the signals it displays (leave the rest blank) and press Record reading. "
                   f"A tag is confirmed by two readings at least {cm.MIN_GAP_S} s apart with different values. Readings so far: {n}.")
            self.r_info.configure(text=txt)
            self.btn_find.configure(state="disabled")
            return
        if n < 2:
            txt = f"Reading {n + 1} of 2 to FIND the addresses. Type what the HMI shows for each signal you can see (leave blank if it is not shown), then press Record reading."
        elif n == 2 and not self.chosen:
            txt = "Press Find tags: every address is tried against both readings."
        elif n < 4:
            txt = f"Reading {n + 1} to VERIFY (fresh values, after the address was chosen). Wait at least {cm.MIN_GAP_S} s and let the values move first."
        else:
            txt = "Four readings are in. Record another verify reading if a tag is still 'probable', or go to Review."
        self.r_info.configure(text=txt)
        self.btn_find.configure(state="normal" if len(self.moments) >= 2 else "disabled")

    def _practice_toggled(self, refresh_only=False):
        if self.practice_var.get():
            if self.practice is None:
                self.practice = PracticePLC()
            self._practice_values()
        else:
            self.practice = None
            self.practice_hint.configure(text="")

    def practice_next_values(self):
        """What the simulated HMI will show at the NEXT reading (so a person rehearsing knows what to type)."""
        return self.practice.hmi_text(self.practice.k + 1) if self.practice is not None else {}

    def _practice_values(self):
        if self.practice is not None:
            show = ", ".join(f"{k} = {v}" for k, v in self.practice_next_values().items())
            self.practice_hint.configure(text=f"PRACTICE MODE. The simulated HMI shows: {show}.  Type those values, then press Record reading.")

    def record_reading(self):
        if self._busy or not self.regions:
            return
        hmi = {}
        for s in self.signals:
            t = self.hmi_vars[s["key"]].get().strip()
            if not t:
                continue
            try:
                hmi[s["key"]] = cm.hmi_reading(s, t)
            except ValueError:
                messagebox.showerror("Not a number", f"'{t}' for {s['label']} is not a number (use ON/OFF for on/off signals).")
                return
        if not hmi:
            messagebox.showinfo("Nothing typed", "Type at least one value the HMI shows right now.")
            return
        phase = self._next_phase()
        if phase == "verify" and not self.chosen:
            messagebox.showinfo("Find the tags first", "Press Find tags after the two finding readings, then record verify readings.")
            return
        self._busy = True
        self.btn_read.configure(state="disabled")
        self.status.configure(text="Reading the PLC ...")
        regions = [r for r in self.regions if r.enabled]
        if self.practice is not None:
            self.practice.advance()
        reader = self.practice if self.practice is not None else self._make_reader()
        if reader is None:
            self._busy = False
            self.btn_read.configure(state="normal")
            return

        def work():
            try:
                mem = {r.name: reader.read_region(r) for r in regions}
                self._q.put(("moment", (hmi, mem, phase)))
            except Exception as e:      # noqa: BLE001 -- show whatever the driver said
                self._q.put(("error", str(e)))

        if self.sync:
            work()
            self._pump()
        else:
            threading.Thread(target=work, daemon=True).start()

    def _make_reader(self):
        if self.driver_factory is None:
            messagebox.showerror("Not available", "The PLC drivers are not loaded: use Practice mode, or run ProtoProbe from the main app.")
            return None
        a, d = self.answers, cm.derive(self.answers)
        p = d["protocol"]
        if p == "modbus_rtu":
            messagebox.showinfo("Serial Modbus", "Create the serial connection in Connections first; the wizard reads TCP/IP PLCs directly.")
            return None
        iface = {"ip": a.get("plc_ip", ""), "port": d["port"]}
        if p == "mc":
            iface["transport"] = d["transport"]
            if d["local_ip"]:
                iface["local_ip"] = d["local_ip"]
        if p == "s7":
            iface = {"ip": a.get("plc_ip", ""), "rack": int(a.get("rack") or 0), "slot": int(a.get("slot") or 1)}
        if p == "modbus_tcp":
            iface["unit_id"] = int(a.get("unit_id") or 1)
        return DriverReader(p, iface, self.driver_factory, self.build_range_tags)

    def _pump(self):
        try:
            while True:
                kind, data = self._q.get_nowait()
                if kind == "moment":
                    hmi, mem, phase = data
                    at = (1793955600 + len(self.moments) * 600) if self.practice is not None else time.time()
                    self.moments.append(cm.Moment(at, hmi, mem, phase))
                    self._after_moment()
                elif kind == "probe":
                    self._probe_done(data)
                elif kind == "error":
                    messagebox.showerror("Could not read the PLC", data)
                    self._busy = False
                    self.btn_read.configure(state="normal")
                    self.status.configure(text="")
        except queue.Empty:
            pass
        if not self.sync:
            self.after(150, self._pump)

    def _after_moment(self):
        self._busy = False
        self.btn_read.configure(state="normal")
        m = self.moments[-1]
        n = len(self.moments)
        self.status.configure(text=f"Reading {n} recorded ({m.phase}).")
        for v in self.hmi_vars.values():
            v.set("")
        if m.phase == "verify":
            self._show_verify(m)
        self._update_info()
        self._practice_values()

    # ---- connection test ---------------------------------------------------------------------
    def test_connection(self):
        a = self.collect_answers()
        d = cm.derive(a)
        if d["protocol"] != "mc":
            self.test_msg.configure(text="The connection test is for Mitsubishi SLMP for now.")
            return
        if not a.get("plc_ip"):
            self.test_msg.configure(text="Type the PLC IP address first.")
            return
        self.btn_test.configure(state="disabled")
        self.test_msg.configure(text="Sending one read-only request to each port over UDP and TCP ...")

        def work():
            res = slmp_probe.probe(a["plc_ip"], local_ip=a.get("local_ip") or None, timeout=1.0)
            self._q.put(("probe", res))

        if self.practice_var.get():
            self._q.put(("probe", [{"transport": "udp", "port": 5006, "status": "ok", "end_code": 0, "text": "", "reply_hex": ""}]))
        elif self.sync:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        if self.sync:
            self._pump()

    def _probe_done(self, res):
        self.btn_test.configure(state="normal")
        self.test_msg.configure(text=slmp_probe.describe(res))
        b = slmp_probe.best(res)
        if b:
            self.answer_vars["slmp_transport"].set(b["transport"])
            self.answer_vars["plc_port"].set(str(b["port"]))

    # ---- the programmer's tag list ---------------------------------------------------------
    def import_tag_list(self, path=None):
        d = cm.derive(self.collect_answers())
        if d["protocol"] not in ("mc", "s7"):
            messagebox.showinfo("Not available yet", "Tag-list import works for Mitsubishi (GX Works3 label export) and Siemens (TIA Portal tag table, or SIMATIC Manager symbol table).")
            return
        types = [("TIA Portal tag table / SIMATIC Manager symbol table", "*.xlsx *.csv *.txt *.sdf *.asc")] if d["protocol"] == "s7" else [("GX Works3 label export", "*.tsv *.txt *.csv")]
        path = path or filedialog.askopenfilename(filetypes=types + [("All files", "*.*")])
        if not path:
            return
        self.load_imported(cm.parse_tag_file(path, d["protocol"], d["byte_orders"][0]))

    def load_tag_list(self, text, byte_order="CDAB"):
        """The GX Works3 label list as text (used by tests and paste)."""
        self.load_imported(cm.parse_gx_labels(text, byte_order))

    def load_imported(self, r):
        if r.get("error"):
            messagebox.showerror("Could not read the list", r["error"])
            return
        if not r["tags"]:
            messagebox.showerror("Nothing to import", "No usable tags found.\n\n" + "\n".join(f"{n}: {why}" for n, why in r["skipped"][:12]))
            return
        self._use_imported(r["tags"])
        renamed = [t for t in r["tags"] if t.get("renamed_from")]
        self.status.configure(text=f"{len(self.signals)} tags imported" + (f", {len(r['skipped'])} skipped" if r["skipped"] else "")
                              + (f", {len(renamed)} renamed (spaces became _)" if renamed else "") + ".")
        notes = [f"{n}: {why}" for n, why in r["skipped"][:25]] + [f"renamed: {t['renamed_from']} -> {t['name']}" for t in renamed[:15]]
        if notes:
            messagebox.showinfo("Please check", "\n".join(notes))

    def _use_imported(self, tags):
        """Put tags whose addresses are already known on step 3: every reading then proves them."""
        self.check.reset()
        self.hide_tag_check()
        self.mode, self.from_ticked = "verify", False
        self.answers = self.collect_answers()
        self.signals = [cm.imported_signal(t) for t in tags]
        self.regions = cm.import_regions(tags)
        self.chosen, self.cands, self.moments = {}, {}, []
        for sig in self.signals:
            t = sig["imported"]
            region = next(rg for rg in self.regions if rg.area == t["area"] and rg.db == t.get("db") and rg.start <= t["number"] <= rg.end)
            if sig["kind"] == "bool":
                self.chosen[sig["key"]] = (region, t["number"], None)
            else:
                self.chosen[sig["key"]] = cm.candidate_for_import(t, region)
        self._render_grid()
        self.nb.select(self.t_r)

    def _load_ticked(self):
        """Tags already ticked for the output JSON on the matching connection, so they are not entered twice. True when used."""
        if self.app is None or self.practice_var.get():
            return False
        answers = self.collect_answers()
        protocol = cm.derive(answers)["protocol"]
        ip = str(answers.get("plc_ip", "")).strip()
        matching = [c for c in getattr(self.app, "connections", {}).values()
                    if c.protocol == cm.TICKED_PROTOCOL.get(protocol) and any(str(t.get("output") or "").strip() for t in c.tags)
                    and (not ip or str((c.interface or {}).get("ip", "")) == ip)]
        if len(matching) != 1:                               # none, or two devices and no IP to tell them apart: do not guess
            return False
        xy = (matching[0].interface or {}).get("xy_numbers")
        xy = xy if xy in ("octal", "hex") else answers.get("xy_numbers")
        tags, skipped = cm.ticked_tags(protocol, matching[0].tags, xy)
        if not tags:
            return False
        if any(t.get("xy") for t in tags):
            self.answer_vars["xy_numbers"].set(xy)
        self._use_imported(tags)
        self.from_ticked = True
        self.status.configure(text=f"{len(tags)} tag(s) ticked for the output JSON, from {matching[0].name}."
                              + (" Left out: " + ", ".join(f"{n} ({w})" for n, w in skipped[:4]) if skipped else ""))
        return True

    def apply_suggested_scales(self):
        """The address is right but the HMI shows the value scaled: set the scale the readings point to."""
        changed = []
        for sig in self.signals:
            c = self.chosen.get(sig["key"])
            if c is None or sig["kind"] == "bool":
                continue
            pairs = []
            for m in self.moments:
                if sig["key"] in m.hmi:
                    read = cm.decode_candidate(m.memory, c)
                    if read is not None:
                        pairs.append((m.hmi[sig["key"]][0], read / c.scale if c.scale else read))
            if pairs and all(abs(h - r * c.scale) > m.hmi[sig["key"]][1] for (h, r), m in zip(pairs, [mm for mm in self.moments if sig["key"] in mm.hmi])):
                sc = cm.suggest_scale(pairs)
                if sc:
                    c.scale = sc
                    changed.append(f"{sig['name']} x{sc:g}")
        self.build_tags()
        return changed

    # ---- finding ------------------------------------------------------------------------------
    def find_tags(self):
        finds = [m for m in self.moments if m.phase == "find"]
        if len(finds) < 2:
            messagebox.showinfo("Two readings first", "Record two finding readings (with different HMI values) first.")
            return
        d = cm.derive(self.answers)
        self.cands, self.chosen = {}, {}
        problems = []
        for s in self.signals:
            key = s["key"]
            if not any(key in m.hmi for m in finds):
                continue
            if s["kind"] == "bool":
                c = cm.find_bits(finds, key, self.regions)
                self.cands[key] = c
                labels = [f"{r.name} {a}" + (f" bit {b}" if b is not None else "") for r, a, b in c]
            else:
                c = cm.find_numeric(finds, key, self.regions, d["byte_orders"], kind=s["kind"])
                self.cands[key] = c
                labels = [x.label() + ("" if x.strong else "  (partial)") for x in c]
                if c and not c[0].discriminating:
                    problems.append(s["label"])
            box = self.pick_boxes[key]
            box.configure(values=labels or ["(nothing found)"])
            if labels:
                box.current(0)
                self._pick(key)
            else:
                self.pick_vars[key].set("(nothing found)")
        msg = "Tags found. Check each choice, then record two VERIFY readings."
        if problems:
            msg += "  Readings too close together to tell candidates apart for: " + ", ".join(problems) + ". Record another finding reading after the value has moved."
        self.status.configure(text=msg)
        self._update_info()

    def _pick(self, key):
        box = self.pick_boxes[key]
        i = box.current()
        cands = self.cands.get(key, [])
        if 0 <= i < len(cands):
            self.chosen[key] = cands[i]
        else:
            self.chosen.pop(key, None)

    # ---- verifying ----------------------------------------------------------------------------
    def _decode(self, signal, cand, memory):
        if signal["kind"] == "bool":
            region, addr, bit = cand
            return cm.decode_bit(memory, region, addr, bit)
        return cm.decode_candidate(memory, cand)

    def _show_verify(self, m):
        for s in self.signals:
            key = s["key"]
            if key in self.chosen and key in m.hmi:
                read = self._decode(s, self.chosen[key], m.memory)
                hmi = m.hmi[key][0]
                ok = read is not None and abs(read - hmi) <= m.hmi[key][1]
                old = self.read_labels[key].cget("text")
                note = "no data" if read is None else f"{hmi:g} vs {read:g} " + ("OK" if ok else "MISMATCH")
                self.read_labels[key].configure(text=(old + "   " if old else "") + note)

    def _evidence_for(self, s, cand):
        out = []
        for m in self.moments:
            if s["key"] not in m.hmi:
                continue
            read = self._decode(s, cand, m.memory)
            if read is None:
                continue
            tol = m.hmi[s["key"]][1]
            ev = cm.evidence(m.hmi[s["key"]][0], round(read, 6), m.at, m.phase, self.who())
            ev["tolerance"] = tol
            out.append(ev)
        return out

    def who(self):
        return getattr(self, "engineer_var", tk.StringVar()).get().strip()

    # ---- review -------------------------------------------------------------------------------
    def use_connection_tags(self, conn_name=None):
        """OPC UA / BACnet: take the tags of a connection proved on the Connections screen into the pack (they carry no HMI evidence)."""
        proto = cm.derive(self.answers)["protocol"]
        want = {"opcua": "opcua", "bacnet": "bacnet_ip"}.get(proto)
        if want is None:
            messagebox.showinfo("Not for this PLC", "Only OPC UA and BACnet tags come from a connection; the other PLCs are found from readings.")
            return None
        conns = {c.name: c for c in getattr(self.app, "connections", {}).values() if c.protocol == want}
        if not conns:
            messagebox.showinfo("No connection yet", f"Add a {'OPC UA' if want == 'opcua' else 'BACnet/IP'} connection on Connections and pick its points with Browse first.")
            return None
        if conn_name is None:
            if len(conns) == 1:
                conn_name = next(iter(conns))
            else:
                from tkinter import simpledialog
                conn_name = simpledialog.askstring("Which connection?", "Connection name (" + ", ".join(conns) + "):",
                                                   initialvalue=next(iter(conns)), parent=self)
                if not conn_name:
                    return None
        conn = conns.get(conn_name.strip())
        if conn is None:
            messagebox.showerror("No such connection", f"There is no {want} connection called {conn_name!r}.")
            return None
        tags, skipped = cm.named_point_tags(want, conn.tags)
        iface = conn.interface or {}
        if want == "opcua" and iface.get("endpoint") and not str(self.answers.get("opcua_endpoint", "")).strip():
            self.answers["opcua_endpoint"] = str(iface["endpoint"]).strip()     # the address that was proved, not one rebuilt from ip:port
        if want == "bacnet_ip" and iface.get("device_ip") and not str(self.answers.get("plc_ip", "")).strip():
            self.answers["plc_ip"] = str(iface["device_ip"]).strip()
        if want == "bacnet_ip" and str(iface.get("device_port", "")).strip() and not str(self.answers.get("plc_port", "")).strip():
            self.answers["plc_port"] = str(iface["device_port"]).strip()      # the UDP port that was proved, not the 47808 default
        self.point_tags = tags
        msg = f"{len(tags)} tag(s) taken from {conn.name}" + (f", {len(skipped)} left out: " + "; ".join(f"{n}: {w}" for n, w in skipped[:3]) if skipped else "") + "."
        self.status.configure(text=msg)
        self.build_tags()
        return tags, skipped

    def _build_review(self):
        ttk.Label(self.t_v, wraplength=980, foreground=themes.colour("muted"), justify="left",
                  text="confirmed: matched the HMI twice.   probable: fits, not proved.   unverified: not used.   Double-click a name to rename.").pack(anchor="w", padx=14, pady=(10, 4))
        cols = ("name", "address", "type", "scale", "role", "unit", "conf", "evidence")
        self.tree = ttk.Treeview(self.t_v, columns=cols, show="headings", height=14)
        for c, w in (("name", 170), ("address", 120), ("type", 110), ("scale", 60), ("role", 90), ("unit", 60), ("conf", 90), ("evidence", 300)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w, anchor="w")
        self.apply_palette()
        self.tree.pack(fill="both", expand=True, padx=14, pady=6)
        self.tree.bind("<Double-1>", self._rename)
        self.rename = {}
        rb = ttk.Frame(self.t_v)
        rb.pack(fill="x", padx=14, pady=8)
        ttk.Button(rb, text="Apply suggested scales", command=self._apply_scales_clicked).pack(side="left")
        self.scale_msg = ttk.Label(rb, text="", foreground=themes.colour("muted"))
        self.scale_msg.pack(side="left", padx=10)
        ttk.Button(rb, text="Next: cloud data", command=lambda: self.go_step(4)).pack(side="right")

    def _to_review(self):
        self.build_tags()
        self.nb.select(self.t_v)

    def build_tags(self):
        d = cm.derive(self.answers)
        tags = []
        for s in self.signals:
            key = s["key"]
            if key not in self.chosen:
                continue
            cand = self.chosen[key]
            ev = self._evidence_for(s, cand)
            name = self.rename.get(key) or s["name"]
            if s["kind"] == "bool":
                region, addr, bit = cand
                address = cm.format_address(d["protocol"], region, addr, "bool", bit if bit is not None else None)
                tag = cm.make_tag(s, address, "bool", "", 1, ev, name=name)
            else:
                address = cm.format_address(d["protocol"], cand.region, cand.addr, cand.datatype)
                tag = cm.make_tag(s, address, cand.datatype, cand.byte_order if cand.datatype.endswith("32") else "", cand.scale, ev, name=name)
            tags.append(tag)
        tags += [dict(t) for t in getattr(self, "point_tags", [])]
        self.tags = tags
        self.after_idle(self._update_steps)
        for i in self.tree.get_children():
            self.tree.delete(i)
        for t in tags:
            n_ev = len(t["evidence"])
            good = sum(1 for e in t["evidence"] if cm._matches(e, t))
            self.tree.insert("", "end", iid=t["name"], tags=(t["confidence"],),
                             values=(t["name"], t["address"], t["datatype"] + (f" {t['byte_order']}" if t.get("byte_order") else ""),
                                     t.get("scale", ""), t["role"], t.get("unit", ""), t["confidence"], f"{good} of {n_ev} readings match"))
        self._refresh_export()
        return tags

    def _apply_scales_clicked(self):
        changed = self.apply_suggested_scales()
        self.scale_msg.configure(text=("Scale set: " + ", ".join(changed)) if changed else "No scale to suggest: the readings do not point to a power of ten.")

    def _rename(self, _event):
        sel = self.tree.selection()
        if not sel:
            return
        old = sel[0]
        from tkinter import simpledialog
        new = simpledialog.askstring("Tag name", "Tag name (letters, digits, _ . - [ ]):", initialvalue=old, parent=self)
        if not new:
            return
        key = next((s["key"] for s in self.signals if (self.rename.get(s["key"]) or s["name"]) == old), None)
        if key:
            self.rename[key] = new.strip()
            self.build_tags()

    # ---- export -------------------------------------------------------------------------------
    def _build_export(self):
        row = ttk.Frame(self.t_e)
        row.pack(fill="x", padx=14, pady=(14, 4))
        ttk.Label(row, text="Your name (recorded with the evidence)").pack(side="left")
        self.engineer_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.engineer_var, width=24).pack(side="left", padx=8)
        self.exp_text = tk.Text(self.t_e, height=3, wrap="word")
        self.exp_text.pack(fill="x", padx=14, pady=4)
        self.exp_text.configure(state="disabled")
        bar = ttk.Frame(self.t_e)
        bar.pack(side="bottom", fill="x", padx=14, pady=(2, 8))
        ttk.Button(bar, text="Save commissioning pack ...", command=self.save).pack(side="left")
        ttk.Button(bar, text="Save CONFIG for the standard flow ...", command=self.save_standard).pack(side="left", padx=8)
        ttk.Label(bar, foreground=themes.colour("muted"), text="Pack: import it in the dashboard (Commissioning > Import pack).").pack(side="left", padx=10)
        self.deploy = deploy_step.DeployPanel(self.t_e, self)
        self.deploy.pack(fill="both", expand=True, padx=14, pady=4)

    def pack_dict(self):
        if not hasattr(self, "tags"):
            self.build_tags()
        answers = self.answers
        xy = {c[0].xy if isinstance(c, tuple) else c.region.xy for c in self.chosen.values()} - {None}
        if xy:                                             # the tag addresses are written this way, whatever step 2 says now
            answers = {**answers, "xy_numbers": xy.pop()}
        return cm.build_pack(answers, self.tags, self.who())

    def _refresh_export(self):
        pack = self.pack_dict()
        s = cm.summary(pack)
        errs = cm.validate_pack(pack)
        lines = [f"{len(self.tags)} tags:  {s['confirmed']} confirmed,  {s['probable']} probable,  {s['unverified']} unverified.", ""]
        if s["probable"] or s["unverified"]:
            lines.append("Not confirmed yet: record more VERIFY readings (values must change and be at least 30 s apart) before you leave site.")
        if errs:
            lines += ["", "Fix before exporting:"] + ["  - " + e for e in errs]
        self.exp_text.configure(state="normal")
        self.exp_text.delete("1.0", "end")
        self.exp_text.insert("1.0", "\n".join(lines))
        self.exp_text.configure(state="disabled")

    def save(self, path=None):
        pack = self.pack_dict()
        errs = cm.validate_pack(pack)
        if errs:
            messagebox.showerror("The pack has problems", "\n".join(errs))
            return None
        path = path or filedialog.asksaveasfilename(defaultextension=".json", initialfile=f"{self.answers.get('machine_id', 'machine')}-commissioning.json",
                                                    filetypes=[("Commissioning pack", "*.json")])
        if not path:
            return None
        cm.save_pack(pack, path)
        messagebox.showinfo("Saved", f"Saved {path}\n\nImport it in the dashboard: Commissioning > Import pack.")
        return path
