"""All the help text of ProtoProbe in ONE place: the first-run tour, the Help window (F1), the field tooltips and docs/USER-GUIDE.md are all
built from this module, so they cannot disagree. Plain data and pure functions, no screens.

Rules for writing here: describe only what the app really does (a test checks that every sidebar tab has an entry); use synthetic example
values only (this repository is public: no real client, site, machine or IP); say in words what the user can skip.
"""

SAFETY = ("ProtoProbe only READS. Nothing in it writes a value to a PLC, and the Capture traffic window only listens: it sends nothing. "
          "It never changes a setting on the PLC or on this PC; where a setting must change, it tells you what to ask for and who decides.")

# the sidebar, in order: (group title, [screen keys])
GROUPS = [
    ("Overview", ["dashboard", "console"]),
    ("Connect", ["connections", "live_values"]),
    ("Discover", ["scan_results", "network", "modbus_test", "opcua_test", "project_files", "log_lab", "send_check"]),
    ("Commission", ["workflow", "guided", "commission", "nodered", "lab", "evidence", "oee", "output", "crosswalk"]),
    ("System", ["settings"]),
]

# Sidebar entries that hold several screens: one button, the screens side by side on a row above the page.
MENU_GROUPS = (
    ("Files and logs", ("project_files", "log_lab", "send_check")),
    ("Commission machine", ("commission", "nodered", "evidence", "workflow")),
    ("Site visit", ("guided",)),
    ("Test lab", ("lab",)),
    ("Tools", ("oee", "crosswalk", "output")),
)
HIDDEN_TABS = ("nodered", "evidence", "workflow")   # no button of their own: step 5 is the one route to the gateway and opens the AI review file

SCREENS = {
    "dashboard": {
        "title": "Home",
        "summary": "Carry on with the last machine, see every saved job with its step, proved tags and backup, and this laptop's state.",
        "use_when": "Open it first. It answers where you were and what is left on each machine.",
        "needs": [],
        "steps": ["Press Continue to carry on with the last job, or pick a machine and press Open.", "Press New machine for another one. A job is saved by itself once it has a machine name."],
        "watch": ["Practice mode is never saved.", "Saved jobs stay on this PC (home-jobs.json next to the workspace): they hold names and readings.",
                  "Remove deletes the saved answers and readings. Backup folders are kept."],
        "skip": "Nothing to configure here.",
    },
    "connections": {
        "title": "Connections",
        "summary": "Where you tell ProtoProbe how to reach each PLC (protocol, PLC type, address) and where you read from it.",
        "use_when": "Always the first real step: nothing else works until there is a connection.",
        "needs": ["The PLC's IP address (or serial settings), and for some PLCs a port, rack and slot. Press ? next to a field to see what it means."],
        "steps": [
            "Add Connection: choose the PLC type (it fills in sensible defaults), type the IP, press Test connection, then Save. Address not known: Find a PLC.",
            "Mitsubishi X and Y: set X / Y numbers in the connection (octal on FX5U, hex on Q, L, iQ-R), then read them with data type bit. Timers: TN is the value, TS the contact; counters: CN and CS.",
            "Click the connection in the table. The buttons for it are grey until one is chosen; double-click a row to edit it.",
            "Read a Value: read one address to prove the link works before anything else.",
            "Scan for Live Tags: read a range of addresses a few times and see which ones change (finds candidate tags).",
            "Manage Tags / Import tags from file: build the list of tags to poll. Reads Excel / CSV tag lists, text PDFs and GX Works3 CSV exports (label list, program listing; UTF-16 is fine).",
            "Start All: poll the tags on every enabled connection. Stop All stops it.",
            "If a read fails: Connection doctor (Mitsubishi) or Capture traffic (any connection with an IP) say why.",
        ],
        "watch": ["A Mitsubishi Q series has NO default MC port: it is the one set under Open settings in the PLC. Choose tcp or udp to match it.",
                  "Save Multi-PLC Config / Load Multi-PLC Config write and read a configuration file; your connections are also remembered between sessions."],
        "skip": "Not skippable: this is where everything starts.",
    },
    "live_values": {
        "title": "Live values",
        "summary": "Every tag of every connection with its current value, quality (Good or Bad), time of the last read and the reason when a read fails.",
        "use_when": "After Start All, to watch the values and to choose which tags go into the output JSON.",
        "needs": ["Tags on at least one connection, and polling started (Connections > Start All)."],
        "steps": ["Press Start (the same as Start All on Connections).", "Watch Value and Quality. Click a row with Bad quality to read the PLC's whole reason under the table.",
                  "Select rows and press Include in output JSON to send them under a name you choose.",
                  "Double-click a row to correct a tag while it is being read."],
        "watch": ["Nothing is written to the PLC when you edit a tag: only ProtoProbe's own tag list changes."],
        "skip": "Skip it if you only want to scan or commission.",
    },
    "scan_results": {
        "title": "Scan results",
        "summary": "What your scans found, across all connections: addresses whose value changed first, with a guess at what each could be.",
        "use_when": "After Connections > Scan for Live Tags, to pick the addresses worth turning into tags.",
        "needs": ["A finished (or running) scan."],
        "steps": ["Choose the connection and press Start scan (or use Scan for Live Tags on Connections).", "Look at the Changed column: an address that changed while the machine ran is a candidate.",
                  "Select rows and Add selected to tag list, or Add + include in output JSON.",
                  "Export suggestions writes the candidates to CSV or JSON.",
                  "Find: type an address or words, or choose \"as value on the HMI\" and type a number you can see on the machine's screen to find where the PLC keeps it."],
        "watch": ["The suggested use is a GUESS from how a value moved in a few snapshots. Confirm it on the machine before you rely on it.",
                  "A scan that read nothing says so under its title and shows no rows: check Read a Value first."],
        "skip": "Skip it if you already know your addresses (for example from a tag export).",
    },
    "network": {
        "title": "Network tools",
        "summary": "Find devices on a network (IP scanner with the ARP table, search, favourites and save) and check which industrial ports one device has open.",
        "use_when": "When you do not know a PLC's address or port.",
        "needs": ["This PC on the same network segment as the devices."],
        "steps": ["Devices: choose the network adapter or type a range (for example 192.168.1.50-70), then Scan. Pause and Stop work while it runs.",
                  "Search the list, show only devices that answer ping or only favourites, and Save list to a CSV file.",
                  "Click a device for details and Add as connection. Right-click it to copy, open its web page, ping, trace, Remote Desktop, SSH, open shared folders, scan its ports, give its row a colour or keep it as a favourite with a note. This laptop's own row says This PC.",
                  "Ports of one device: enter the IP and a port range (for example 5000-5020), Scan."],
        "watch": ["A device that ignores ping can still show as ARP only, but only on this PC's own network segment.",
                  "Choosing an adapter fills in its range; which adapter the traffic leaves by is decided by Windows from the addresses.",
                  "Scan only networks you are allowed to test."],
        "skip": "Skip it when you already know the IP and port.",
    },
    "modbus_test": {
        "title": "Modbus test",
        "summary": "A ModScan-style Modbus tester on one page: find the device, read it over TCP, a serial line or an RTU gateway, and see the raw bytes and the device's answer.",
        "use_when": "To check a Modbus device by hand, find its IP address or device ID, or see exactly what it answers.",
        "needs": ["For TCP: the IP and port (Search IP can find the IP). For RTU: a COM port with the right baud rate, parity, data and stop bits."],
        "steps": ["Choose how to connect, then enter the IP or press Search IP.", "Choose what to read (function 1 to 4, from, count, format), then Read once or Start polling.",
                  "Address scan reads a whole range and finds a value in it. Right-click a value to give it a description or colour; click a traffic line to see what it says.",
                  "Connection details sets timeout, retries, delay and the serial lines. Display definition sets scan rate, address style (plain, 40001 or 400001), columns and the traffic log.",
                  "Addresses can be typed in hex (0x64 or 64h). A failed answer is red in the traffic; right-click a traffic line to copy it.",
                  "The scanner (Search IP, or Scan serial for RTU) tries a range of addresses and ports, or baud rates and parities.",
                  "Find device IDs if the ID is unknown. Show traffic, Decode pasted bytes and Record to file help when the answer is wrong.",
                  "Add to tags puts what you read on the Connections screen. Save setup keeps the settings for next time."],
        "watch": ["Only the read functions 1 to 4 exist: there is no write function.",
                  "Search IP asks every address in the range you give. Use it only on a network you are allowed to test.",
                  "A value that looks absurd (for example 7e-40) usually means the wrong word order: try the other orders."],
        "skip": "Skip it if you do not use Modbus.",
    },
    "opcua_test": {
        "title": "OPC UA test",
        "summary": "Connects to an OPC UA server, shows what it offers, and watches values live. It only reads.",
        "use_when": "To check an OPC UA server by hand, find its node ids, or see which security and login it accepts.",
        "needs": ["The server address (opc.tcp://IP:port). A user name and password if the server asks for one."],
        "steps": ["Type the address and press Find endpoints. Use practice server starts a simulated one on this PC.",
                  "Pick the security, type a login if needed, then Connect. For a secure endpoint, compare the certificate thumbprint with the server's before you trust it.",
                  "Open the folders on the left. Click a value for its details; double-click it to watch it.",
                  "Add watched to Connections keeps the values as tags. Commission machine step 2 can then use that connection's tags."],
        "watch": ["There is no write and no method call on this screen.",
                  "If the server rejects this PC's certificate, someone must trust ProtoProbe on the server first.",
                  "The password is used for this connection only and is never saved.",
                  "Connections reads without security or a login: a secured server may refuse it there."],
        "skip": "Skip it if the machine has no OPC UA server.",
    },
    "console": {
        "title": "Ask / commands",
        "summary": "Type a question and get the matching help, or type a command to read, check and log without looking for a button.",
        "use_when": "When you do not know where to go, or when someone helps you over remote desktop and wants quick checks.",
        "needs": [],
        "steps": ["Press >_ at the top right. Type a question, for example: how do I connect an FX5U", "Say what you want and it runs: scan my network, read all tags of press, is press connected, log press for 10 minutes.", "Type help for the commands. An answer that belongs to a screen or a command ends with Press Enter: Enter on the empty line goes there or runs it.",
                  "log NAME 600 5 file.csv reads the tags every 5 seconds for 10 minutes into a CSV file.", "Stop ends a long command. The up arrow brings back the last line.",
                  "Test a flow's logic on an old log: type replay, choose the Node-RED flow (export) and the gateway logs. It shows what the flow would have sent; nothing is sent.",
                  "Then type logbook and choose the operator's book (CSV or Excel): every batch found, missed or extra, with the time difference. Changed the flow? Export it again and type replay again.",
                  "Let your own AI help: the AI button at the top right. It can search the network, find out why a PLC does not connect, look for tags, read values and give the gateway's message format and point table, but never write to a PLC. It saves tags by itself when they match the maker's register list, else after you press Save, and then records their values for 10 minutes into a file on this laptop. Once per laptop press Set up ChatGPT there, then ask in Work or Codex inside the ChatGPT desktop app, not in its plain Chat. Program code stays in ProtoProbe.",
                  "It also says which PLC software and version you need, opens it after you press Open, and gives the steps for GX Works3 and TIA Portal. What worked and where you were stuck is kept: Report a problem sends it."],
        "watch": ["Answers come from ProtoProbe's own help, not from an AI, and need no network.", "Only reading commands exist: it cannot write to a PLC or run a Windows command.",
                  "A log file never overwrites an older file. An empty cell means that reading failed."],
        "skip": "Skip it if you prefer the buttons: every command has one, except log.",
    },
    "project_files": {
        "title": "Project files",
        "summary": "Reads a machine's folder (PLC program, tag names, drawings) and lists the signals that could serve OEE, with the program logic that switches each one.",
        "use_when": "Before a visit, or when the tags are not known: the backup and the drawings often name them.",
        "needs": ["A folder with GX Works3 program or label exports (CSV), a STEP 7 project's symbol table, IO lists, or PDF drawings."],
        "steps": ["Press Choose folder. The files are only read, never changed.", "Pick the files and press Read selected files. Tick Read scans for scanned pages: Windows reads them on this PC.",
                  "Pick a signal to see why it was listed and when the program switches it.", "Add as tags puts the picked signals on a connection. Save list keeps them as CSV."],
        "watch": ["Every signal is a suggestion: prove it against the machine.", "Printed text is read well; handwriting is not, and a small device number can be misread: compare with the drawing.",
                  "Password-protected program blocks are never opened."],
        "skip": "Skip it if you already have a proved tag list.",
    },
    "send_check": {
        "title": "Check sent data",
        "summary": "Holds the messages a gateway sends against what the receiver expects, and names each mistake: wrong type, wrong machine ID, wrong tag name, wrong scale, wrong time.",
        "use_when": "When the dashboard or the receiving company says a value is wrong or missing, or before you hand over a new gateway.",
        "needs": ["One message, better a log of some minutes: a total shows itself only after about ten readings.", "What the receiver expects: the commissioning pack, or its tag list as CSV with the headings name, type, unit."],
        "steps": ["What is sent: press Listen to MQTT, connect, wait for some messages and press Check these messages. Or open a log, or paste a message or a webhook request with its headers.",
                  "What is expected: press This job's pack, or open a pack or the receiver's tag list.", "Press Check. Wrong is a mistake, Check can also be right, Fine needs nothing. Tags with the same mistake are one line: press + to see them.",
                  "Or check at the receiver's web page: press F12, open Network, tick Keep log, open one machine page of each gateway, then press the down arrow (Export HAR, sanitized). Open that file under What is sent: its messages, tag list and hourly totals are read, the rest is left alone.",
                  "Click a line: what to do is shown below, and the tag is marked in the message. Broken JSON is marked at its line.", "Copy report puts the whole list on the clipboard for a mail.",
                  "Your own AI (the AI button) can run the same check, and check_log for a log open in the Log lab: paste the message in its chat, or press Check here first and ask it."],
        "watch": ["It shows what left your side, not what the receiver does with it afterwards.", "The type (instantaneous, cumulative) is usually set at the receiver, not in the message: the check looks at how the value moves.",
                  "Nothing is sent, changed or saved. Remove a password or token before you paste."],
        "skip": "Skip it when the receiver shows the same values as the machine.",
    },
    "log_lab": {
        "title": "Log lab",
        "summary": "Draws gateway logs, CSV logs or live values so you can look closely at what happened and when.",
        "use_when": "To find out why a count, a tap or a stop was wrong, or to see how signals behave before you write logic.",
        "needs": ["A gateway JSON or a CSV with a time column, or a connection that is being read."],
        "steps": ["Press Open logs (several days at once is fine). Auto draw picks the liveliest signals; pick others in the list, Ctrl for several.",
                  "Move over the chart to read every signal at that moment. Turn the wheel or drag a box to zoom; Back undoes it. Drag the small strip below to move.",
                  "Click one moment, then a second one: the time between them and every change is shown.", "Right-click to mark a moment. Save > Marks writes them with the values to a CSV. Save > Picture writes the chart as it is on screen to a PNG.",
                  "Scatter draws two signals against each other. Drag a box over dots to see those moments on the chart; click a dot to go there.",
                  "Batches draws every batch from the same start. Red is the one furthest from the typical curve. Click a line to see that batch.",
                  "Limits: choose a signal, type a number, press Set. Each time beyond it is listed with how long it lasted; click one to go there.",
                  "Logbook / OEE: type, paste or open the operator's logbook (on time, off time, any numbers) and press Compare. Signals that tell the same story come first. "
                  "Next difference shows where they do not agree. At the machine, press Start now and Stop now instead of typing.",
                  "OEE there: choose the Running, Count and Reject signals and type the ideal seconds per part. What you do not choose stays not known. Click two points for a part of the log.",
                  "Live chart > Use ProtoProbe values collects what the running connections read. Use Node-RED values adds what the flow in the Test lab sends (Modbus TCP practice PLC, MQTT broker and Node-RED started): tick both to compare the PLC with Node-RED's result on one chart."],
        "watch": ["A gap in the line means no reading: nothing is filled in.", "Zoomed out, each pixel keeps its highest and lowest value, so a short spike stays visible.",
                  "A batch is called odd only among four or more finished ones. Odd is not the same as bad: look at it.",
                  "The match in percent is a measurement, not a decision. Few entries can match by chance: check a second day.", "A date such as 03/04 is read as day first. Times without a zone are taken as this laptop's time."],
        "skip": "Skip it if you have no logs yet.",
    },
    "commission": {
        "title": "Commissioning",
        "summary": "A guided wizard that finds each signal's address and proves it against the machine's HMI, then exports a commissioning pack for the dashboard.",
        "use_when": "When you set up a new machine and want every tag checked before the gateway goes live.",
        "needs": ["A PLC connection (or practice mode), and someone at the machine who can read the HMI."],
        "steps": ["1 Questions: describe the machine.", "2 Readings: record readings at moments you choose, while someone confirms the HMI values.",
                  "Step 4 Cloud data shows the message the gateway will send and about how much mobile data it uses.", "Step 5 Deploy: gateway screens only, or Node-RED (test with the real PLC on this laptop, then export). Save backup folder keeps everything for the machine; it says NOT TESTED unless you confirmed a test."],
        "watch": ["Practice mode uses a simulated PLC: it needs no hardware and is the safe way to learn the wizard.",
                  "OPC UA and BACnet have no memory to scan: add the connection on Connections, pick the points with Browse, then press "
                  "Use a connection's tags on step 2. Those tags come in unverified: check each value against the HMI or BMS screen.",
                  "Mitsubishi X, Y, M, timers and counters: add them on Connections, tick them for the output JSON, and step 3 takes them. X and Y need the connection's X / Y numbers (octal or hex).",
                  "For OPC UA the pack carries the server address the on-prem agent connects to: the connection's endpoint, or "
                  "opc.tcp://<PLC IP>:<port>. Type the full endpoint on step 1 if the server has a path."],
        "skip": "Skip it if you only need to read values or diagnose a link.",
    },
    "guided": {
        "title": "Site visit",
        "summary": "What to collect at the machine: photos, clips and answers, an event log, and a short check before you leave. Each saved machine has its own visit.",
        "use_when": "While you stand at the machine. Finding the PLC, the machine questions and the tag checks are on Commission machine.",
        "needs": ["The machine name on Commission machine, so the photos land in the right folder."],
        "steps": ["Tick that the site allows photos and recording.",
                  "Collect: pick a line in the list, then add the photo or type the answer. 'have' appears only when the file is really there. Skip a line with a reason.",
                  "Use my phone (QR code) sends photos from a phone on the same Wi-Fi straight into the list.", "Log events: press a button at each stop, restart, alarm or product change.",
                  "Before you leave: tick each line or write why not. Then Copy or Save the site report.",
                  "Start sending puts the visit on the dashboard without the VPN. Enrolment, the visit key and retries are under More."],
        "watch": ["Never use dummy, test or guessed values: an unknown tag stays Unknown.", "Everything stays on this PC until you press Start sending.",
                  "Opening another machine stops the phone page: scan the new code for that machine."],
        "skip": "Optional: the other screens work without it.",
    },
    "nodered": {
        "title": "Node-RED flow",
        "summary": "Turns a Modbus TCP connection you have proved into the Node-RED import file for a PUSR M300 gateway. The dashboard builds the file, so the standard node bodies stay private.",
        "use_when": "After the values read correctly and match the machine's screen, when you want to put the same reading on the gateway.",
        "needs": ["A Modbus TCP connection with tags that read correctly.", "The four IDs on the Commissioning screen (client, deployment, gateway, machine).",
                  "The laptop on the VPN, the dashboard address, and the flow code from the owner (the owner must have switched the service on)."],
        "steps": ["Pick the connection. The first Modbus TCP connection is picked for you.", "Check the IDs line. Fill any empty ID on the Commissioning screen.",
                  "Set each tag's kind: measurement (default), counter (only goes up) or state (on / off).", "Type the dashboard address and the flow code, press Build flow.",
                  "Read the summary: tags read, tags skipped and why, node types used.", "Copy flow, then in the gateway's Node-RED: Import > Clipboard, paste, Import. Set the MQTT broker and a unique client ID."],
        "watch": ["Only Modbus TCP is built. Other PLCs are refused with the reason.", "A tag the flow cannot read is listed as NO with the reason: it is never guessed.",
                  "Nothing is written to a PLC or a gateway from here, and the flow holds no test or dummy value.", "Not run on a real gateway by ProtoProbe: use a test gateway first and compare one value with the machine's screen.",
                  "The flow code is never remembered. Never reuse a production MQTT client ID on a test gateway."],
        "skip": "Skip it if you configure the gateway by hand or use the dashboard's Commissioning page.",
    },
    "workflow": {
        "title": "Workflow",
        "summary": "The path from the first connection to the finished Node-RED flow, in order: prove the connection, fetch the live values, choose what goes into the JSON, say what the flow needs to know (run status, product count), get the flow, and later the raw samples and analysis. Each step turns green only when ProtoProbe can see it was done.",
        "use_when": "At the start of a commissioning, and whenever you are not sure what comes next.",
        "needs": ["A PLC you can reach; the dashboard (VPN) for step 5."],
        "steps": ["Follow the steps from the top; the first one that is not green is the one to do.", "Step 3 has two copy buttons: the JSON with live values to test here, and the names-only template to paste into the M300's own report page.",
                  "Step 5 is Commission machine > 5 Deploy (your standard Node-RED flow), with the raw log files and (if you tick it) a queue that holds data while the internet is down."],
        "watch": ["Nothing here writes to a PLC.", "A step is never ticked for you: if a green step looks wrong, check it on its own screen."],
        "skip": "Optional. Every tab still works on its own.",
    },
    "lab": {
        "title": "Test lab",
        "summary": "A practice area on THIS laptop only: start a full Node-RED (any node, dashboards), a local MQTT broker (built in: nothing to install) and Grafana, run a simulated PLC, and check MQTT.",
        "use_when": "To explore Node-RED, rehearse a flow before it goes to a gateway, or practise without a machine.",
        "needs": ["Nothing for the MQTT broker and the simulated PLC. For Node-RED and Grafana press Set up for me (internet, asks first, goes into ProtoProbe's own lab folder, no administrator rights), or use ones you installed."],
        "steps": ["Start the simulated PLC and press Add it as a connection, then read it like a real PLC.", "Build a flow in Node-RED and press Copy lab flow: it points at the simulated PLC and the local broker only.",
                  "The first time Node-RED starts with an empty lab it gets the standard gateway flow, set up for the simulated PLC (the flow file is read from the nodered-gateway-reference folder). Edit CONFIG above the 'PC TEST ONLY' block and Deploy. 'Export for M300' saves a gateway copy with your CONFIG and CALC.",
                  "Press Start on the broker and on Node-RED: Node-RED's page opens in its own window by itself when it is ready. Import > Clipboard, paste, Deploy.", "Use MQTT check to listen on protoprobe-lab/# and see the flow's messages arrive.",
                  "Node-RED opens in the Lab window: one window with an Editor tab and a tab for every web page (GET http in) of the deployed flow, for example /demo/view. A page you add appears as a new tab after Deploy.",
                  "Open MQTT viewer to read every message in full: it connects to any broker (user, password and TLS certificate files if it needs them), lists every topic it heard with a count (click one to see only that topic), and shows the message you click. It only listens.",
                  "Pick a Scenario for the simulated PLC (furnace heat cycles, a counter that resets, line stops, PLC offline): the registers stay the same, only the values behave differently.",
                  "Structured Text program: type a small program, press Run, and the simulated PLC serves its variables (AT %MW0 is holding register 0). Stop holds the last values. The text is not saved when ProtoProbe closes.",
                  "Siemens and Mitsubishi stand-ins: press Start, then Add it as a connection, and read it like a real PLC (S7 on port 102; MC protocol on port 5007, TCP or UDP). They follow the chosen Scenario and only answer reads. If a port is in use, type another one."],
        "watch": ["Everything here is SIMULATION: the values are made up and must never be mistaken for a real reading.", "The lab Node-RED and broker only answer on this laptop (127.0.0.1).",
                  "A test message is only sent to a broker on this laptop, on a protoprobe-lab/ topic. Against any other broker MQTT check only listens.",
                  "Use a client ID that no real gateway uses: lab client IDs are random and start with protoprobe-lab-.",
                  "In the MQTT viewer leave Client ID empty on a live system: connecting with a device's ID disconnects that device.",
                  "The Structured Text runtime is a small practice subset, not a PLC: a program that runs here is not proven on a real controller.",
                  "A stand-in that reads does not prove the real PLC will: PUT/GET permission, optimized DB access, rack/slot and the Open settings in GX Works are not simulated. Serial links are not covered."],
        "skip": "Optional. Skip it when you are on site with the real machine.",
    },
    "evidence": {
        "title": "Evidence",
        "summary": "Builds the file that the dashboard's AI review reads, from the Commissioning answers and the candidate tags of your scan, with names, IPs and similar details removed.",
        "use_when": "Only when you want the dashboard's AI review of a machine.",
        "needs": ["Commissioning answers and scan results."],
        "steps": ["Check the list of answers that are still missing.", "Add any extra words to remove (client, site, machine, people).",
                  "Read the exact text shown, tick the box, then Save or Copy.", "Upload the file on the dashboard (Commissioning page > AI review)."],
        "watch": ["Nothing leaves this PC from here. The table that maps T001... back to real addresses stays on screen only."],
        "skip": "Optional: skip it if you do not use the AI review.",
    },
    "oee": {
        "title": "OEE config",
        "summary": "Defines how availability, performance and quality are calculated from your tags, with test values to try the formula.",
        "use_when": "When you want an OEE estimate on the Dashboard.",
        "needs": ["Tag names (from Live values) to use in the formula."],
        "steps": ["Optionally fill the standard mapping.", "Type or adjust the formula using your tag names.", "Enter test values to see the result before using live data."],
        "watch": ["The result is an estimate from the tags you map: it is only as good as that mapping."],
        "skip": "Optional: skip it if you do not need OEE.",
    },
    "output": {
        "title": "Output",
        "summary": "The JSON message built from your live values, and the settings for publishing it over MQTT (client ID, QoS, TLS and so on).",
        "use_when": "When the values must leave this PC as JSON, for example to test a broker.",
        "needs": ["Tags included in the output JSON; for MQTT, a broker address and credentials."],
        "steps": ["Edit the template or use the commissioning layout.", "Press Estimate data use to see how much mobile data this JSON will use per message, day and month (up and down).", "Set the MQTT broker and options if you publish.", "Start All on Connections: the log shows each message built."],
        "watch": ["Use a separate MQTT client ID for tests. A test that reuses a production client ID can disconnect production.",
                  "Turn the certificate check off only for a test broker.",
                  "The data estimate is about plus or minus 20%: it counts the JSON, MQTT, TLS, TCP and (optionally) VPN overhead, not retransmissions. Type its monthly MB into the dashboard's Data usage page (Set plan) and compare it with the measured figure after a week."],
        "skip": "Optional: skip it if you do not publish data from ProtoProbe.",
    },
    "crosswalk": {
        "title": "Resolve crosswalk",
        "summary": "Links a P&ID instrument tag (imported from a graph.json) to the register a connection actually exposes for it, using "
                   "Read a Value-style evidence (a known reading, or two readings that should agree) instead of matching the names.",
        "use_when": "When the drawing's tag name does not match what the PLC or gateway calls it, and you need a proven link before commissioning.",
        "needs": ["A P&ID graph.json with Instrument nodes (tag, location).", "A connection that can reach the register, and a known value from the HMI."],
        "steps": [
            "Import P&ID graph.json: every tagged instrument becomes an unresolved row.",
            "Resolve selected: pick the connection, the area/start/count to read (Modbus: holding or input registers), and the value the HMI shows now. Read snapshot and search lists every address whose value could match, as the real register number.",
            "Pick the right candidate and type the historian tag, then Confirm selected candidate.",
            "Verify pair (optional, once both rows have a historian tag and the matched registers are tags on a connection): reads both and flags a disagreement instead of trusting the match.",
            "Save crosswalk to keep the table; Load crosswalk to continue later.",
        ],
        "watch": ["A candidate is a proposal, never a fact: several unrelated bytes can land inside tolerance by accident. Confirm against the HMI.",
                  "Confidence comes from how closely the reading matched, never from how readable the drawing was -- those are different kinds of doubt.",
                  "Verify pair needs two different tags: one tag compared with itself always agrees, so it is refused.",
                  "This only reads the PLC once per search and once per verify: nothing is written (standing rule 5)."],
        "skip": "Optional: skip it if every tag name already matches between the drawing and the PLC.",
    },
    "settings": {
        "title": "Settings",
        "summary": "The colour scheme (industrial dark and light, control room, steel blue, plant green, a high-contrast scheme and, when the sv-ttk package is installed, the Modern Windows 11 style) and information about this version.",
        "use_when": "To make the screen comfortable for the room you work in (a dark control room, a bright workshop), or to find the version number when you report a problem.",
        "needs": [],
        "steps": ["Open the Colour scheme list and pick one: it applies at once and is remembered.", "Back to the default scheme returns to Industrial dark."],
        "watch": ["High contrast gives the strongest text and border contrast, for bright rooms or when you need it.",
                  "State is always also written in words (OK, Check, Fail), never by colour alone."],
        "skip": "Skip it unless you want a different colour scheme.",
    },
}

TROUBLESHOOTING = [
    ("No answer from the PLC (timeout)",
     ["Wrong IP or port.", "This PC is in another network (check the subnet mask: 0.0.0.0 is not valid).", "A firewall drops the traffic.",
      "The PLC's Ethernet port is not set up, or the settings were not written and the PLC not power-cycled.", "The cable or switch."],
     ["Ping the PLC. Run Connection doctor (Mitsubishi). Use Capture traffic (run as administrator) to see whether the PLC answers at all."]),
    ("Connection refused",
     ["The PLC was reached but nothing listens on that port (over TCP).", "The PLC may use UDP on that port instead."],
     ["Check the port in the PLC's settings. For Mitsubishi MC, try transport udp."]),
    ("It works in another program but not in ProtoProbe",
     ["The other program may use UDP and ProtoProbe TCP (or the other way round).", "A firewall rule may allow only the other program.", "A different port, IP or network adapter."],
     ["Compare IP, port and tcp/udp in both. Run Connection doctor: it tries UDP and TCP on the port and says which answers."]),
    ("Mitsubishi Q series: which port?",
     ["There is no default MC port: it is the one set under Open settings in GX Works.", "A name like Q64PN is the power supply, not the CPU.",
      "Only CPUs with E or V in the name have built-in Ethernet."],
     ["Scan ports 5000-5020 under Network tools. After writing parameters to the PLC, power-cycle it once."]),
    ("Siemens: connects but data blocks cannot be read",
     ["PUT/GET access is not allowed in the PLC.", "The block uses optimized access.", "The block is empty (no variables).", "Wrong rack or slot."],
     ["Check PUT/GET and optimized access in TIA Portal; S7-1200/1500 use rack 0 slot 1."]),
    ("A scan says Done but shows no rows",
     ["Nothing could be read: every address failed. The scan now says 'Done -- nothing could be read' and shows what it reported."],
     ["Use Read a Value on one address first. When that works, scan again. Run Connection doctor or Capture traffic to see why not."]),
    ("A value looks absurd (for example 7e-40)",
     ["The 32-bit word order is wrong, or the data type or address is wrong."],
     ["Try another word order or the Int16 type; confirm the value on the machine's screen."]),
    ("Capture traffic shows nothing or says it needs administrator",
     ["The capture needs the program to run as administrator on Windows.", "Some Windows versions do not show outgoing packets."],
     ["Right-click ProtoProbe > Run as administrator. Start the capture, then do the read, then Stop. Use Connection doctor if you cannot run as administrator."]),
    ("Capture shows only this PC's traffic, not the PLC talking to another device",
     ["A PC on a switched network only receives its own traffic and broadcasts; on Wi-Fi a normal adapter does the same (monitor mode depends on adapter and driver)."],
     ["Capture on one of the two devices, or use the switch's mirror (SPAN) port or a network tap, then open the saved capture file with Open a capture file."]),
    ("Windows SmartScreen warns when starting",
     ["The program is not code-signed."],
     ["Check the file's SHA-256 against the release's SHA256SUMS.txt, then choose More info > Run anyway if your IT allows it."]),
    ("I want to update ProtoProbe, or the status bar says an update is available",
     ["A newer release exists on GitHub. ProtoProbe looks once a day when it starts (switch off with \"update_check\": false in prefs.json)."],
     ["Help > Check for updates > Update now. It downloads the installer, checks it against the release's SHA256SUMS.txt and installs over the old version, then opens again: no second copy. Only the installed Windows app can do this; a copy run from source cannot."]),
    ("Someone needs my diagnostics report",
     ["The report holds the version, this PC's network settings, the connections' settings and the last log lines (no tag values, no passwords)."],
     ["Press Report a problem at the top right: write what went wrong, read the text, tick the box and Send (VPN). Without the VPN, Save file and send it by mail or chat.", "Add picture puts one PNG or JPG with the report in the saved zip file. Send carries the text only."]),
    ("I do not know the PLC's address or protocol",
     ["The PLC was never configured in ProtoProbe, or you only know it is 'somewhere on the network'."],
     ["Network tools > Devices, then press Scan. It looks at this PC's network, lists what answers, tries the ports PLCs use (102 Siemens, 502 Modbus, 4840 OPC UA, Mitsubishi 5000 to 5010, 1025, 1388, 4999) and suggests the connection: Add as connection, then Read a Value to prove it. It also names some brands it cannot read (for example Omron, LS, Beckhoff, CODESYS): \"found, not readable\". An open port is a hint, not proof. It only reads."]),
    ("I want to see afterwards what connected and what did not",
     ["ProtoProbe keeps a record on this PC: Read a Value, scans, DB discovery, live reading changes, the connection doctor and capture verdicts."],
     ["Help > Connection reports. One file per month; Save a copy opens in Excel. It stays on this PC unless you switch on Help > Send connection reports to my dashboard (needs the VPN; tried again every 10 minutes). It holds PLC addresses and values."]),
    ("What does ProtoProbe record about my work?",
     ["The line at the bottom says it: usage of this tool is recorded. Per session: laptop name, Windows user, time, open job, screens, commands, questions of the AI with ProtoProbe's answer, steps, tags saved, what failed, and your answer at the end (Worked, Not fully, Did not work). It can hold PLC addresses, tag names and values."],
     ["Click that line to read it. On an enrolled laptop this history, the AI log and the connection reports go to your company's dashboard by themselves, later when there is no connection, and are then deleted here. What is waiting to go may be locked so that only the developer can open it. Passwords, tokens, PLC programs and Node-RED code are not kept."]),
    ("ProtoProbe says the trial has ended",
     ["This copy has no licence file from the owner, or it has run out."],
     ["Copy the machine ID from the window, send it to the owner, then Load licence file with what they send back. It works on that one PC, offline. Connections and reports stay on the PC. Without the owner's admin licence, ProtoProbe's windows are left out of screenshots and screen sharing: to report a problem, use Report a problem."]),
    ("A window or a button is cut off",
     ["The window is too small for its content."],
     ["Enlarge or maximize the window, and report it with Report a problem."]),
]

FIELD_HELP = {
    "ip": "The PLC's IP address, for example 192.168.1.50. This PC must be in the same network (the first three numbers equal with mask 255.255.255.0) or have a route to it.",
    "port": "The TCP/UDP port. Modbus TCP is usually 502. Mitsubishi MC has NO default: it is the port set under Open settings in the PLC. Not known? Network tools > Ports of one device, or Connection doctor.",
    "transport": "tcp or udp. For Mitsubishi MC it must match the protocol chosen under Open settings in the PLC. If a read times out on tcp, try udp.",
    "xy_numbers": "How GX Works writes the numbers of inputs (X) and outputs (Y). FX5U: octal (X7, then X10). Q, L and iQ-R: hex (XF, then X10). Only needed to read X or Y.",
    "unit_id": "The Modbus unit ID (slave address) set on the device, 1 to 247. One converter can have many devices behind it, each with its own ID. Not known? Modbus test > Search IP finds it.",
    "rack": "Siemens rack number. S7-1200 and S7-1500 use 0.",
    "slot": "Siemens CPU slot. S7-1200 and S7-1500 use 1, S7-300 usually 2. For an S7-400 it depends on the hardware layout.",
    "baudrate": "Serial speed. It must match the device exactly (common: 9600, 19200).",
    "parity": "Serial parity: N (none), E (even) or O (odd). It must match the device.",
    "stopbits": "Serial stop bits: 1 or 2. It must match the device.",
    "bytesize": "Serial data bits, normally 8.",
    "endpoint": "The OPC UA server address, for example opc.tcp://192.168.1.70:4840.",
    "local_ip": "This PC's own IP address on the network that reaches the device (BACnet).",
    "device_instance": "ProtoProbe's own made-up BACnet device number. Any unused number works.",
    "device_ip": "The BACnet device's IP address.",
    "remote_device_instance": "The TARGET device's own instance number. Read it from the device's configuration; do not invent it.",
    "device_port": "The BACnet UDP port, normally 47808.",
}

SHORTCUTS = [
    ("F1", "Help for the screen you are on"),
    ("Ctrl+H", "Open the Help window"),
    ("Esc", "Close a help or tour window"),
]


def screen_help(key):
    return SCREENS[key]


def group_of(key):
    for title, keys in GROUPS:
        if key in keys:
            return title
    return ""


def tour_cards():
    """The first-run tour: a welcome card, one card per screen in sidebar order, and a closing card. [(title, body)]."""
    cards = [("Welcome to ProtoProbe",
              "ProtoProbe helps you connect to a PLC, check that its values can be read, find the tags that matter and commission a machine.\n\n"
              + SAFETY + "\n\nThis short tour explains each screen. You can skip it now and open it again any time from Help > Take the tour.")]
    for _, keys in GROUPS:
        for key in keys:
            s = SCREENS[key]
            cards.append((s["title"], f"{s['summary']}\n\nUse it: {s['use_when']}\n\nCan I skip it? {s['skip']}"))
    cards.append(("You are ready",
                  "Start with Connections: add a connection, then read one value. If something does not work, open Help > Troubleshooting, or run "
                  "Connection doctor / Capture traffic on Network tools. Press F1 on any screen for help about that screen."))
    return cards


def user_guide_markdown():
    """docs/USER-GUIDE.md, generated (tools/gen_user_guide.py). A test fails when the file differs from this."""
    out = ["# ProtoProbe user guide", "", "<!-- generated by tools/gen_user_guide.py from help_content.py: edit help_content.py, not this file -->", "",
           SAFETY, "", "## Where to start", "",
           "1. Connections: add a connection, then Read a Value.", "2. If a read fails: Connection doctor or Capture traffic, and the Troubleshooting section below.",
           "3. Scan for Live Tags, then Scan results, to find tags. Commissioning when you set up a machine.", ""]
    for title, keys in GROUPS:
        out += [f"## {title}", ""]
        for key in keys:
            s = SCREENS[key]
            out += [f"### {s['title']}", "", s["summary"], "", f"**Use it:** {s['use_when']}", ""]
            if s["needs"]:
                out += ["**You need:**"] + [f"- {n}" for n in s["needs"]] + [""]
            out += ["**Steps:**"] + [f"{i}. {t}" for i, t in enumerate(s["steps"], 1)] + [""]
            if s["watch"]:
                out += ["**Watch out:**"] + [f"- {w}" for w in s["watch"]] + [""]
            out += [f"**Can I skip it?** {s['skip']}", ""]
    out += ["## Troubleshooting", ""]
    for symptom, causes, todo in TROUBLESHOOTING:
        out += [f"### {symptom}", "", "Usual causes:"] + [f"- {c}" for c in causes] + ["", "What to do:"] + [f"- {t}" for t in todo] + [""]
    out += ["## Field help", ""] + [f"- **{k}**: {v}" for k, v in FIELD_HELP.items()] + [""]
    out += ["## Keyboard shortcuts", ""] + [f"- **{k}**: {v}" for k, v in SHORTCUTS] + [""]
    return "\n".join(out)
