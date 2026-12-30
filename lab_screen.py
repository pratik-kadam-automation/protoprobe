"""lab_screen.py -- the Test lab screen: practice and exploring on THIS laptop only (full Node-RED, a local MQTT broker, Grafana, a simulated PLC, an MQTT listener).
Everything here is SIMULATION and nothing in it reaches a real machine, gateway, broker or dashboard. The logic is in lab.py."""
import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import lab
import lab_broker
import lab_flow
import lab_mqtt_view
import lab_setup
import lab_sims
import lab_st
import lab_window
import prefs
import themes


class LabScreen(ttk.Frame):
    def __init__(self, parent, app, finder=None, popen=None):
        super().__init__(parent)
        self.app = app
        self.finder = finder or lab.find_tool
        import protoprobe                                    # here, not at the top: protoprobe imports this module
        self.procs = lab.Processes(popen=popen or __import__("subprocess").Popen, hidden_kwargs=protoprobe.hidden_subprocess_kwargs())   # no black console window
        self.opener = lab.open_page
        self.pending_open = {}                               # tool name -> when it was started: its page opens once the port answers
        self.sim = None
        self.st_source = lab_st.SAMPLE                       # kept while ProtoProbe is open, not saved to disk
        self.st_win = None
        self.broker = None                                   # the built-in MQTT broker (used when Mosquitto is not installed)
        self.mq_view = None
        self.tabs_window = None
        self.setting_up = set()
        self.rows = {}
        self._q = queue.Queue()
        self._build()
        self.refresh()
        self.after(1500, self._tick)

    def base(self):
        wf = getattr(self.app, "workspace_file", None)
        return lab.lab_dir(wf) if wf else os.path.join(os.path.expanduser("~"), "ProtoProbe-lab")

    # ---- layout -------------------------------------------------------------------------------------------------------------
    def _build(self):
        ttk.Label(self, text="Test lab", font=("Segoe UI", 16)).pack(anchor="w", padx=20, pady=(16, 2))
        banner = tk.Label(self, text="SIMULATION  -  everything here runs on THIS laptop only. Values are not real. Never point it at a real gateway, broker or dashboard.",
                          background=themes.colour("warn"), foreground="#000000", anchor="w", padx=10, pady=6, font=("Segoe UI", 10, "bold"))
        banner.pack(fill="x", padx=20, pady=4)
        ttk.Label(self, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Use it to explore Node-RED in full (any node, dashboards), rehearse a flow against a simulated PLC and a local MQTT broker, and try Grafana, before anything "
                       "goes near a machine. ProtoProbe only starts programs you have installed yourself; it installs nothing.").pack(anchor="w", padx=20)
        tools = ttk.LabelFrame(self, text="Programs on this laptop")
        tools.pack(fill="x", padx=20, pady=8)
        for name in ("nodered", "mosquitto", "grafana"):
            info = lab.TOOLS[name]
            row = ttk.Frame(tools)
            row.pack(fill="x", padx=8, pady=3)
            dot = ttk.Label(row, text="o", width=2)
            dot.pack(side="left")
            ttk.Label(row, text=info["title"], width=38).pack(side="left")
            status = ttk.Label(row, text="", width=46)
            status.pack(side="left")
            start = ttk.Button(row, text="Start", command=lambda n=name: self.start(n))
            start.pack(side="left", padx=2)
            stop = ttk.Button(row, text="Stop", command=lambda n=name: self.stop(n))
            stop.pack(side="left", padx=2)
            setup = None
            if name in ("nodered", "grafana"):
                setup = ttk.Button(row, text="Set up for me", command=lambda n=name: self.setup(n))
                setup.pack(side="left", padx=2)
            if info["url"]:
                ttk.Button(row, text="Open window", command=lambda n=name: self.open_tool(n)).pack(side="left", padx=2)
            if name == "nodered":
                ttk.Button(row, text="Load standard flow...", command=self.load_standard).pack(side="left", padx=2)
                ttk.Button(row, text="Export for M300...", command=self.export_m300).pack(side="left", padx=2)
            self.rows[name] = {"dot": dot, "status": status, "start": start, "stop": stop, "setup": setup}
        sim = ttk.LabelFrame(self, text="Simulated PLC (Modbus TCP, reads only)")
        sim.pack(fill="x", padx=20, pady=4)
        r = ttk.Frame(sim)
        r.pack(fill="x", padx=8, pady=4)
        ttk.Label(r, text="Port:").pack(side="left")
        self.sim_port = tk.StringVar(value=str(lab.SIM_PORT))
        ttk.Entry(r, textvariable=self.sim_port, width=7).pack(side="left", padx=4)
        self.sim_btn = ttk.Button(r, text="Start simulated PLC", command=self.toggle_sim)
        self.sim_btn.pack(side="left", padx=6)
        ttk.Button(r, text="Add it as a connection", command=self.add_sim_connection).pack(side="left", padx=2)
        self.sim_label = ttk.Label(r, text="stopped")
        self.sim_label.pack(side="left", padx=10)
        sc = ttk.Frame(sim)
        sc.pack(fill="x", padx=8, pady=(0, 4))
        ttk.Label(sc, text="Scenario:").pack(side="left")
        self.scenario = tk.StringVar(value=lab.SCENARIOS["basic"][0])
        box = ttk.Combobox(sc, textvariable=self.scenario, state="readonly", width=26, values=[title for title, _ in lab.SCENARIOS.values()])
        box.pack(side="left", padx=4)
        box.bind("<<ComboboxSelected>>", lambda e: self.choose_scenario())
        ttk.Button(sc, text="Structured Text program...", command=self.open_st).pack(side="left", padx=6)
        self.scenario_note = ttk.Label(sim, foreground=themes.colour("muted"), wraplength=1000, justify="left", text=lab.SCENARIOS["basic"][1])
        self.scenario_note.pack(anchor="w", padx=8)
        ttk.Label(sim, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Same registers in every scenario: " + "; ".join(f"{n} ({'HR' if rt == 'holding' else 'IR'}{a}, {dt})" for n, rt, a, dt, _ in lab.SIM_TAGS) +
                       ". Add it as a connection, read it, build a flow on the Node-RED flow tab, then press 'Copy lab flow' there and import it into the lab Node-RED.").pack(anchor="w", padx=8, pady=(0, 6))
        self.build_standins()
        mq = ttk.LabelFrame(self, text="MQTT check (listen; test message to this laptop only)")
        mq.pack(fill="x", padx=20, pady=4)
        m = ttk.Frame(mq)
        m.pack(fill="x", padx=8, pady=4)
        self.m_host, self.m_port, self.m_topic = tk.StringVar(value="127.0.0.1"), tk.StringVar(value=str(lab.MQTT_PORT)), tk.StringVar(value=lab.LAB_TOPIC_PREFIX + "#")
        for label, var, w in (("Broker:", self.m_host, 20), ("Port:", self.m_port, 6), ("Topic:", self.m_topic, 28)):
            ttk.Label(m, text=label).pack(side="left", padx=(6, 2))
            ttk.Entry(m, textvariable=var, width=w).pack(side="left")
        ttk.Button(m, text="Listen 8 s", command=lambda: self.mqtt(False)).pack(side="left", padx=6)
        ttk.Button(m, text="Send a test message and listen", command=lambda: self.mqtt(True)).pack(side="left")
        ttk.Button(m, text="Open MQTT viewer...", command=self.open_mqtt_viewer).pack(side="left", padx=6)
        ttk.Label(mq, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Listening works against any broker you type (nothing is sent but the subscribe). The test message goes only to a broker on this laptop, on a topic starting with "
                       f"{lab.LAB_TOPIC_PREFIX}. For full messages, a password or TLS use the MQTT viewer (it only listens).").pack(anchor="w", padx=8, pady=(0, 6))
        self.log = tk.Text(self, height=9, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=20, pady=8)

    def find(self, name):
        """The program's path: the one the person installed, else the one 'Set up for me' put in the lab folder, else ''."""
        p = self.finder(name)
        if p:
            return p
        if name == "nodered":
            return lab_setup.lab_red_js(self.base())
        if name == "grafana":
            return lab_setup.lab_grafana(self.base())
        return ""

    def node_path(self):
        return lab_setup.lab_node(self.base()) or self.finder("node")

    # ---- tools --------------------------------------------------------------------------------------------------------------
    def refresh(self):
        for name, ui in self.rows.items():
            st = lab.status_of(name, self.find)
            builtin = name == "mosquitto" and not st["installed"]
            running = self.procs.running(name) or (builtin and self.broker is not None and self.broker.running())
            if running:
                text, colour = ("running: built-in broker" if builtin else "running (started by ProtoProbe)"), "ok"
            elif st["port_open"]:
                text, colour = f"something already answers on port {lab.TOOLS[name]['port']}", "ok"
            elif name in self.setting_up:
                text, colour = "setting up... (see the log below)", "warn"
            elif builtin:
                text, colour = "built-in broker ready (Mosquitto not installed: not needed)", "muted"
            elif st["installed"]:
                text, colour = "installed, not running", "muted"
            else:
                text, colour = "not found: press Set up for me", "warn"
            ui["dot"].configure(foreground=themes.colour(colour))
            ui["status"].configure(text=text, foreground=themes.colour(colour))
            can_start = (st["installed"] or builtin) and not running and not st["port_open"]
            ui["start"].configure(state="normal" if can_start else "disabled")
            ui["stop"].configure(state="normal" if running else "disabled")
            if ui["setup"] is not None:
                ui["setup"].configure(state="normal" if not st["installed"] and name not in self.setting_up else "disabled")

    def say(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self, name):
        path = self.find(name)
        if name == "mosquitto" and not path:
            return self.start_builtin_broker()
        if not path:
            self.say(f"{lab.TOOLS[name]['title']}: not found. Press 'Set up for me', or: {lab.TOOLS[name]['hint']}")
            return "not found"
        node = None
        if name == "nodered" and path.endswith(".js"):
            node = self.node_path()
        elif name == "nodered" and not self.finder("node"):
            self.say("Node-RED needs Node.js, which was not found. Press 'Set up for me'.")
            return "no node"
        if name == "nodered" and path.endswith(".js") and not node:
            self.say("The Node.js that 'Set up for me' installed is missing. Press 'Set up for me' again.")
            return "no node"
        if name == "nodered":
            self.preload_standard()
        cmd, cwd, env = lab.prepare(name, self.base(), path, node)
        err = self.procs.start(name, cmd, cwd, env, os.path.join(self.base(), "logs", name + ".log"))
        self.say(f"{name}: " + (err or f"started ({' '.join(cmd[:1])}). It can take up to a minute to answer; its page opens by itself when it does."))
        if not err and lab.TOOLS[name]["url"]:
            self.pending_open[name] = time.time()
        self.refresh()
        return err or None

    def open_tool(self, name):
        """A program's page. Node-RED gets the Lab window: its editor and every web page of the flow as tabs."""
        if name != "nodered":
            return self.opener(lab.TOOLS[name]["url"])
        if self.tabs_window is None:
            self.tabs_window = lab_window.LabWindow(lab.TOOLS[name]["url"].rstrip("/"))
        try:
            return self.opener(self.tabs_window.start())
        except OSError as exc:
            self.say(f"The Lab window could not start ({exc}); opening the editor alone.")
            return self.opener(lab.TOOLS[name]["url"])

    # ---- the standard gateway flow ----------------------------------------------------------------------------------------------
    def flows_path(self):
        return os.path.join(self.base(), "nodered", "lab-flows.json")

    def _prefs_path(self):
        wf = getattr(self.app, "workspace_file", None)
        return prefs.path_for(wf) if wf else ""

    def standard_path(self, ask=False):
        """The standard flow file: remembered, else beside ProtoProbe's folder, else (ask=True) chosen by the person."""
        where = self._prefs_path()
        path = lab_flow.find_standard(prefs.load(where)["standard_flow"] if where else "")
        if not path and ask:
            path = filedialog.askopenfilename(parent=self, title=f"Choose {lab_flow.FILE_NAME} (nodered-gateway-reference, standard\\v4)", filetypes=[("Node-RED flow", "*.json")])
            if path and where:
                data = prefs.load(where)
                data["standard_flow"] = path
                prefs.save(where, data)
        return path or ""

    def _pc_copy(self, standard):
        port = self.sim.port if self.sim and self.sim.running() else int(self.sim_port.get() or lab.SIM_PORT)
        return lab_flow.pc_copy(lab_flow.read_standard(standard), os.path.join(self.base(), "nodered", "lab-log"), port, lab.MQTT_PORT)

    def preload_standard(self):
        """Before Node-RED starts: an empty lab gets the standard flow. A flow that is already there is never touched."""
        if not getattr(self.app, "workspace_file", None) or not lab_flow.is_empty(self.flows_path()):
            return
        standard = self.standard_path()
        if not standard:
            self.say("The standard flow file was not found, so Node-RED starts empty. Stop it and press 'Load standard flow...' to choose the file.")
            return
        try:
            lab_flow.write_flow(self.flows_path(), self._pc_copy(standard))
        except (lab_flow.FlowError, OSError, ValueError) as exc:
            self.say(f"The standard flow was not loaded: {exc}")
            return
        self.say("Standard flow loaded for the demo (simulated) PLC. Run the simulated PLC and the broker to see values.")

    def load_standard(self):
        if self.procs.running("nodered"):
            self.say("Stop Node-RED first, then press 'Load standard flow...' again.")
            return "running"
        standard = self.standard_path(ask=True)
        if not standard:
            return "no file"
        if not lab_flow.is_empty(self.flows_path()) and not messagebox.askyesno(
                "Replace the lab flow?", "The lab Node-RED already has a flow. Replace it with the standard flow set up for the demo PLC?\n\nA copy of the present flow is kept beside it.", parent=self):
            return "kept"
        try:
            kept = lab_flow.write_flow(self.flows_path(), self._pc_copy(standard))
        except (lab_flow.FlowError, OSError, ValueError) as exc:
            self.say(f"The standard flow was not loaded: {exc}")
            return str(exc)
        self.say("Standard flow loaded for the demo PLC. Press Start on Node-RED." + (f" The old flow is in {kept}" if kept else ""))
        return None

    def export_m300(self):
        standard = self.standard_path(ask=True)
        if not standard:
            return "no file"
        try:
            flow, warnings = lab_flow.export_gateway(self.flows_path(), lab_flow.read_standard(standard))
        except lab_flow.FlowError as exc:
            self.say(f"Not exported: {exc}")
            messagebox.showwarning("Not exported", str(exc), parent=self)
            return str(exc)
        out = filedialog.asksaveasfilename(parent=self, title="Save the flow for the M300", initialfile="standard-for-m300.json", defaultextension=".json", filetypes=[("Node-RED flow", "*.json")])
        if not out:
            return "cancelled"
        if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(standard)):
            self.say("Not exported: choose another name, not the standard flow file itself.")
            return "standard"
        try:
            with open(out, "w", encoding="utf-8") as f:
                json.dump(flow, f, indent=1)
        except OSError as exc:
            self.say(f"Not exported: {exc}")
            return str(exc)
        text = "Saved " + out + "\n\nOnly CONFIG and CALC come from the lab; it is what was last DEPLOYED. Not tried on an M300."
        if warnings:
            text += "\n\nCheck before using it:\n- " + "\n- ".join(warnings)
        self.say("Export: " + text.replace("\n", " "))
        messagebox.showinfo("Exported for the M300", text, parent=self)
        return None

    def start_builtin_broker(self):
        if self.broker is not None and self.broker.running():
            return None
        b = lab_broker.LabBroker(lab.MQTT_PORT)
        try:
            b.start()
        except OSError as exc:
            self.say(f"The built-in MQTT broker could not start on port {lab.MQTT_PORT}: {exc}")
            return "busy"
        self.broker = b
        self.say(f"Built-in MQTT broker running on 127.0.0.1:{b.port} (this laptop only, no password). Mosquitto is not needed.")
        self.refresh()
        return None

    def stop(self, name):
        if name == "mosquitto" and self.broker is not None:
            self.broker.stop()
            self.broker = None
        self.procs.stop(name)
        self.say(f"{name}: stopped.")
        self.refresh()

    # ---- "Set up for me" --------------------------------------------------------------------------------------------------------
    SETUP_TEXT = {
        "nodered": "Node-RED will be set up in ProtoProbe's lab folder (nothing is installed on Windows itself, no administrator rights):\n\n"
                   " - Node.js 12 (about 20 MB) from nodejs.org, the version used with Node-RED on the M300\n - Node-RED (about 100 MB) from the npm registry\n\nIt needs the internet and takes a few minutes. Continue?",
        "grafana": "Grafana will be downloaded into ProtoProbe's lab folder (nothing is installed on Windows itself, no administrator rights):\n\n"
                   " - Grafana OSS (about 300 MB) from dl.grafana.com, checked against its published checksum\n\nIt needs the internet. Continue?",
    }

    def setup(self, name, ask=None, sync=False):
        """Fetch Node-RED / Grafana into the lab folder after asking. Returns an error text, or None when started."""
        ask = ask or (lambda text: messagebox.askyesno("Set up " + name, text, parent=self))
        if name in self.setting_up or name not in self.SETUP_TEXT:
            return "busy"
        if not ask(self.SETUP_TEXT[name]):
            return "declined"
        self.setting_up.add(name)
        self.refresh()

        def work():
            err = ""
            try:
                if name == "nodered":
                    lab_setup.setup_nodered(self.base(), lambda t: self._q.put({"log": t}))
                else:
                    lab_setup.setup_grafana(self.base(), lambda t: self._q.put({"log": t}))
            except lab_setup.SetupError as exc:
                err = str(exc)
            except Exception as exc:                        # never let the worker die silently
                err = f"Unexpected problem: {exc}"
            self._q.put({"setup_done": name, "error": err})
        if sync:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        return None

    def stop_all(self):
        if self.mq_view is not None and self.mq_view.win.winfo_exists():
            self.mq_view.close()
        self.procs.stop_all()
        if self.tabs_window is not None:
            self.tabs_window.stop()
        if self.broker is not None:
            self.broker.stop()
            self.broker = None
        self.stop_sim()
        for kind in list(self.standins):
            self.stop_standin(kind)

    # ---- Siemens and Mitsubishi stand-ins --------------------------------------------------------------------------------------
    def build_standins(self):
        self.standins, self.standin_rows = {}, {}
        box = ttk.LabelFrame(self, text="Siemens and Mitsubishi stand-ins (Ethernet only, reads only)")
        box.pack(fill="x", padx=20, pady=4)
        for kind, (title, _, port) in lab_sims.KINDS.items():
            row = ttk.Frame(box)
            row.pack(fill="x", padx=8, pady=2)
            ttk.Label(row, text=title, width=22).pack(side="left")
            ttk.Label(row, text="Port:").pack(side="left")
            var = tk.StringVar(value=str(port))
            ttk.Entry(row, textvariable=var, width=7).pack(side="left", padx=4)
            button = ttk.Button(row, text="Start", command=lambda k=kind: self.toggle_standin(k))
            button.pack(side="left", padx=6)
            ttk.Button(row, text="Add it as a connection", command=lambda k=kind: self.add_standin_connection(k)).pack(side="left", padx=2)
            label = ttk.Label(row, text="stopped")
            label.pack(side="left", padx=10)
            self.standin_rows[kind] = {"port": var, "button": button, "label": label}
        ttk.Label(box, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="They follow the scenario chosen above, not a Structured Text program. SIMULATION: a read that works here does not prove "
                       "a real PLC's settings (PUT/GET, optimized DB, rack/slot, Open settings). Serial links are not covered.").pack(anchor="w", padx=8, pady=(0, 4))

    def toggle_standin(self, kind):
        stand = self.standins.get(kind)
        if stand and stand.running():
            self.stop_standin(kind)
            return None
        title, cls, _ = lab_sims.KINDS[kind]
        row = self.standin_rows[kind]
        try:
            port = int(row["port"].get())
        except ValueError:
            self.say("The port must be a number.")
            return "bad port"
        stand = cls(port)
        stand.set_scenario(self.scenario_key())
        try:
            stand.start()
        except OSError as exc:
            self.say(f"Could not start the {title} stand-in on port {port}: {exc}. Try another port.")
            return "busy"
        self.standins[kind] = stand
        row["button"].configure(text="Stop")
        row["label"].configure(text=f"running on 127.0.0.1:{stand.port} (SIMULATION)", foreground=themes.colour("ok"))
        self.say(f"{title} stand-in running on 127.0.0.1:{stand.port}. Reads only; the values are simulated.")
        return None

    def stop_standin(self, kind):
        stand = self.standins.pop(kind, None)
        if stand:
            stand.stop()
        row = self.standin_rows[kind]
        row["button"].configure(text="Start")
        row["label"].configure(text="stopped", foreground=themes.colour("muted"))

    def add_standin_connection(self, kind):
        import protoprobe
        stand = self.standins.get(kind)
        try:
            port = stand.port if stand else int(self.standin_rows[kind]["port"].get())
        except ValueError:
            self.say("The port must be a number.")
            return ""
        protocol, plc_type, interface, tags = lab_sims.connection_spec(kind, port)
        base = f"lab_{kind}"
        name, n = base, 2
        while name in self.app.connections:
            name, n = f"{base}_{n}", n + 1
        self.app.connections[name] = protoprobe.Connection(name, protocol, interface, plc_type)
        self.app.connections[name].tags = tags
        self.app.screens["connections"].refresh()
        self.app.refresh_dashboard()
        self.say(f"Connection '{name}' added (127.0.0.1:{port}, {len(tags)} simulated tags). Start the stand-in, then Read a Value.")
        return name

    # ---- simulated PLC --------------------------------------------------------------------------------------------------------
    def toggle_sim(self):
        if self.sim and self.sim.running():
            self.stop_sim()
            return None
        try:
            port = int(self.sim_port.get())
        except ValueError:
            self.say("The port must be a number.")
            return "bad port"
        self.sim = lab.SimPLC(port)
        self.sim.set_scenario(self.scenario_key())
        try:
            self.sim.start()
        except OSError as exc:
            self.sim = None
            self.say(f"Could not start the simulated PLC on port {port}: {exc}")
            return "busy"
        self.sim_btn.configure(text="Stop simulated PLC")
        self.show_source()
        self.say(f"Simulated PLC running on 127.0.0.1:{self.sim.port}, unit 1. Reads only; the values are simulated.")
        return None

    def stop_sim(self):
        if self.sim:
            self.sim.use_program(None)
            self.sim.stop()
            self.sim = None
        self.sim_btn.configure(text="Start simulated PLC")
        self.sim_label.configure(text="stopped", foreground=themes.colour("muted"))

    def scenario_key(self):
        return next(k for k, (title, _) in lab.SCENARIOS.items() if title == self.scenario.get())

    def show_source(self):
        """The status line: where the simulated PLC listens and what drives its values."""
        source = "Structured Text program" if self.sim.program is not None else lab.SCENARIOS[self.sim.scenario][0]
        self.sim_label.configure(text=f"running on 127.0.0.1:{self.sim.port} (SIMULATION: {source})", foreground=themes.colour("ok"))

    def choose_scenario(self):
        key = self.scenario_key()
        self.scenario_note.configure(text=lab.SCENARIOS[key][1])
        for stand in self.standins.values():
            stand.set_scenario(key)
        if self.sim and self.sim.running():
            had_program = self.sim.program is not None
            self.sim.set_scenario(key)
            self.show_source()
            self.say(f"Simulated PLC: scenario '{lab.SCENARIOS[key][0]}'." + (" The Structured Text program was stopped." if had_program else ""))

    def open_mqtt_viewer(self):
        if self.mq_view is not None and self.mq_view.win.winfo_exists():
            self.mq_view.win.lift()
            return self.mq_view
        self.mq_view = lab_mqtt_view.MqttViewer(self, self.m_host.get(), self.m_port.get(), self.m_topic.get())
        return self.mq_view

    # ---- Structured Text --------------------------------------------------------------------------------------------------------
    def open_st(self):
        if self.st_win is not None and self.st_win.winfo_exists():
            self.st_win.lift()
            return self.st_win
        win = self.st_win = tk.Toplevel(self)
        win.title("Structured Text program (SIMULATION)")
        win.geometry(f"900x{min(720, win.winfo_screenheight() - 80)}")
        tk.Label(win, text="SIMULATION  -  runs inside ProtoProbe and drives the simulated PLC on 127.0.0.1 only. A small practice subset, not a real PLC.",
                 background=themes.colour("warn"), foreground="#000000", anchor="w", padx=10, pady=4).pack(fill="x")
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=6)
        ttk.Button(bar, text="Run", command=self.run_st).pack(side="left")
        ttk.Button(bar, text="Stop", command=self.stop_st).pack(side="left", padx=4)
        self.st_status = ttk.Label(win, text="stopped", wraplength=860, justify="left")
        self.st_status.pack(anchor="w", padx=10)
        ttk.Label(win, foreground=themes.colour("muted"), wraplength=860, justify="left",
                  text="name AT %MW0 : INT | REAL | BOOL; gives a holding register, %IW0 an input register. TON and CTU, IF / ELSIF / ELSE. No loops. Modbus clients can "
                       "only read; only the program changes the values. Stop holds the last values; Run starts again from the start values.").pack(anchor="w", padx=10)
        cols = ("name", "type", "register", "value")
        self.st_table = ttk.Treeview(win, columns=cols, show="headings", height=10)
        for c, w in zip(cols, (140, 60, 300, 260)):
            self.st_table.heading(c, text=c.title())
            self.st_table.column(c, width=w, anchor="w")
        self.st_table.pack(side="bottom", fill="x", padx=10, pady=8)
        self.st_text = tk.Text(win, font=("Consolas", 10), undo=True, wrap="none", height=10)
        self.st_text.pack(fill="both", expand=True, padx=10, pady=4)
        self.st_text.insert("1.0", self.st_source)
        self.st_text.edit_reset()
        win.protocol("WM_DELETE_WINDOW", self.close_st)
        self.refresh_st()
        self._st_after = win.after(500, self._tick_st)
        return win

    def close_st(self):
        """Closing the window keeps the text and leaves a running program running."""
        if self.st_win is not None and self.st_win.winfo_exists():
            self.st_source = self.st_text.get("1.0", "end-1c")
            self.st_win.after_cancel(self._st_after)
            self.st_win.destroy()
        self.st_win = None

    def run_st(self):
        """Compile the text and, when it is right, run it behind the simulated PLC (starting the PLC if needed). Returns an error text or None."""
        self.st_source = self.st_text.get("1.0", "end-1c")
        try:
            program = lab_st.compile_program(self.st_source)
        except lab_st.STError as exc:
            self.st_status.configure(text=f"Not started. {exc}", foreground=themes.colour("warn"))
            return str(exc)
        if not (self.sim and self.sim.running()):
            err = self.toggle_sim()
            if err:
                self.st_status.configure(text=f"Not started: the simulated PLC could not start ({err}). See the Test lab log.", foreground=themes.colour("warn"))
                return err
        runner = lab_st.Runner(program)
        self.sim.use_program(runner)
        runner.start()
        self.show_source()
        self.say("Structured Text program running (SIMULATION).")
        self.refresh_st()
        return None

    def stop_st(self):
        if self.sim and self.sim.program is not None:
            self.sim.program.stop()
            self.say("Structured Text program stopped; its last values stay. Choose a scenario to leave it.")
        self.refresh_st()

    def refresh_st(self):
        if self.st_win is None or not self.st_win.winfo_exists():
            return
        runner = self.sim.program if self.sim else None
        if runner is None:
            self.st_status.configure(text="stopped", foreground=themes.colour("muted"))
        elif runner.error:
            self.st_status.configure(text=f"STOPPED by an error. {runner.error}", foreground=themes.colour("warn"))
        elif runner.running():
            self.st_status.configure(text=f"running (SIMULATION), scan {runner.scans}", foreground=themes.colour("ok"))
        else:
            self.st_status.configure(text="stopped, last values held", foreground=themes.colour("muted"))
        rows = runner.table() if runner is not None else []
        if len(rows) != len(self.st_table.get_children()):
            self.st_table.delete(*self.st_table.get_children())
            for _ in rows:
                self.st_table.insert("", "end")
        for item, row in zip(self.st_table.get_children(), rows):
            self.st_table.item(item, values=row)

    def _tick_st(self):
        try:
            self.refresh_st()
            self._st_after = self.st_win.after(500, self._tick_st)
        except (tk.TclError, AttributeError):
            return

    def add_sim_connection(self):
        import protoprobe
        port = self.sim.port if self.sim and self.sim.running() else int(self.sim_port.get() or lab.SIM_PORT)
        program = self.sim.program if self.sim else None
        iface, tags = lab.sim_connection_spec(port, lab_st.tag_list(program.program) if program is not None else None)
        if not tags:
            self.say("The running program has no variable with an address (AT %MW... or %IW...), so there is nothing to read.")
            return ""
        name, n = "lab_sim", 2
        while name in self.app.connections:
            name, n = f"lab_sim_{n}", n + 1
        self.app.connections[name] = protoprobe.Connection(name, "modbus_tcp", iface, "Modbus_TCP")
        self.app.connections[name].tags = tags
        self.app.screens["connections"].refresh()
        self.app.refresh_dashboard()
        self.say(f"Connection '{name}' added (127.0.0.1:{port}, unit 1, {len(tags)} simulated tags). Start the simulated PLC, then Read a Value.")
        return name

    # ---- MQTT -----------------------------------------------------------------------------------------------------------------
    def mqtt(self, send):
        host, topic = self.m_host.get().strip(), self.m_topic.get().strip()
        try:
            port = int(self.m_port.get())
        except ValueError:
            self.say("The port must be a number.")
            return "bad port"
        publish = None
        if send:
            test_topic = lab.LAB_TOPIC_PREFIX + "test"
            ok, why = lab.can_publish(host, test_topic)
            if not ok:
                self.say(why)
                return why
            publish = (test_topic, "protoprobe lab test message (simulation)")
        if lab.is_loopback(host) and port == lab.MQTT_PORT and not lab.port_open("127.0.0.1", port) and not self.finder("mosquitto"):
            self.start_builtin_broker()                                  # nothing is listening and Mosquitto is not installed: use the built-in one
        self.say(f"Listening on {host}:{port}, topic {topic} for 8 seconds...")

        def work():
            self._q.put(lab.mqtt_probe(host, port, topic, 8.0, publish))
        threading.Thread(target=work, daemon=True).start()
        return None

    def _tick(self):
        try:
            while True:
                r = self._q.get_nowait()
                if "log" in r:
                    self.say(r["log"])
                    continue
                if "setup_done" in r:
                    self.setting_up.discard(r["setup_done"])
                    self.say(f"{r['setup_done']}: " + ("could not be set up. " + r["error"] if r["error"] else "set up. Press Start."))
                    continue
                if r["error"] and not r["connected"]:
                    self.say("MQTT: " + r["error"])
                else:
                    self.say(f"MQTT: connected; {'test message sent; ' if r['published'] else ''}{len(r['messages'])} message(s) heard.")
                    for t, p in r["messages"][:20]:
                        self.say(f"   {t}: {p}")
        except queue.Empty:
            pass
        except tk.TclError:
            return
        for name, t0 in list(self.pending_open.items()):             # open the page once, as soon as the program answers
            if lab.port_open("127.0.0.1", lab.TOOLS[name]["port"]):
                del self.pending_open[name]
                self.open_tool(name)
                self.say(f"{name}: ready, page opened.")
            elif time.time() - t0 > 120 or not self.procs.running(name):
                del self.pending_open[name]
                self.say(f"{name}: did not answer within 2 minutes. Look at its log: {os.path.join(self.base(), 'logs', name + '.log')}")
        try:
            self.refresh()
            self.after(1500, self._tick)
        except tk.TclError:
            return
