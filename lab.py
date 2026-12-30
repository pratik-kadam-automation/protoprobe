"""lab.py -- the Test lab: tools that run on THIS laptop only, for practice and for exploring Node-RED, dashboards and Grafana without touching a real machine, gateway,
broker or dashboard. Pure Python (no screens): lab_screen.py draws it.

What is here: finding and starting local Node-RED (full palette), Mosquitto and Grafana when they are installed (ProtoProbe never installs anything); a simulated PLC (a Modbus
TCP server on 127.0.0.1 that only answers reads, with time-based scenarios or a Structured Text program from lab_st.py behind its registers); a "lab copy" of a Node-RED flow that cannot reach a real PLC or broker; and an MQTT listen / test-publish helper.

Rules (the owner's "no dummy values" rule): everything here is SIMULATION. The simulated values are never real. A lab copy of a flow is pointed at loopback only and is
checked again before it is offered. A test message is published only to a broker on this laptop and only on a `protoprobe-lab/` topic; against any other broker the helper
only LISTENS. Client IDs are random `protoprobe-lab-...` and never a production ID (ADR-010). Nothing is installed, nothing is written to a PLC.

NOT tried here: starting real Node-RED / Mosquitto / Grafana on Windows (none is installed in the build environment; the process handling is tested with a stand-in program)."""
import copy
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid

LOOPBACK = ("127.0.0.1", "localhost", "::1")
LAB_TOPIC_PREFIX = "protoprobe-lab/"
MQTT_PORT = 1883
NODE_RED_PORT = 1880
GRAFANA_PORT = 3000
SIM_PORT = 1502

TOOLS = {
    "nodered": {"title": "Node-RED (full, on this laptop)", "port": NODE_RED_PORT, "url": f"http://127.0.0.1:{NODE_RED_PORT}",
                "hint": "Install Node.js, then in a command window:  npm install -g --unsafe-perm node-red   (nothing here is installed for you)."},
    "mosquitto": {"title": "Mosquitto (MQTT broker on this laptop)", "port": MQTT_PORT, "url": "",
                  "hint": "Install Mosquitto from mosquitto.org (Windows installer). ProtoProbe starts it bound to this laptop only."},
    "grafana": {"title": "Grafana (dashboards on this laptop)", "port": GRAFANA_PORT, "url": f"http://127.0.0.1:{GRAFANA_PORT}",
                "hint": "Install Grafana OSS from grafana.com (Windows installer). To chart MQTT data you also need a data source plugin or Node-RED in between."},
}


def is_loopback(host):
    return str(host or "").strip().lower() in LOOPBACK


def lab_dir(workspace_file):
    return os.path.join(os.path.dirname(workspace_file) or ".", "lab")


# ---- finding the tools --------------------------------------------------------------------------------------------------------

def find_tool(name, which=shutil.which, exists=os.path.exists, env=None, platform=None):
    """The program's path, or "" when it is not installed. Looks on PATH and in the usual Windows folders."""
    env = os.environ if env is None else env
    windows = (platform or sys.platform).startswith("win")
    exe = {"nodered": "node-red", "mosquitto": "mosquitto", "grafana": "grafana-server", "node": "node"}[name]
    p = which(exe) or (which("grafana") if name == "grafana" else None)
    if p:
        return p
    if windows:
        pf, pf86, appdata = env.get("ProgramFiles", r"C:\Program Files"), env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), env.get("APPDATA", "")
        guess = {"nodered": [os.path.join(appdata, "npm", "node-red.cmd")],
                 "mosquitto": [os.path.join(pf, "mosquitto", "mosquitto.exe"), os.path.join(pf86, "mosquitto", "mosquitto.exe")],
                 "grafana": [os.path.join(pf, "GrafanaLabs", "grafana", "bin", "grafana-server.exe"), os.path.join(pf, "GrafanaLabs", "grafana", "bin", "grafana.exe")],
                 "node": [os.path.join(pf, "nodejs", "node.exe")]}[name]
        for g in guess:
            if g and exists(g):
                return g
    return ""


def status_of(name, finder=find_tool, port_check=None):
    """-> {path, installed, port_open}: the port being open means something (maybe started outside ProtoProbe) already answers there."""
    path = finder(name)
    port_check = port_check or port_open
    return {"path": path, "installed": bool(path), "port_open": port_check("127.0.0.1", TOOLS[name]["port"])}


def port_open(host, port, timeout=0.4):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


# ---- starting and stopping ----------------------------------------------------------------------------------------------------

def node_red_settings(port=NODE_RED_PORT):
    """settings.js for a lab Node-RED: only this laptop can reach the editor, flows are kept in the lab folder, nothing is shared."""
    return ('module.exports = {\n    uiPort: %d,\n    uiHost: "127.0.0.1",\n    flowFile: "lab-flows.json",\n    credentialSecret: false,\n'
            '    functionGlobalContext: {},\n    logging: { console: { level: "info", metrics: false, audit: false } }\n};\n' % int(port))


MOSQUITTO_CONF = "listener %d 127.0.0.1\nallow_anonymous true\npersistence false\n"


def prepare(name, base, tool_path, node_path=None):
    """Write the files a tool needs inside the lab folder and return (command list, working dir, extra environment).
    A Node-RED that ProtoProbe set up itself is red.js (tool_path) started by the node program node_path."""
    root = os.path.join(base, name)
    os.makedirs(root, exist_ok=True)
    if name == "nodered":
        settings = os.path.join(root, "settings.js")
        with open(settings, "w", encoding="utf-8") as f:
            f.write(node_red_settings())
        head = [node_path or "node", tool_path] if str(tool_path).endswith(".js") else [tool_path]
        return head + ["-s", settings, "-u", root], root, {}
    if name == "mosquitto":
        conf = os.path.join(root, "mosquitto.conf")
        with open(conf, "w", encoding="utf-8") as f:
            f.write(MOSQUITTO_CONF % MQTT_PORT)
        return [tool_path, "-c", conf], root, {}
    if name == "grafana":
        home = os.path.dirname(os.path.dirname(tool_path))            # ...\grafana\bin\grafana-server.exe -> ...\grafana
        data = os.path.join(root, "data")
        os.makedirs(data, exist_ok=True)
        env = {"GF_SERVER_HTTP_ADDR": "127.0.0.1", "GF_SERVER_HTTP_PORT": str(GRAFANA_PORT), "GF_PATHS_DATA": data, "GF_PATHS_LOGS": os.path.join(root, "log"),
               "GF_ANALYTICS_REPORTING_ENABLED": "false", "GF_ANALYTICS_CHECK_FOR_UPDATES": "false"}
        return [tool_path, "--homepath", home], home, env
    raise ValueError("unknown tool")


class Processes:
    """The programs ProtoProbe started (never one it did not start). popen is a parameter so tests start a stand-in program."""
    def __init__(self, popen=subprocess.Popen, hidden_kwargs=None, kill_tree=None):
        self.popen, self.hidden = popen, hidden_kwargs or {}
        self.kill_tree = kill_tree or self._kill_tree
        self.procs, self.logs = {}, {}

    def start(self, name, cmd, cwd, extra_env=None, log_path=None):
        if self.running(name):
            return "already running"
        os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True) if log_path else None
        out = open(log_path, "ab") if log_path else subprocess.DEVNULL
        if log_path:
            self.logs[name] = out
        env = dict(os.environ)
        env.update(extra_env or {})
        try:
            self.procs[name] = self.popen(cmd, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **self.hidden)
        except OSError as exc:
            return f"could not start it: {exc}"
        return ""

    def running(self, name):
        p = self.procs.get(name)
        return bool(p) and p.poll() is None

    def stop(self, name):
        f = self.logs.pop(name, None)
        if f:
            try:
                f.close()
            except OSError:
                pass
        p = self.procs.pop(name, None)
        if p is None or p.poll() is not None:
            return
        if sys.platform.startswith("win"):
            self.kill_tree(p.pid)                  # node-red is started through a .cmd: terminate() would end only the wrapper and leave node.exe holding the port
        else:
            p.terminate()
        try:
            p.wait(timeout=5)
        except Exception:
            p.kill()

    def _kill_tree(self, pid):
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, **self.hidden)
        except (OSError, subprocess.SubprocessError):
            pass

    def stop_all(self):
        for n in list(self.procs):
            self.stop(n)


def log_tail(path, lines=12):
    try:
        with open(path, "rb") as f:
            return b"\n".join(f.read()[-4000:].splitlines()[-lines:]).decode("utf-8", "replace")
    except OSError:
        return ""


# ---- the simulated PLC --------------------------------------------------------------------------------------------------------

# name, register type, 0-based address, data type, what it does. Values are SIMULATION: computed from the clock, never real.
SIM_TAGS = [
    ("Sim_Speed", "holding", 0, "uint16", "ramps 0..1000 and back every 60 s"),
    ("Sim_Temp", "holding", 1, "int16", "sine wave around 50, plus/minus 20, period 90 s"),
    ("Sim_PartCount", "holding", 2, "uint32", "counts up by 1 every 2 s (two registers, high word first)"),
    ("Sim_Flow", "holding", 4, "float32_le", "slow sine, 0..10 (two registers, low word first)"),
    ("Sim_Running", "input", 0, "uint16", "1 for 40 s, 0 for 20 s"),
]


def sim_registers(now, t0=0.0):
    """-> ({holding address: word}, {input address: word}) at time `now`: pure, so tests can check exact values."""
    t = now - t0
    ph = t % 60
    speed = int(round(1000 * (ph / 30 if ph < 30 else (60 - ph) / 30)))
    temp = int(round(50 + 20 * math.sin(2 * math.pi * t / 90)))
    count = int(t // 2) & 0xFFFFFFFF
    flow = 5 + 5 * math.sin(2 * math.pi * t / 120)
    fb = struct.pack(">f", flow)                                       # big-endian bytes AB CD
    hi, lo = struct.unpack(">HH", fb)
    holding = {0: speed, 1: temp & 0xFFFF, 2: (count >> 16) & 0xFFFF, 3: count & 0xFFFF, 4: lo, 5: hi}     # float32_le: low word first
    inp = {0: 1 if (t % 60) < 40 else 0}
    return holding, inp


# Scenarios: the same register layout as SIM_TAGS in every one, only the behaviour over time differs. name -> (title, what the registers do)
SCENARIOS = {
    "basic": ("Basic signals", "; ".join(f"{n}: {d}" for n, _, _, _, d in SIM_TAGS)),
    "furnace": ("Furnace heat cycles", "90 s cycle: 10 s idle, 40 s heating to 1450, 20 s hold, 20 s cooling. Sim_Speed is the power in kW, Sim_PartCount counts finished "
                                       "heats, Sim_Flow is cooling water, Sim_Running is 1 while heating or holding."),
    "counter_reset": ("Counter that resets", "Sim_PartCount counts up once a second and goes back to 0 every 30 s. The other registers as in Basic signals."),
    "line_stops": ("Line speed with stops", "60 s cycle: 45 s running (Sim_Speed climbs to 600), 15 s stopped (Sim_Speed and Sim_Flow 0). Sim_PartCount only counts while running."),
    "offline": ("PLC goes offline", "Basic signals for 40 s, then 20 s with no answer at all (a client sees timeouts)."),
}


def _layout(speed, temp, count, flow, running):
    """The one register layout: -> ({holding address: word}, {input address: word})."""
    count = int(count) & 0xFFFFFFFF
    hi, lo = struct.unpack(">HH", struct.pack(">f", flow))
    return ({0: int(speed) & 0xFFFF, 1: int(temp) & 0xFFFF, 2: (count >> 16) & 0xFFFF, 3: count & 0xFFFF, 4: lo, 5: hi},     # float32_le: low word first
            {0: 1 if running else 0})


def scenario_registers(name, t):
    """The registers of scenario `name`, `t` seconds after it was chosen. Pure, so tests can check exact values."""
    if name in ("basic", "offline"):
        return sim_registers(t)
    if name == "counter_reset":
        holding, inp = sim_registers(t)
        holding[2], holding[3] = 0, int(t % 30)
        return holding, inp
    if name == "furnace":
        ph = t % 90
        if ph < 10:
            power, temp = 20, 40
        elif ph < 50:
            power, temp = 900, 40 + 1410 * (ph - 10) / 40
        elif ph < 70:
            power, temp = 400, 1450
        else:
            power, temp = 0, 1450 - 1410 * (ph - 70) / 20
        return _layout(power, round(temp), (t + 20) // 90, 8.0 if temp > 500 else 2.0, 10 <= ph < 70)
    if name == "line_stops":
        ph = t % 60
        running = ph < 45
        run_seconds = (t // 60) * 45 + min(ph, 45)
        return _layout(min(600, 120 * ph) if running else 0, 55 if running else 45, run_seconds // 2, 6.0 if running else 0.0, running)
    raise ValueError(f"unknown scenario {name!r}")


def scenario_online(name, t):
    """False while the scenario's PLC is silent."""
    return name != "offline" or (t % 60) < 40


class SimPLC:
    """A Modbus TCP server on 127.0.0.1 for practice. It ONLY answers reads (function 3 and 4); anything else gets the 'illegal function' exception. Every answer is a
    simulated value."""
    def __init__(self, port=SIM_PORT, unit=1, clock=time.time):
        self.port, self.unit, self.clock = port, unit, clock
        self.t0 = clock()
        self.srv = None
        self.stop_flag = False
        self.thread = None
        self.requests = 0
        self.scenario = "basic"
        self.program = None                                               # a lab_st.Runner: while set, its variables are the registers

    def start(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", self.port))                        # this laptop only
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self.stop_flag = False
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()
        return self.port

    def stop(self):
        self.stop_flag = True
        try:
            if self.srv:
                self.srv.close()
        except OSError:
            pass
        if self.thread:
            self.thread.join(2)
        self.srv = None

    def running(self):
        return self.srv is not None and not self.stop_flag

    def _accept(self):
        while not self.stop_flag:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def set_scenario(self, name):
        """Switch to a time-based scenario (from its start). Ends a program that was running."""
        if name not in SCENARIOS:
            raise ValueError(f"unknown scenario {name!r}")
        self.use_program(None)
        self.scenario, self.t0 = name, self.clock()

    def use_program(self, runner):
        """Serve a program's variables instead of the scenario (None: back to the scenario). Clients can still only read."""
        old, self.program = self.program, runner
        if old is not None and old is not runner:
            old.stop()

    def answer(self, frame):
        """One MBAP request -> the reply bytes (or None to stay silent: another unit, or a scenario that is offline)."""
        tid, _pid, _ln, unit, fn = struct.unpack(">HHHBB", frame[:8])
        if unit != self.unit:
            return None
        program, t = self.program, self.clock() - self.t0
        if program is None and not scenario_online(self.scenario, t):
            return None
        if fn not in (3, 4):
            return struct.pack(">HHHBBB", tid, 0, 3, unit, fn | 0x80, 1)
        start, count = struct.unpack(">HH", frame[8:12])
        if count < 1 or count > 125:
            return struct.pack(">HHHBBB", tid, 0, 3, unit, fn | 0x80, 3)
        holding, inp = program.registers() if program is not None else scenario_registers(self.scenario, t)
        table = holding if fn == 3 else inp
        words = [table.get(start + i, 0) for i in range(count)]
        pdu = bytes((fn, count * 2)) + b"".join(struct.pack(">H", w) for w in words)
        return struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu

    def _serve(self, c):
        c.settimeout(30)
        buf = b""
        try:
            while not self.stop_flag:
                chunk = c.recv(256)
                if not chunk:
                    return
                buf += chunk
                while len(buf) >= 12:
                    length = struct.unpack(">H", buf[4:6])[0]
                    total = 6 + length
                    if len(buf) < total:
                        break
                    frame, buf = buf[:total], buf[total:]
                    self.requests += 1
                    rep = self.answer(frame)
                    if rep:
                        c.sendall(rep)
        except (OSError, struct.error):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass


def sim_connection_spec(port=SIM_PORT, sim_tags=None):
    """(interface dict, tags) for a ProtoProbe Modbus TCP connection to the simulated PLC. sim_tags: like SIM_TAGS (a program's variables), default SIM_TAGS."""
    tags = [{"name": n, "address": int(a), "register_type": rt, "data_type": dt, "multiplier": 1.0, "offset": 0.0, "mqtt_key": n}
            for n, rt, a, dt, _ in (SIM_TAGS if sim_tags is None else sim_tags)]
    return {"ip": "127.0.0.1", "port": port, "unit_id": 1}, tags


# ---- a lab copy of a Node-RED flow --------------------------------------------------------------------------------------------

class NotLocal(ValueError):
    pass


def assert_local(flow):
    """Raises NotLocal in words when any node would reach something other than this laptop. The last check before a lab flow is offered."""
    for n in flow:
        if not isinstance(n, dict):
            continue
        t = n.get("type")
        if t == "tcp request" and not is_loopback(n.get("server")):
            raise NotLocal(f"the lab flow would connect to {n.get('server')!r}, not this laptop")
        if t == "mqtt-broker" and not is_loopback(n.get("broker")):
            raise NotLocal(f"the lab flow would connect to the MQTT broker {n.get('broker')!r}, not this laptop")
        if t in ("tcp out", "udp out", "http request", "websocket out", "s7 out", "s7 control", "exec", "sms send"):
            raise NotLocal(f"the lab flow contains a '{t}' node, which can reach outside this laptop")
    return True


def lab_copy(flow, sim_port=SIM_PORT, mqtt_port=MQTT_PORT):
    """A copy of a generated flow that talks to the simulated PLC and the local broker only: PLC server -> 127.0.0.1:<sim_port>, broker -> 127.0.0.1:<mqtt_port> without TLS,
    a random lab client id, the tab renamed [LAB - SIMULATION]. The original is not changed. Raises NotLocal if the result would still reach outside."""
    out = copy.deepcopy(flow)
    tls_ids = set()
    for n in out:
        if not isinstance(n, dict):
            continue
        t = n.get("type")
        if t == "tab":
            n["label"] = "[LAB - SIMULATION] " + str(n.get("label", ""))
            n["info"] = "SIMULATION on this laptop only: simulated PLC, local broker. " + str(n.get("info", ""))
        elif t == "tcp request":
            n["server"], n["port"] = "127.0.0.1", str(sim_port)
        elif t == "mqtt-broker":
            if n.get("tls"):
                tls_ids.add(n["tls"])
            n.update({"broker": "127.0.0.1", "port": str(mqtt_port), "usetls": False, "tls": "", "clientid": "protoprobe-lab-" + uuid.uuid4().hex[:8], "name": "LOCAL lab broker (simulation)"})
        elif t == "mqtt out":
            n["name"] = "local lab broker"
    out = [n for n in out if not (isinstance(n, dict) and n.get("type") == "tls-config" and n.get("id") in tls_ids)]
    assert_local(out)
    return out


# ---- MQTT listen / test publish ------------------------------------------------------------------------------------------------

def can_publish(host, topic):
    """(ok, why). A test message goes only to a broker on this laptop and only on a protoprobe-lab/ topic."""
    if not is_loopback(host):
        return False, "A test message is only published to a broker on this laptop. Against any other broker this tool only listens."
    if not str(topic or "").startswith(LAB_TOPIC_PREFIX) or any(c in str(topic) for c in "#+"):
        return False, f"A test message needs a topic that starts with {LAB_TOPIC_PREFIX} and has no # or + in it."
    return True, ""


def mqtt_probe(host, port, topic, seconds=5.0, publish=None, client_factory=None, max_messages=200):
    """Connect with a random lab client id, subscribe to `topic`, collect messages for `seconds`, optionally publish one test message first (guarded by can_publish).
    -> {connected, error, messages: [(topic, text)], published: bool}. Never raises."""
    res = {"connected": False, "error": "", "messages": [], "published": False}
    if publish is not None:
        ok, why = can_publish(host, publish[0])
        if not ok:
            res["error"] = why
            return res
    try:
        if client_factory is None:
            import paho.mqtt.client as mqtt
            cid = "protoprobe-lab-" + uuid.uuid4().hex[:8]
            api = getattr(mqtt, "CallbackAPIVersion", None)
            client = mqtt.Client(api.VERSION2, client_id=cid) if api else mqtt.Client(client_id=cid)
        else:
            client = client_factory()
        got = threading.Event()

        def on_connect(c, u, flags, rc, *a):
            if getattr(rc, "value", rc) == 0:
                res["connected"] = True
                c.subscribe(topic)
            else:
                res["error"] = f"the broker refused the connection ({rc})"
            got.set()

        def on_message(c, u, msg):
            if len(res["messages"]) < max_messages:
                res["messages"].append((msg.topic, bytes(msg.payload)[:300].decode("utf-8", "replace")))

        client.on_connect, client.on_message = on_connect, on_message
        client.connect(host, int(port), 30)
        client.loop_start()
        got.wait(5)
        if res["connected"] and publish is not None:
            time.sleep(0.3)
            client.publish(publish[0], publish[1], qos=0)
            res["published"] = True
        time.sleep(max(0.0, float(seconds)))
        client.loop_stop()
        client.disconnect()
        if not res["connected"] and not res["error"]:
            res["error"] = "no answer from the broker (is it running, and is the port right?)"
    except Exception as exc:
        res["error"] = f"could not connect: {exc}"
    return res


# ---- showing a lab page in its own window ----------------------------------------------------------------------------------------

def app_window_command(url, platform=None, exists=os.path.exists, env=None):
    """The command that opens `url` in a plain app window (no tabs, no address bar) using Edge or Chrome, which are already on the PC, or None.
    The Node-RED editor needs a full browser engine, which Tk does not have, so this is the nearest thing to 'inside ProtoProbe' with no extra install."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    if not platform.startswith("win"):
        return None
    roots = [env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), env.get("ProgramFiles", r"C:\Program Files"), env.get("LOCALAPPDATA", "")]
    for rel in (os.path.join("Microsoft", "Edge", "Application", "msedge.exe"), os.path.join("Google", "Chrome", "Application", "chrome.exe")):
        for root in roots:
            exe = os.path.join(root, rel) if root else ""
            if exe and exists(exe):
                return [exe, "--app=" + url, "--window-size=1280,860"]
    return None


def open_page(url, popen=subprocess.Popen, opener=None, **kw):
    """Open `url` in an app window if Edge / Chrome is found, else in the default browser. Returns 'app' or 'browser'."""
    cmd = app_window_command(url, **kw)
    if cmd:
        try:
            popen(cmd)
            return "app"
        except OSError:
            pass
    if opener is None:
        import webbrowser
        opener = webbrowser.open
    opener(url)
    return "browser"
