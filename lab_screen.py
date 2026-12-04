"""lab_screen.py -- the Test lab screen: practice and exploring on THIS laptop only (full Node-RED, a local MQTT broker, Grafana, a simulated PLC, an MQTT listener).
Everything here is SIMULATION and nothing in it reaches a real machine, gateway, broker or dashboard. The logic is in lab.py."""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import lab
import lab_broker
import lab_setup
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
        self.broker = None                                   # the built-in MQTT broker (used when Mosquitto is not installed)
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
                ttk.Button(row, text="Open window", command=lambda u=info["url"]: self.opener(u)).pack(side="left", padx=2)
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
        ttk.Label(sim, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Serves " + "; ".join(f"{n} ({'HR' if rt == 'holding' else 'IR'}{a}, {dt}: {d})" for n, rt, a, dt, d in lab.SIM_TAGS) +
                       ". Add it as a connection, read it, build a flow on the Node-RED flow tab, then press 'Copy lab flow' there and import it into the lab Node-RED.").pack(anchor="w", padx=8, pady=(0, 6))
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
        ttk.Label(mq, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Listening works against any broker you type (nothing is sent but the subscribe). The test message goes only to a broker on this laptop, on a topic starting with "
                       f"{lab.LAB_TOPIC_PREFIX}. No password or TLS here: for a real broker use the Output screen's MQTT settings.").pack(anchor="w", padx=8, pady=(0, 6))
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
        cmd, cwd, env = lab.prepare(name, self.base(), path, node)
        err = self.procs.start(name, cmd, cwd, env, os.path.join(self.base(), "logs", name + ".log"))
        self.say(f"{name}: " + (err or f"started ({' '.join(cmd[:1])}). It can take up to a minute to answer; its page opens by itself when it does."))
        if not err and lab.TOOLS[name]["url"]:
            self.pending_open[name] = time.time()
        self.refresh()
        return err or None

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
                   " - Node.js (about 30 MB) from nodejs.org, unless you already have it\n - Node-RED (about 100 MB) from the npm registry\n\nIt needs the internet and takes a few minutes. Continue?",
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
        self.procs.stop_all()
        if self.broker is not None:
            self.broker.stop()
            self.broker = None
        self.stop_sim()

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
        try:
            self.sim.start()
        except OSError as exc:
            self.sim = None
            self.say(f"Could not start the simulated PLC on port {port}: {exc}")
            return "busy"
        self.sim_btn.configure(text="Stop simulated PLC")
        self.sim_label.configure(text=f"running on 127.0.0.1:{self.sim.port} (SIMULATION)", foreground=themes.colour("ok"))
        self.say(f"Simulated PLC running on 127.0.0.1:{self.sim.port}, unit 1. Reads only; the values are simulated.")
        return None

    def stop_sim(self):
        if self.sim:
            self.sim.stop()
            self.sim = None
        self.sim_btn.configure(text="Start simulated PLC")
        self.sim_label.configure(text="stopped", foreground=themes.colour("muted"))

    def add_sim_connection(self):
        import protoprobe
        port = self.sim.port if self.sim and self.sim.running() else int(self.sim_port.get() or lab.SIM_PORT)
        iface, tags = lab.sim_connection_spec(port)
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
                self.opener(lab.TOOLS[name]["url"])
                self.say(f"{name}: ready, page opened.")
            elif time.time() - t0 > 120 or not self.procs.running(name):
                del self.pending_open[name]
                self.say(f"{name}: did not answer within 2 minutes. Look at its log: {os.path.join(self.base(), 'logs', name + '.log')}")
        try:
            self.refresh()
            self.after(1500, self._tick)
        except tk.TclError:
            return
