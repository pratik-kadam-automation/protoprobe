"""ask.py -- answers a typed question from written answers (TOPICS below, comm_faults.TOPICS), error codes (comm_faults.CODES), the PLC guide and the troubleshooting list. No AI, no network.

A wrong answer is worse than none: a question is answered only when its own key words name a topic; otherwise the topics are listed. Typing mistakes are allowed for."""
import difflib
import re

import comm_faults
import help_content
import plc_guide
import quick_calc
import where

# (title, key words: the ones that name the topic / the ones that support it, answer lines, screen)
TOPICS = (
    ("Connect a PLC", "connect connection add link setup plc", "start begin new first controller machine",
     ["1. Cable: laptop and PLC on the same switch, link light on.", "2. Laptop IP: first three numbers like the PLC's, the last one different. Mask 255.255.255.0.",
      "3. Connections > Add: choose the PLC type and type its IP. Press Test connection.", "4. Read a Value on one address you can compare with the HMI.",
      "Type the PLC name for its own settings, for example: S7-1200, FX5U, Q series."], "connections"),
    ("PUT/GET on a Siemens PLC", "put get putget", "siemens s7 1200 1500 tia access permit permission enable allow where",
     ["It is in TIA Portal, in the PLC's own project. ProtoProbe cannot switch it on.", "1. Device configuration > click the CPU > Properties.", "2. Protection & Security > Connection mechanisms.",
      "3. Tick 'Permit access with PUT/GET communication from remote partner'.", "4. Compile and download the hardware configuration. This can stop the machine: the machine owner decides."], "connections"),
    ("Optimized block access", "optimized optimised optimize", "block db data access siemens s7 tia where off untick attribute find",
     ["It is in TIA Portal, on each data block (DB). Only S7-1200 and S7-1500 have it.", "1. Project tree > Program blocks > right-click the DB > Properties.", "2. Attributes > untick 'Optimized block access'.",
      "3. Compile and download the block. The values in it can go back to their start values: ask the machine owner first.", "With it ticked the DB cannot be read. I, Q and M still can."], "connections"),
    ("Siemens does not connect", "siemens s7 tia simatic", "connect connection answer help fail why problem timeout not read plc port",
     ["1. Ping the PLC: type  ping IP  here. No answer: cable, or the laptop is in another network.", "2. Port 102 must be open: Network tools > Ports.",
      "3. Rack and slot: S7-1200 / 1500 = 0 and 1. S7-300 = 0 and 2. S7-400 as in its hardware configuration.", "4. It connects but nothing reads: PUT/GET is off, or the DB is optimized.",
      "Ask: where is PUT/GET   or   where is optimized block"], "connections"),
    ("Rack and slot", "rack slot", "siemens s7 number", ["S7-1200 and S7-1500: rack 0, slot 1.", "S7-300: rack 0, slot 2.", "S7-400: as in the hardware configuration."], "connections"),
    ("Mitsubishi does not connect", "mitsubishi melsec slmp mc gx open settings", "connect connection answer help fail why problem port fx5u q series not",
     ["FX5U, in GX Works3: Module Parameter > Ethernet Port > External Device Configuration > add SLMP Connection Module. Note TCP or UDP and the port.",
      "Q series, in GX Works2: PLC Parameter > Built-in Ethernet Port Setting > Open Setting > MC Protocol. The port may be shown in hex: 1388 = 5000.",
      "Both: binary code. Write to the PLC, then power it off and on (the machine owner decides).", "ProtoProbe must use the same port and the same TCP or UDP. To find them, type:  probe IP"], "connections"),
    ("No answer from a PLC", "timeout offline unreachable answer ping refused", "connect connection fail plc why problem not help",
     ["Check in this order:", "1. Link light on at both ends?", "2. Does it answer a ping? Type  ping IP", "3. Is the laptop in the same network? First three numbers the same.", "4. Is the port right and open? Network tools > Ports.",
      "5. Is reading allowed in the PLC? Siemens: PUT/GET. Mitsubishi: Open settings.", "Another program may also be using the PLC's last free connection."], "network"),
    ("I don't know the PLC's IP", "ip find unknown search scan", "address plc know which device network forgot where",
     ["1. Network tools > Devices: choose your network adapter, press Scan.", "2. If nothing is found, the laptop is in another network: look at the PLC's label, its display, the HMI or the drawing for its IP.",
      "3. Give the laptop an address in that network and scan again.", "Port 102 open = Siemens. Port 502 open = Modbus."], "network"),
    ("Set the laptop's IP", "laptop pc adapter subnet mask static", "ip address set change my network windows",
     ["Windows > Network settings > the Ethernet adapter > Edit IP: Manual, IPv4.", "IP: the PLC's first three numbers, and a last number nobody uses. Mask 255.255.255.0. Gateway empty.",
      "Change it back to Automatic (DHCP) afterwards."], "network"),
    ("Modbus over RS485", "modbus rtu rs485 serial com baud parity unit slave meter mfm", "connect read wire setting port energy how",
     ["1. Wire A to A and B to B. Nothing read: swap them once.", "2. Speed, parity and station number must equal the device's own menu. Often 9600, 8, N, 1.",
      "3. Modbus test, choose Modbus RTU (serial) > choose the COM port > Read once. Scan serial tries the usual settings.", "4. An answer 'illegal address' means the link works: only the register number is wrong."], "modbus_test"),
    ("Wrong or strange number", "wrong strange float byte order huge big small", "scale value number read shows real 32 bit swapped not same hmi",
     ["Compare with the HMI at the same moment.", "1. Ten or a hundred times too big: set a scale of 0.1 or 0.01 on the tag.", "2. A huge or tiny number: wrong type or word order. Try float32 and the other order (CDAB / ABCD).",
      "3. Still wrong: the address may be one off. Find by value searches the right one."], "live_values"),
    ("Read values", "read value live watch monitor", "how show see tag start polling",
     ["Once: Connections > Read a Value.", "All the time: Live values > Start All.", "Typed here:  read NAME", "Into a file:  log NAME 600 5 file.csv"], "live_values"),
    ("Find or add tags", "tag tags scan import", "find add list address excel csv label unknown how get",
     ["From a list: Connections > Import tags from file (GX Works, TIA or Excel / CSV).", "From the PLC backup or drawings: Files and logs > Project files.",
      "Nothing at all: Connections > Scan for Live Tags, change something on the machine, and see what moved."], "connections"),
    ("Read drawings or a PLC program", "drawing drawings pdf picture scan ocr program project backup symbols", "read file where how signal tag logic",
     ["Files and logs > Project files > Choose folder, pick the files, Read selected files.", "For scanned pages tick Read scans. Handwriting is not read, and a small number can be wrong: check it on the drawing."], "project_files"),
    ("Write a value to the PLC", "write writing control force change", "value plc set can output",
     ["ProtoProbe cannot write to a PLC. It only reads, on purpose.", "Changes are made in the PLC's own software by the machine owner."], ""),
    ("Look at old logs", "log logs history chart graph zoom scatter csv json", "old raw open see draw gateway furnace analyse",
     ["Files and logs > Log lab > Open logs.", "Hover reads the values, the wheel zooms, two clicks compare two moments.", "To make a log:  log NAME 600 5 file.csv"], "log_lab"),
    ("Commission a machine", "commission commissioning prove hmi", "start machine new step how tag ai check",
     ["Commission machine, five steps: questions, readings, review, message, deploy.", "A tag counts as confirmed only after two readings that match the HMI.", "Practice mode shows it all without a PLC."], "commission"),
    ("Send to the gateway", "gateway m300 pusr deploy nodered red flow", "send set setup export import how node use",
     ["1. Prove the tags first: Commission machine, steps 1 to 3.", "2. Step 5 Deploy: gateway screens only, or a Node-RED file.", "3. Help > Gateway setup guide shows each field of the M300."], "commission"),
    ("MQTT", "mqtt broker topic publish subscribe mosquitto", "practice practise test send message connect connection watch see viewer open",
     ["Practise here: Test lab > Start the broker, then MQTT check. Type  open test lab", "Watch any broker: Test lab > MQTT viewer.",
      "Send PLC values from this laptop: Tools > Publish from this laptop: broker, port, topic. Type  open publish",
      "A gateway sends by itself: its broker is set in its own Node-RED."], "lab"),
    ("Dashboard or VPN", "dashboard vpn cloud upload server", "send connect not reach open visit",
     ["The dashboard opens only with the VPN connected.", "Visit files are kept on this PC and sent later by themselves.", "Test the link: type  ping  and the dashboard's IP."], "guided"),
    ("OPC UA", "opc opcua scada", "connect read endpoint login server not",
     ["1. OPC UA test: type opc.tcp://IP:4840 and press Find endpoints.", "2. Choose the security, type a login if it asks, Connect.", "3. Refused: someone must trust ProtoProbe's certificate on that server."], "opcua_test"),
    ("See the network traffic", "capture wireshark packet traffic", "network see what happen record",
     ["1. Start ProtoProbe with Run as administrator.", "2. Network tools > Capture traffic: Start, do the read, Stop.", "It says in words where the link stops. Report a problem can add those findings without addresses."], "network"),
    ("Which chart", "chart plot draw graph visual visualise trend", "which what best suggest suggestion make type show signal value count temperature power compare furnace",
     ["Temperature, pressure, level, power: a line over time.", "Running / stopped, alarms: a step line under it, to see what caused a change.", "Part count, kWh: a step line that only goes up; a drop is a reset. Chart the difference per hour to see the speed.",
      "Does one value follow another (kWh and temperature): Scatter.", "Before and after a moment: click two points; the change of every signal is shown.",
      "Make it: Files and logs > Log lab > Open logs > Auto draw, or pick up to a few signals."], "log_lab"),
    ("Scaling formula", "scale scaling formula multiplier offset 20ma ma analog 27648", "raw value convert calculate make engineering unit",
     ["value = raw x multiplier + offset", "multiplier = (high - low) / (raw high - raw low).  offset = low - raw low x multiplier", "Siemens analog input: raw 0 to 27648 is the full range of the card.",
      "Let me work it out, type for example:  0-27648 to 0-10 bar value 13824"], "connections"),
    ("Power and energy formula", "power energy kw kwh kva ampere amp volt formula", "calculate three phase consumption average meter how",
     ["Three phase: kW = 1.732 x V x A x power factor / 1000", "Energy of a period: kWh = last reading - first reading", "Average power: kW = kWh / hours", "Type the sum and I work it out:  1.732*415*20*0.8/1000"], ""),
    ("Counter formula", "counter count reset rollover delta rate formula", "calculate per hour shift production part speed how",
     ["Made in a period = last - first.", "After a reset (new is smaller than old): add the new value.", "16-bit counter that rolls over: add 65536 when it falls.", "Per hour = difference x 3600 / seconds between the readings."], "log_lab"),
    ("Limits (sigma) formula", "sigma limit limits deviation average outlier anomaly formula", "alarm normal calculate control how",
     ["Average = sum / number of readings.", "Normal range = average - 3 x standard deviation to average + 3 x standard deviation.", "Use readings from ONE running condition only: stops and start-ups make the range too wide.",
      "A slow furnace curve is not one condition: compare with the same moment of earlier batches."], "log_lab"),
    ("32-bit value from two registers", "word words register registers dint combine 32 formula", "two high low value calculate bit float",
     ["value = high word x 65536 + low word. If it is wrong, swap the two words.", "Below zero (signed): subtract 4294967296 when the value is 2147483648 or more.", "A float cannot be made like this: choose float32 on the tag, then try the other order."], "modbus_test"),
    ("Compare with the logbook", "logbook heat book operator register", "compare match check difference signal running oee machine live log which",
     ["Files and logs > Log lab > Logbook / OEE.", "1. Open the log of that day, or press Use live values.", "2. Type, paste or open the logbook: on time, off time, then any numbers. Set the date of the first row.",
      "3. Compare. The signals that tell the same story come first; Next difference shows where they do not agree.", "4. Choose Running, Count and Reject for the OEE figures. The match is a measurement: you decide."], "log_lab"),
    ("OEE", "oee availability performance quality", "calculate formula tag need signal count how",
     ["OEE = Availability x Performance x Quality", "Availability = run time / planned time. Performance = ideal cycle time x parts / run time. Quality = good parts / all parts.", "It needs three signals: running (yes / no), a part count, and if possible a reject count.", "Tools > OEE config: choose the tag for each, and the ideal cycle time.", "Not sure which signal is which: Files and logs > Log lab > Logbook / OEE compares them with the operator's logbook."], "oee"),
    ("Report a problem", "report bug support problem crash", "send help tell owner error how",
     ["Press Report a problem, top right, and write what went wrong.", "With the VPN: Send. Without it: Save file, and send it by mail or chat.", "Names and addresses are hidden."], ""),
    ("Practise without a PLC", "practice practise simulate simulation simulator demo lab", "without plc try learn test",
     ["Test lab > Practice PLC > Start, then Add as connection.", "Commission machine also has a practice mode."], "lab"),
) + tuple(t[:5] for t in comm_faults.TOPICS)
# the topic added under a PLC guide row whose name holds the text
FAMILY = (("Siemens S7", "Siemens does not connect"), ("Mitsubishi CNC", "Data from a CNC"), ("Mitsubishi", "Mitsubishi does not connect"), ("Omron", "Omron does not connect"), ("Allen-Bradley", "Allen-Bradley does not connect"),
          ("Schneider", "Schneider does not connect"), ("Beckhoff", "Beckhoff TwinCAT does not connect"), ("Keyence", "Keyence does not connect"), ("Panasonic", "Panasonic does not connect"), ("FANUC", "FANUC CNC does not connect"),
          ("BACnet MS/TP", "BACnet MS/TP does not work"), ("BACnet/IP", "BACnet/IP finds no device"))
ANY_PLC = ["This maker is not in my list, so check its manual for one of these, in this order:", "1. OPC UA server (often port 4840): OPC UA test.", "2. Modbus TCP (port 502): Modbus test, choose Modbus TCP.", "3. Modbus RTU on RS485: Modbus test, choose Modbus RTU (serial). You need station number, speed and parity.",
           "None of them: a gateway or a module of the same maker that gives Modbus or OPC UA.", "You always need: the PLC's IP or port, and its address or register list.", "To see which ports are open: Network tools > Ports."]
MAKERS = set("hollysys supcon sigmatek jetter foxboro deltav bailey cimon hima pilz vigor shihlin estun leadshine hiwin veichi sew nidec kollmorgen kuka staubli".split())
SMALL = set("a an and any are as at be can do does for from hot how i if in into is it its me my of on or our please should so some tell that the then there this to use want what when which who will with you your "
            "about after could gettng getting got never worked would we hello hi".split())
SAME = {"connecting": "connect", "connected": "connect", "connects": "connect", "communicate": "connect", "communication": "connect", "values": "value", "tags": "tag", "plcs": "plc", "logs": "log",
        "reading": "read", "reads": "read", "readings": "read", "don't": "not", "dont": "not", "doesn't": "not", "doesnt": "not", "cannot": "not", "cant": "not", "can't": "not", "no": "not",
        "isn't": "not", "isnt": "not", "won't": "not", "wont": "not", "answers": "answer", "answering": "answer", "respond": "answer", "response": "answer", "issue": "problem", "error": "fail",
        "failed": "fail", "failing": "fail", "fault": "fail", "drives": "drive", "servos": "servo", "signals": "signal", "devices": "device", "blocks": "block", "ethernet": "network", "wifi": "network", "graphs": "graph", "charts": "chart"}


def words(text, known=()):
    """The telling words of a text. known: the vocabulary a mistyped word is corrected to."""
    text = re.sub(r"put\s*(/|and|&)?\s*get", "put get", text.lower())
    text = re.sub(r"\bopc[\s-]*ua\b", "opcua", text)
    text = re.sub(r"\bb\s*(&|and)\s*r\b", "br", text)
    text = re.sub(r"\bfa-?\s?m3v?\b", "fam3", text)
    text = re.sub(r"\bopto\s*22\b", "opto", text)
    text = re.sub(r"\bb\s*(&|and)\s*r\b", "br", text)
    text = re.sub(r"\bfa-?\s?m3v?\b", "fam3", text)
    text = re.sub(r"\bopto\s*22\b", "opto", text)
    text = re.sub(r"\bms\s*/?\s*tp\b", "mstp", text)
    text = re.sub(r"\bhigh[\s-]*speed\b", "highspeed", text)
    text = re.sub(r"\bsoft[\s-]*plc\b", "softplc", text)
    text = re.sub(r"\b(s7)[\s-]*(\d{3,4})\b", r"s7 \2", text)
    out = []
    for w in re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", text):
        for p in [w] if "'" in w else w.split("-"):
            p = SAME.get(p, p)
            if p in SMALL:
                continue
            if known and p not in known and len(p) >= 5 and p.isalpha():
                p = (difflib.get_close_matches(p, [k for k in known if len(k) >= 5], 1, 0.8) or [p])[0]
            out.append(p)
    return out


# other words people use for a screen (besides its key and its title)
SCREEN_WORDS = {"publish": "output", "publish from this laptop": "output", "output json": "output", "lab": "lab", "simulator": "lab", "practice plc": "lab", "mqtt viewer": "lab", "logs": "log_lab",
                "chart": "log_lab", "ip scanner": "network", "scanner": "network", "ports": "network", "modbus": "modbus_test", "modscan": "modbus_test", "opc ua": "opcua_test", "opcua": "opcua_test",
                "visit": "guided", "commission machine": "commission", "commission": "commission", "drawings": "project_files", "files": "project_files", "tools": "output", "crosswalk": "crosswalk",
                "oee": "oee", "live": "live_values", "tags": "connections", "plc": "connections", "ask": "console", "scan": "scan_results"}


screen_name = where.title


def find_screen(text, keys):
    """The screen a person means by 'live values', 'Test lab', 'modbus' or a mistyped name, or None."""
    text = " ".join(re.sub(r"[_\W]+", " ", text.lower()).split())
    text = re.sub(r"^(the )?|( screen| page| tab)$", "", text)
    names = {**SCREEN_WORDS, **{k.replace("_", " "): k for k in keys}, **{help_content.SCREENS[k]["title"].lower().replace("-", " ").replace(" / ", " "): k for k in keys if k in help_content.SCREENS}}
    names = {n: k for n, k in names.items() if k in keys}
    if text in names:
        return names[text]
    near = difflib.get_close_matches(text, [n for n in names if len(n.split()) == len(text.split())], 1, 0.8)
    return names[near[0]] if near else None


def _vocabulary():
    known = set(SMALL) | MAKERS
    for title, main, more, _lines, _key in TOPICS:
        known |= set((main + " " + more).split())
    for p in plc_guide.PLCS:
        known |= set(words(p.name + " " + p.words))
    return known


# words in the guide's rows that do not name a maker or a model
GENERIC = set("any plc or drive drives with modbus energy meter opcua server hmi newer scada building controller series controllers controls other device devices block remote io pid temperature motion motor servo vfd robot robots universal inverter safety easy "
              "ethernet serial chiller hvac bms cnc automation studio and next gen iec types contact siemens s7 mitsubishi melsec allen bradley rockwell ab ls tcp rtu ip power slave mfm fx control logic process machine network electric "
              "smart press lathe milling tia portal micro meters kwh scale weighing vending type model new old the series as ah cp nx0 q l one two click productivity connect read value ignition wincc intouch aveva kepware factorytalk ipc".split())


def _names(p):
    return {w for w in words(p.name + " " + p.words) if w not in GENERIC and (len(w) > 1 or w.isdigit() is False and len(w) > 1)}


def _plc(asked, question=""):
    """The PLC guide's row the question names: its whole name first, else its model or maker words (a model number counts most)."""
    text = " " + " ".join(re.findall(r"[a-z0-9]+", question.lower())) + " "
    whole = [(len(core), -i, p) for i, p in enumerate(plc_guide.PLCS) for core in [" ".join(re.findall(r"[a-z0-9]+", p.name.split(" (")[0].lower()))] if core and f" {core} " in text]
    if whole:
        return max(whole)[2]
    best = None
    for p in plc_guide.PLCS:
        own = set(words(p.name))
        hits = sum((3 if re.search(r"\d", w) else 1) + (w in own) for w in _names(p) & asked)
        if hits:                                                               # "drive", "cnc", "meter" decide between two rows of one maker
            hits += 0.5 * len({w for w in words(p.name + " " + p.words) if w in GENERIC and w not in ("plc", "siemens", "mitsubishi")} & asked)
        if hits and (best is None or hits > best[0]):
            best = (hits, p)
    return best[1] if best else None


def _others(row, asked):
    """The other rows of the same maker, when the question gave no model."""
    if any(re.search(r"\d", w) and w != "s7" for w in asked):
        return []
    named = _names(row) & asked
    return [p.name for p in plc_guide.PLCS if p is not row and named & _names(p)]


COMMANDS = re.compile(r"\b(cli|commands?)\b")
COMMAND_TEXT = ["Use the commands", "Type them in the line below; they only read.", "status   list   read NAME   ping IP   check NAME   log NAME 600 5 file.csv   open SCREEN", "help  shows all of them. Stop ends a long one, the up arrow brings back the last line.",
                "Or type a question, for example:  where is capture traffic"]


def _unknown(question, known):
    """A word that looks like the maker's name in 'connect ACME plc': not in any list here."""
    m = re.search(r"\b(?:connect(?:ing)?(?: to)?|read(?: from)?|for|from|my|an?|the)\s+(?:an?\s+|the\s+|my\s+)?([a-z][a-z0-9-]{2,})\s+(?:[a-z0-9-]+\s+)?(?:plc|cnc|drive|vfd|servo|controller|meter|hmi|robot)\b", question.lower())
    word = m.group(1) if m else ""
    return word if word and word not in known and SAME.get(word, word) not in known and not difflib.get_close_matches(word, [k for k in known if len(k) > 3], 1, 0.84) else ""


def answer(question, places=()):
    """-> (text, screen key or ""). places: what the running app shows (where.collect), for 'where is ...'."""
    sum_ = quick_calc.answer(question)
    if sum_:
        return sum_, ""
    codes = comm_faults.find(question)
    if codes:
        return comm_faults.text_of(codes), ""
    known = _vocabulary()
    if where.asks(question):
        name = " ".join(w for w in re.findall(r"[a-z0-9&/-]+", question.lower()) if w not in where.ASKING)
        plain = " " + question.lower().strip(" ?.!")
        titles = sorted(((t.lower(), k) for k, s in help_content.SCREENS.items() for t in {s["title"], where.title(k)}), key=lambda x: -len(x[0]))
        exact = next((k for t, k in titles if t == name or plain.endswith(" " + t) or plain.endswith(" " + t + " screen")), None)
        if exact:
            buttons = [p for p in places if p.text.lower() in question.lower() and p.text.lower() not in (name, where.title(exact).lower())]          # "Use live values" is a button, "Live values" a screen
            return (where.place_text(buttons[:3]) + "\n\n" if buttons else "") + where.screen_text(exact), exact
        if COMMANDS.search(question.lower()):
            return "\n".join(COMMAND_TEXT), ""
        found = where.find(question, places)
        if found:
            return where.place_text(found) + (f"\nGo there:  open {where.title(found[0].key).lower()}" if not found[0].key.startswith("menu:") else ""), "" if found[0].key.startswith("menu:") else found[0].key
        meant = find_screen(name, list(help_content.SCREENS)) if name and re.search(r"how (to|do i|can i) use|what (is|does)|explain|screen|page|tab", question.lower()) and not set(name.split()) & set(words(" ".join(p.name for p in plc_guide.PLCS))) - GENERIC else None
        if meant:
            return where.screen_text(meant), meant
    if COMMANDS.search(question.lower()):
        return "\n".join(COMMAND_TEXT), ""
    asked = set(words(question, known))
    if not asked:
        return "Type a question, for example: how do I connect an S7-1200", ""
    scored = []
    for i, (title, main, more, lines, key) in enumerate(TOPICS):
        strong, weak = set(main.split()) & asked, set(more.split()) & asked
        if title == "Connect a PLC" and asked & {"not", "problem", "fail"}:
            continue                                                           # it does not connect: the checks, not the first steps
        if title == "Report a problem" and "connect" in asked and "report" not in asked:
            continue
        if strong:
            share = (len(strong) + len(weak)) / len(asked)                     # how much of the question this topic explains
            scored.append((3 * len(strong) + len(weak) + 2 * share, -i))
    row = _plc(asked, question)
    maker = asked & MAKERS
    stranger = "" if row or maker else _unknown(question, known)
    if (maker and not row) or stranger:
        return "\n".join([(stranger or sorted(maker)[0]).capitalize()] + ANY_PLC), "connections"
    hits = sorted(scored, reverse=True)
    if not hits and "connect" in asked and not row:
        hits = [(9, -next(i for i, t in enumerate(TOPICS) if t[0] == "No answer from a PLC"))]
    top = TOPICS[-hits[0][1]] if hits else None
    if row and not (top and set(top[1].split()) & asked - {"connect", "connection", "plc", "siemens", "s7", "tia", "mitsubishi", "melsec", "read", "value", "port", "modbus", "meter", "add", "setup"} - set(words(row.name + " " + row.words))):
        text = "\n".join(plc_guide.lines(row))
        family = next((t for start, t in FAMILY if row.name.startswith(start)), "")
        extra = next((t for t in TOPICS if t[0] == family), None)
        others = _others(row, asked)
        if others:
            text += "\n  Other types here (type the name): " + "; ".join(others[:6])
        if extra:
            text += "\n\n" + "\n".join([extra[0]] + extra[3])
        return text, "connections"
    if top is None or hits[0][0] < 3.6:
        trouble = [t for t, _c, _f in help_content.TROUBLESHOOTING if len(set(words(t)) & asked) >= 2]
        return ("I have no written answer for that. I can answer about:\n  " + "\n  ".join(t[0] for t in TOPICS)
                + ("\nHelp (F1) also has: " + "; ".join(trouble[:3]) if trouble else "") + "\nStill stuck? Press Report a problem."), ""
    title, _m, _w, lines, key = top
    text = "\n".join([title] + lines)
    others = [TOPICS[-i][0] for s, i in hits[1:3] if s >= 0.7 * hits[0][0]]
    if others:
        text += "\nSee also: " + ", ".join(others)
    if key:
        text += f"\nGo there:  open {screen_name(key).lower()}"
    return text, key
