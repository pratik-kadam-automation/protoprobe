"""ask.py -- answers a typed question from written answers (TOPICS below, comm_faults.TOPICS), error codes (comm_faults.CODES), the PLC guide and the troubleshooting list. No AI, no network.

A wrong answer is worse than none: a question is answered only when its own key words name a topic; otherwise the topics are listed. Typing mistakes are allowed for."""
import difflib
import re

import comm_faults
import glossary
import help_content
import plc_guide
import quick_calc
import where

# (title, key words: the ones that name the topic / the ones that support it, answer lines, screen)
TOPICS = (
    ("Connect a PLC", "connect connection add link setup", "plc start begin new first controller machine",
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
    ("Mitsubishi does not connect", "mitsubishi melsec slmp mc gx", "open settings connect connection answer help fail why problem port fx5u q series not",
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
    ("Read drawings or a PLC program", "drawing drawings pdf scan ocr program project backup symbols ladder", "read file where how signal tag logic",
     ["Files and logs > Project files > Choose folder, pick the files, Read selected files.", "For scanned pages tick Read scans. Handwriting is not read, and a small number can be wrong: check it on the drawing."], "project_files"),
    ("Write a value to the PLC", "write writing force", "control change value plc set can output",
     ["ProtoProbe cannot write to a PLC. It only reads, on purpose.", "Changes are made in the PLC's own software by the machine owner."], ""),
    ("Look at old logs", "log logs history chart graph zoom scatter csv json", "old raw open see draw gateway furnace analyse",
     ["Files and logs > Log lab > Open logs.", "Hover reads the values, the wheel zooms, two clicks compare two moments.", "To make a log:  log NAME 600 5 file.csv"], "log_lab"),
    ("Commission a machine", "commission commissioning prove", "hmi start machine new step how tag ai check",
     ["Commission machine, five steps: questions, readings, review, message, deploy.", "A tag counts as confirmed only after two readings that match the HMI.", "Practice mode shows it all without a PLC."], "commission"),
    ("Send to the gateway", "gateway m300 pusr deploy nodered red flow", "send set setup export import how node use",
     ["1. Prove the tags first: Commission machine, steps 1 to 3.", "2. Step 5 Deploy: gateway screens only, or a Node-RED file.", "3. Help > Gateway setup guide shows each field of the M300."], "commission"),
    ("MQTT", "mqtt broker topic publish subscribe mosquitto", "practice practise test send message connect connection watch see viewer open",
     ["Practise here: Test lab > Start the broker, then MQTT check.", "Watch any broker: Test lab > MQTT viewer.",
      "Send PLC values from this laptop: Tools > Publish from this laptop: broker, port, topic.",
      "A gateway sends by itself: its broker is set in its own Node-RED."], "lab"),
    ("Dashboard or VPN", "dashboard vpn cloud upload server", "send connect not reach open visit",
     ["The dashboard opens only with the VPN connected.", "Visit files are kept on this PC and sent later by themselves.", "Test the link: type  ping  and the dashboard's IP."], "guided"),
    ("OPC UA", "opc opcua scada", "connect read endpoint login server not refused",
     ["1. OPC UA test: type opc.tcp://IP:4840 and press Find endpoints.", "2. Choose the security, type a login if it asks, Connect.", "3. Refused: someone must trust ProtoProbe's certificate on that server."], "opcua_test"),
    ("See the network traffic", "capture wireshark packet traffic", "network see what happen record",
     ["1. Start ProtoProbe with Run as administrator.", "2. Network tools > Capture traffic: Start, do the read, Stop.", "It says in words where the link stops. Report a problem can add those findings without addresses."], "network"),
    ("PLC and Node-RED on one chart", "node red nodered chart graph plot", "compare plc value live show see draw both how lab test",
     ["1. Test lab: Start Modbus TCP, the MQTT broker and Node-RED, then Add as connection.", "2. Live values > Start.", "3. Files and logs > Log lab > Live chart: tick Use ProtoProbe values and Use Node-RED values.",
      "4. Pick the signals to compare in the list. Node-RED's names start with Node-RED.", "It listens to the Test lab's broker on this laptop, not to a real gateway."], "log_lab"),
    ("Save the chart as a picture", "save picture image screenshot png", "chart graph log add attach send report how export",
     ["Files and logs > Log lab > Save > Picture of the chart.", "With a report: Report a problem > Add picture, then Save file makes one zip to send by mail or chat. Send carries the text only."], "log_lab"),
    ("Mitsubishi inputs, outputs, timers and counters", "x y m t c tn ts cn cs input inputs output outputs relay relays timer timers counter counters", "read value tag how number address",
     ["1. Inputs X and outputs Y: set X / Y numbers in the connection: octal on FX5U, hex on Q, L and iQ-R. Data type bit.", "2. Relay M: data type bit for one relay.", "3. Timer T5: TN5 is its value, TS5 its contact (bit). Counter C5: CN5 and CS5.",
      "Long counters (LC) are not read. Compare one input with GX Works first."], "connections"),
    ("EtherNet/IP", "ethernetip", "port plc connect connection read how what",
     ["EtherNet/IP is the protocol of Allen-Bradley Logix, Omron NX and others, on port 44818. It is not the same as a normal Ethernet cable.", "ProtoProbe has no EtherNet/IP reader: it can ping and check the port.",
      "Ways in: the PLC's OPC UA server or Modbus TCP if it has one, a gateway, or an OPC UA server such as Kepware."], "network"),
    ("What ProtoProbe does, and where to start", "protoprobe", "what start begin new help use",
     ["It finds a PLC or meter, reads its values, proves each tag against the HMI, and prepares the gateway. It only reads.", "1. Cable in, laptop in the PLC's network: ask  what IP for my laptop",
      "2. Connections > Add, Test connection, Read a Value.", "3. Live values watches; Log lab draws; Commission machine proves the tags step by step.", "No machine here? Test lab has a practice PLC.",
      "Ask in your own words, or type the PLC's name."], "connections"),
    ("Is it safe for the machine", "safe safety damage harm", "machine plc running connect read stop",
     ["ProtoProbe only reads. It has no way to write to a PLC, so it cannot start, stop or change anything.", "Reading still uses one of the PLC's connections and a little of its time: begin with a few tags, every 2 seconds or slower.",
      "Plugging in a cable, changing PLC settings or downloading CAN stop a machine: the machine owner decides and does that."], ""),
    ("PLC password or locked program", "password locked lock protected knowhow", "plc program block open forgot know",
     ["ProtoProbe does not open protected PLCs or blocks. Ask the machine maker or the plant for the password, the program, or just the tag list.",
      "Without it you can still read: take a value you see on the HMI and use Live values > Find tags with this value, or Connections > Scan for Live Tags."], "connections"),
    ("No tag list and no program", "notags", "plc program tag list backup drawing",
     ["1. Ask the plant or the machine maker for a tag list, a backup or the drawings. Files and logs > Project files reads them.", "2. Nothing at all: Connections > Scan for Live Tags, change one thing on the machine, see what moved.",
      "3. Compare each find with the HMI twice before you trust it."], "connections"),
    ("Save readings to a file (Excel)", "excel export", "save data value read file csv record store",
     ["Type here:  log NAME 600 5 file.csv   (600 seconds, every 5 seconds). NAME is the connection.", "The CSV opens in Excel, and in Files and logs > Log lab."], "console"),
    ("A value does not change", "frozen", "value stuck change update not read",
     ["1. Live values: is it started, and is Quality Good? An error there says why.", "2. Does the HMI's value move at the same moment? If not, the machine is standing still.",
      "3. The HMI moves and this does not: wrong address. Use Find tags with this value."], "live_values"),
    ("Which PLCs it reads", "supported supports compatible", "plc which what all read brand list",
     ["Reads itself: Siemens S7 over Ethernet, Mitsubishi FX5U and Q over Ethernet, anything with Modbus TCP or RTU, OPC UA servers, BACnet/IP.",
      "Does not read: Omron FINS, Allen-Bradley EtherNet/IP, Keyence, Panasonic, FANUC FOCAS, Beckhoff ADS. Use their OPC UA or Modbus, or a gateway.", "Type a PLC's name for its port and settings."], "connections"),
    ("Which cable", "cable cables wire", "which need use type connect",
     ["PLC with Ethernet: a normal network cable, best through the same switch.", "RS485 (meters, drives): a USB to RS485 adapter, A to A and B to B.", "RS232: a USB to RS232 adapter and the PLC maker's own cable.",
      "Type the PLC's name to see which link it has."], ""),
    ("Firewall", "firewall", "windows blocked block port allow problem",
     ["Reading a PLC goes out from this laptop: Windows Firewall normally allows that.", "It matters on the other side: a PC that runs an OPC UA server, a soft PLC or an MQTT broker must allow its port inwards.",
      "A plant firewall between the networks: ask its IT for the PLC's port. Is it open? Network tools > Ports."], "network"),
    ("Node-RED in the Test lab", "nodered", "node red open start run test lab how",
     ["In the Test lab press Start at Node-RED. Its page opens in its own window when it is ready.", "An empty one gets the standard gateway flow, reading the practice PLC. Start Modbus TCP and the MQTT broker too.", "See its values on a chart: Log lab > Live chart > Use Node-RED values."], "lab"),
    ("First visit to a machine", "site visit", "first check what collect machine new",
     ["Site visit lists what to collect: nameplate, PLC label, HMI pages, drawings, alarm list.", "Then Connections: read one value you can see on the HMI.", "Then Commission machine: prove the tags step by step."], "guided"),
    ("Modbus register types", "holding coil coils fc03 fc04", "modbus register input function code difference what is type 3 4",
     ["Coils (read with function 01): on / off, can be outputs.   Discrete inputs (02): on / off, read only.", "Holding registers (03): numbers, 16 bit each, often listed from 40001.   Input registers (04): numbers, read only, often listed from 30001.",
      "Not sure which your device uses? Look in its register list, or try both in Modbus test."], "modbus_test"),
    ("Illegal address or function", "illegal", "modbus address function error exception data",
     ["The link works: the device answered.", "Illegal function (1): choose the other register type (holding 03 or input 04).", "Illegal address (2): that register is not there. Ask for fewer registers, or one address lower: many lists count from 1."], "modbus_test"),
    ("Several PLCs at once", "several multiple", "plc two many same time connect read both",
     ["Yes: add one connection for each PLC, give each its own name, then Live values > Start All reads them together.", "All must be reachable from this laptop's network."], "connections"),
    ("Two devices with the same IP", "duplicate conflict", "ip same two plc address device",
     ["Two devices must never share one IP: answers then come from either one.", "See it: Network tools > Devices, and compare the MAC address on two scans.", "The owner of one device gives it another free address."], "network"),
    ("Edit or remove a connection", "delete remove edit rename", "connection change plc ip wrong",
     ["Connections: click the row, then Edit or Remove. A double-click opens it too.", "It changes only ProtoProbe, never the PLC."], "connections"),
    ("Cycle time", "cycle", "time calculate second part formula how",
     ["Cycle time = time between two good parts of the same kind.", "From a log: Log lab, click the counter's step, then the next one: the time between them is shown.",
      "From a counter: seconds of running / parts made in that time. Leave the stops out."], "log_lab"),
    ("Compare two days or batches", "yesterday batch batches", "compare today day data log heat shift two",
     ["Log lab > Open logs: choose both days' files together.", "Tick Batches: every batch is drawn from the same start, the odd one in red.", "For two moments: click one, then the other, and read the change."], "log_lab"),
    ("Licence or trial", "licence license licenced trial expired activate activation", "machine id key problem file",
     ["Copy the machine ID from the licence window and send it to the owner.", "Press Load licence file with what the owner sends back. It works on that one PC, without internet.", "Your connections and reports stay on the PC."], ""),
    ("Update or version", "update version upgrade latest", "app software new install which how",
     ["The version is at the top left, under the name ProtoProbe.", "Help > Check for updates > Update now. Only the installed Windows app can update itself."], ""),
    ("Does it need internet", "internet offline", "need work without network",
     ["No. Reading PLCs, logs, charts and these answers work without internet.", "Internet is needed for updates and for Set up for me in the Test lab. Sending a report needs the VPN."], ""),
    ("Run as administrator", "administrator admin rights", "run why need capture windows",
     ["Only Capture traffic needs it: close ProtoProbe, right-click its icon > Run as administrator.", "Everything else works without it."], "network"),
    ("Make a report", "pdf", "report make save print site document",
     ["Site report: Site visit > Save site report.", "Chart: Log lab > Save > Picture of the chart.", "Proof of the tags: Commission machine, last step."], "guided"),
    ("Machine, gateway and deployment ID", "deployment_id machine_id gateway_id", "id machine gateway deployment where get",
     ["They come from the dashboard or the gateway's label, not from the PLC.", "Type them in Commission machine > step 1."], "commission"),
    ("Teltonika router", "teltonika rut956 rutc41 rutos", "router setup modbus vpn connect how",
     ["It gives the site a network or VPN, so this laptop can reach the PLC from far away.", "It can also read Modbus and OPC UA devices itself and send the data. It does not read Siemens or Mitsubishi PLCs.", "Its settings are in its own web page."], ""),
    ("Chiller, AHU or HVAC", "chiller ahu hvac boiler compressor", "data read plc controller connect",
     ["Look at its controller's label or manual for one of these:", "BACnet/IP: Connections > Add, BACnet.   BACnet MS/TP: needs a router to BACnet/IP.   Modbus: Modbus test."], "connections"),
    ("The machine stopped", "stopped", "machine plc after connect alarm fault",
     ["Press Stop All on Connections and tell the machine owner now. They decide about restarting: do not reset or start anything yourself.", "ProtoProbe has no write, so it cannot have sent a stop. Still check what changed at that moment:",
      "1. A cable or switch that was moved. 2. The laptop given an IP that a device already uses: unplug the laptop. 3. A very busy PLC or a used-up connection.", "Write down the time and the alarm text on the HMI before anyone clears it."], "connections"),
    ("All values are zero", "zero zeros", "value tag read show all connected plc",
     ["The link works, so look at the address.", "1. Does the HMI show something else than 0 at this moment? A standing machine is often all zero.", "2. Right area and number? Take one value from the HMI and use Live values > Find tags with this value.",
      "3. Modbus: try the other register type (holding 03 / input 04) and one address lower."], "live_values"),
    ("COM port", "comport", "com port usb serial driver rs485 adapter access denied show which",
     ["Type  com  here: it lists the ports with their names. The USB adapter is chosen by itself in Modbus test.", "Not there: another USB socket, or the adapter's driver is missing.", "Access denied: another program has it open. Close that program, or unplug the adapter and plug it in again."], "modbus_test"),
    ("How often it reads", "polling interval", "time fast read second change value how",
     ["Each connection has its own time between reads, in the Every column on Connections (2 seconds to begin with).", "Shorter loads the PLC more. Signals shorter than a second: ask  fast signals"], "connections"),
    ("Look of the app", "colour color theme font dark", "change chart app text size small mode light",
     ["Settings: colour scheme, typeface and window transparency."], "settings"),
    ("Save or open your work", "workspace", "save load open project old laptop share",
     ["File > Save workspace as keeps the connections and their tags in one file.", "File > Open workspace loads it, also on another laptop with ProtoProbe. It holds PLC addresses: share it only with people of that site."], ""),
    ("Work on the PLC's program", "upload download convert", "plc program ladder make write backup take structured text",
     ["ProtoProbe does not make, upload or download PLC programs. That is done in the maker's software (TIA Portal, GX Works ...) by the machine owner.", "It can read an exported backup, tag list or drawing: Files and logs > Project files."], "project_files"),
    ("AI check of the tags", "ai", "tag check wrong answer dashboard",
     ["The AI on the dashboard only suggests. You confirm a tag, by comparing it with the HMI.", "A wrong suggestion: leave it unconfirmed and write what the HMI shows. These answers here are not from an AI."], "commission"),
    ("PROFINET and PROFIBUS", "profinet profibus", "read can connect connection port plc protoprobe how",
     ["ProtoProbe does not read PROFINET or PROFIBUS: they link the PLC to its drives and I/O.", "Read the PLC itself instead: a Siemens PLC over Ethernet, port 102, or its OPC UA server."], "connections"),
    ("Modbus address is off by one", "offbyone 40001 30001", "register registers address modbus number wrong start plc",
     ["Many lists count from 1, Modbus itself counts from 0.", "40001 in a list = address 0 of the holding registers (03). 30001 = address 0 of the input registers (04).",
      "Modbus test: read a value you know from the HMI, then try one address lower."], "modbus_test"),
    ("Historian", "historian", "aveva wonderware data read connect connection",
     ["I have no settings for a historian. Ask its owner for one of these:", "1. An OPC UA server: OPC UA test.", "2. A CSV export with a time column: Files and logs > Log lab > Open logs."], "log_lab"),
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
     ["Files and logs > Log lab > Logbook / OEE.", "1. Open the log of that day, or press Live chart.", "2. Type, paste or open the logbook: on time, off time, then any numbers. Set the date of the first row.",
      "3. Compare. The signals that tell the same story come first; Next difference shows where they do not agree.", "4. Choose Running, Count and Reject for the OEE figures. The match is a measurement: you decide."], "log_lab"),
    ("OEE", "oee availability performance quality", "calculate formula tag need signal count how",
     ["OEE = Availability x Performance x Quality", "Availability = run time / planned time. Performance = ideal cycle time x parts / run time. Quality = good parts / all parts.", "It needs three signals: running (yes / no), a part count, and if possible a reject count.", "Tools > OEE config: choose the tag for each, and the ideal cycle time.", "Not sure which signal is which: Files and logs > Log lab > Logbook / OEE compares them with the operator's logbook."], "oee"),
    ("Report a problem", "report bug support crash", "problem send help tell owner error how",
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
            "hai hain ho hota raha rahi rahe kya ka ki ke ko se me mein aa jo ye yeh wo mera mere karo kare karna kar karu kaise kese chahiye bhai sir please pls plz u r ur coming going showing it's its "
            "about after could gettng getting got never worked would we hello hi".split())
SAME = {"nahi": "not", "nahin": "not", "nhi": "not", "galat": "wrong", "kahan": "where", "kaha": "where", "pata": "know", "incorrect": "wrong", "communicating": "connect", "comunicating": "connect", "disconnected": "disconnect",
        "connecting": "connect", "connected": "connect", "connects": "connect", "communicate": "connect", "communication": "connect", "values": "value", "tags": "tag", "plcs": "plc", "logs": "log",
        "reading": "read", "reads": "read", "readings": "read", "don't": "not", "dont": "not", "doesn't": "not", "doesnt": "not", "cannot": "not", "cant": "not", "can't": "not", "no": "not",
        "isn't": "not", "isnt": "not", "won't": "not", "wont": "not", "answers": "answer", "answering": "answer", "respond": "answer", "response": "answer", "issue": "problem", "error": "fail",
        "failed": "fail", "failing": "fail", "fault": "fail", "drives": "drive", "servos": "servo", "signals": "signal", "devices": "device", "blocks": "block", "ethernet": "network", "wifi": "network", "graphs": "graph", "charts": "chart"}


# everyday words: known, so that they are never "corrected" to a maker's name
ENGLISH = set("able again always because before best better brand change changes changing cheap check clear close closed correct cost damage different each every first frozen good great hang harm last later less list long maker many more most "
              "much need needs never next nothing often only other over price same screen second seen slow software some start started stop stopped stuck such sure take taken than thing things think time times today update updating "
              "user very weather week while white word work working works write years yellow your joke money stock price reject rejects scrap battery human person people match cricket running safe supported show shows showing online offline between negative".split())
# short or odd spellings a letter comparison does not catch
TYPOS = {"lenz": "lenze", "fx5": "fx5u", "conn": "connect", "comm": "connect", "temp": "temperature", "pls": "please", "alen": "allen", "bradly": "bradley", "omran": "omron", "semens": "siemens", "simens": "siemens", "seimens": "siemens", "intuch": "intouch", "putget": "put get", "modbuss": "modbus", "conect": "connect", "recieve": "receive"}
# how people put it -> the topic. Looked at before the word count; the text has its spelling corrected and not / connect / read / value in one form.
PHRASES = tuple((re.compile(rx), title) for rx, title in (
    (r"^(help( me)?|plc)$|what (is|does) (a )?(this|protoprobe|plc)( (app|software|tool|program))?( for| do)?$|what can (you|it|this|protoprobe) do|^who are you|what (is )?this (app|software|tool)|^(from )?where (do |should |can )?i (start|begin)|\bi am new\b|^how (to|do i) start$|new (user|engineer)",
     "What ProtoProbe does, and where to start"),
    (r"^(the |my |this )?(app|software|protoprobe|program)\b.*\b(hang|hangs|hung|crash\w*|froze|frozen)\b", "Report a problem"),
    (r"\b(stop|stopped|tripped|hang|hung|hangs|crash|crashed|froze|frozen)\b.*\b(after|when|because)\b.*\b(connect\w*|read\w*|plug\w*|scan\w*|protoprobe|laptop)\b|\b(after|when)\b.*\b(connect|read|plug)\w*\b.*\b(stop|stopped|tripped)\b", "The machine stopped"),
    (r"\bwrite\b.*\b(bit|value|tag|data|plc)\b", "Write a value to the PLC"),
    (r"(ok|fine|connect)\b.*\b(no|without) (value|data|tag)", "A value does not change"),
    (r"(yesterday|before|earlier)\b.*\bwork\w*\b.*\b(not|stopped)\b", "No answer from a PLC"),
    (r"weigh\w* (scale|machine)|\bscanner\b.*\brs232|\b(ups|solar|inverter)\b.*\b(modbus|read|data)", "Modbus over RS485"),
    (r"\bphoto", "First visit to a machine"),
    (r"\b10+ ?x\b", "Wrong or strange number"),
    (r"\b(confirm|prove|verify)\b.*\btag|\btag\b.*\b(right|correct)\b", "Commission a machine"),
    (r"(export|save|print)\b.*\b(chart|graph)\b", "Save the chart as a picture"),
    (r"\bgateway\b.*\bnot\b", "Send to the gateway"),
    (r"\b655\d\d\b", "Wrong or strange number"),
    (r"(can|could) (it|this|protoprobe|i)\b.*\bcontrol\b", "Write a value to the PLC"),
    (r"(should|must|need|have to)\b.*\bstop\b.*\b(plc|machine)", "Is it safe for the machine"),
    (r"\ball zeros?\b.*value.*\bzeros?\b|\bzeros? value|show\w* (0|zeros?)\b", "All values are zero"),
    (r"\bcom ?port|\busb\b.*\b(driver|not)\b|\bcom\d+\b", "COM port"),
    (r"\b(polling|poll|interval)\b.*\b(time|change|set|fast|slow)|how (fast|often)\b.*\bread", "How often it reads"),
    (r"\b(colou?r|theme|font|dark mode|light mode)\b", "Look of the app"),
    (r"(save|load|open|share|copy)\b.*\b(project|workspace|work|other laptop|setting)|workspace", "Save or open your work"),
    (r"(make|write|convert|download|upload|edit|take|create)\b.*\b(plc|ladder|structured)\b.*|(download|upload)\b.*\bprogram", "Work on the PLC's program"),
    (r"\bai\b", "AI check of the tags"),
    (r"(voltage|current|temperature|pressure|frequency|speed|kw|level)\b show\w* \d{3,}", "Wrong or strange number"),
    (r"\b(reject|rejects|scrap)\b", "OEE"),
    (r"\b(safe|damage|harm)\b|(will|can|does|could) (this|it|protoprobe|software|the|app)\b.*\b(stop|disturb|trip|affect)\b", "Is it safe for the machine"),
    (r"\b(on|off|start|stop|run|open|close|change|set|control|reset)\b (the |a )?(motor|pump|valve|machine|heater|value|setpoint)\b.*\b(from (this|here)|with this|in (the )?plc)\b", "Write a value to the PLC"),
    (r"\bpassword\b(?!.*\b(saved?|stored?)\b)|(?<!is )\bknow-?how\b|(program|plc|block) (is )?(locked|protected)|unlock", "PLC password or locked program"),
    (r"\b(no|not|without|lost)\b( have| got)? (a |the |any |plc )*(program|backup|tag list|drawing|tag|list)\b", "No tag list and no program"),
    (r"\btimes (more|less|bigger|higher|lower|smaller)|\btoo (big|high|low|small|large)\b|value.* negative|negative value|\bminus\b|\b\d+ (but|and|in|on)( the)? hmi|hmi \d+ but", "Wrong or strange number"),
    (r"(value|data|read|tag).*\b(stuck|frozen)\b|(value|data|read|tag).*not (chang|updat|refresh|mov)", "A value does not change"),
    (r"\bnot (talk|talking|ping|pinging|detect|detected|found|find|visible|show)\b|\bnot (give|giving|get|getting|send|sending)\b.*\b(data|value)", "No answer from a PLC"),
    (r"(what|which)\b.*\b(holding|input|coil|discrete)\b.*register|register type|function code|holding register", "Modbus register types"),
    (r"\b(two|both|2|3|many|several|multiple|more)\b.*\b(plc|machine|connect|device)s?\b.*\b(same ip|one ip)|same ip", "Two devices with the same IP"),
    (r"\b(two|2|3|many|several|multiple|more)\b (plc|machine|device)s?\b", "Several PLCs at once"),
    (r"(what|which)\b.*\b(ip|address)\b.*\b(laptop|pc|computer)|ip .*\b(laptop|pc)\b.*(put|give|set)|\b(put|give|set)\b.*\bin (my |the )?(laptop|pc)", "Set the laptop's IP"),
    (r"\b(add|new|start)\b.*\bmachine\b", "Commission a machine"),
    (r"\blive (chart|graph|trend|plot)", "PLC and Node-RED on one chart"),
    (r"\b(today|yesterday|two days|last week|day)\b.*\b(compare|difference|today|yesterday)|compare .*\b(day|days|shift|batch|heat|today)", "Compare two days or batches"),
    (r"\b(machine|gateway|deployment) id\b", "Machine, gateway and deployment ID"),
    (r"\b(report|pdf)\b.*\b(make|print|banaye|create|generate)|\b(make|print|create|generate)\b.*\breport", "Make a report"),
    (r"comes and goes|again and again|after (some|a few|few) (time|minute|hour)|\b(connect|link)\b.*\b(lost|breaks?|cuts?)\b", "Connected, then it drops"),
    (r"\b(opc|opcua)\b.*\brefused", "OPC UA"),
    (r"not( coming)? online|\boffline\b", "No answer from a PLC"),
    (r"(excel|save|store|record|export)\b.*\b(data|value|read|file|excel)|^excel\b.*\b(data|value)", "Save readings to a file (Excel)"),
    (r"open .*\b(old|data|csv)\b.*\bfile|open .*\bcsv\b", "Look at old logs"),
    (r"\b(app|software|protoprobe|tool|window)\b.*\b(hang|hangs|hung|crash|crashes|freezes?|slow|stuck|not (work|working|open|opening))\b|send (the |this |an )?(fail|error|problem|screenshot)", "Report a problem"),
    (r"(which|what|all|how many)\b.*\b(plc|brand|make)s?\b.*\b(support|supported|supports|compatible|it can read|can it read|work with)", "Which PLCs it reads"),
    (r"(without|no|need|needs)\b.*\binternet", "Does it need internet"),
    (r"wireshark|pcap", "See the network traffic"),
    (r"(without|no) (a |any |the )?(machine|plc|hardware)\b.*\b(test|learn|try|practi[cs]e)|\b(test|learn|try|practi[cs]e)\b.*\b(without|no|not) (a |any |the )?(machine|plc|hardware)", "Practise without a PLC"),
    (r"(which|what|best|suggest)\b.*\b(chart|graph)\b", "Which chart"),
    (r"\b(kwh|power|energy|data|value|read)\b.* from (the |a |my )?(energy )?meter", "Modbus over RS485"),
    (r"node red.*\b(open|start|run)\b|\b(open|start|run)\b.*node red", "Node-RED in the Test lab"),
    (r"\b(first|check)\b.*\bsite\b|\bsite\b.*\bfirst\b", "First visit to a machine"),
))
# a question with a maker's or a model's name keeps the maker's own answer, except for these
ANYWAY = ("The machine stopped", "All values are zero", "Work on the PLC's program", "Two devices with the same IP", "Modbus register types", "Set the laptop's IP", "Machine, gateway and deployment ID", "Is it safe for the machine", "Write a value to the PLC", "PLC password or locked program", "Connected, then it drops", "Wrong or strange number", "A value does not change", "OPC UA", "Save readings to a file (Excel)")


def fixed(text, known):
    """The whole question with the spelling put right and the words people mix up in one form."""
    out = []
    for w in re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower()):
        w = TYPOS.get(w, w)
        if known and w not in known and len(w) >= 5 and w.isalpha():
            w = (difflib.get_close_matches(w, [k for k in known if len(k) >= 5], 1, 0.8) or [w])[0]
        out.append("no" if w == "no" else {"i'm": "i am", "what's": "what is"}.get(w) or SAME.get(w, w))
    return " ".join(out)


def words(text, known=()):
    """The telling words of a text. known: the vocabulary a mistyped word is corrected to."""
    text = re.sub(r"put\s*(/|and|&)?\s*get", "put get", text.lower())
    text = re.sub(r"\bopc[\s-]*ua\b", "opcua", text)
    text = re.sub(r"\bethernet\s*/\s*ip\b", "ethernetip", text)
    text = re.sub(r"\boff[\s-]by[\s-](one|1)\b", "offbyone", text)
    text = re.sub(r"\bge[\s-]+fanuc\b", "ge", text)                        # the PLC; FANUC alone is the CNC
    text = re.sub(r"\bemerson[\s-]+deltav\b", "deltav", text)             # a control system, not a PACSystems PLC
    text = re.sub(r"\bdelta[\s-]+as\b", "delta as200", text)
    text = re.sub(r"\bdelta[\s-]+ah\b", "delta ah500", text)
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
            p = TYPOS.get(p, p)
            if " " in p:
                out += p.split()
                continue
            p = SAME.get(p, p)
            if p in SMALL:
                continue
            if known and p not in known and len(p) >= 5 and p.isalpha():
                p = (difflib.get_close_matches(p, [k for k in known if len(k) >= 5], 1, 0.8) or [p])[0]
                p = SAME.get(p, p)
                if p in SMALL:
                    continue
            out.append(p)
    return out


# other words people use for a screen (besides its key and its title)
SCREEN_WORDS = {"publish": "output", "publish from this laptop": "output", "output json": "output", "lab": "lab", "simulator": "lab", "practice plc": "lab", "mqtt viewer": "lab", "logs": "log_lab",
                "chart": "log_lab", "ip scanner": "network", "scanner": "network", "ports": "network", "modbus": "modbus_test", "modscan": "modbus_test", "opc ua": "opcua_test", "opcua": "opcua_test",
                "visit": "guided", "commission machine": "commission", "sent data": "send_check", "check sent data": "send_check", "payload": "send_check", "webhook": "send_check", "check payload": "send_check", "commission": "commission", "drawings": "project_files", "files": "project_files", "tools": "output", "crosswalk": "crosswalk",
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
    known = set(SMALL) | MAKERS | ENGLISH | set(SAME)
    for title, main, more, _lines, _key in TOPICS:
        known |= set((main + " " + more).split())
    for p in plc_guide.PLCS:
        known |= set(words(p.name + " " + p.words))
    return known


# words in the guide's rows that do not name a maker or a model
GENERIC = set("ethernetip any plc or drive drives with modbus energy meter opcua server hmi newer scada building controller series controllers controls other device devices block remote io pid temperature motion motor servo vfd robot robots universal inverter safety easy "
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
    maker = next((m for m in ("Mitsubishi", "Siemens") if m.lower() in asked), "")
    for p in plc_guide.PLCS:
        if maker and not p.name.startswith(maker):                             # "mitsubishi input X20" is not a B&R X20
            continue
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
COMMAND_TEXT = ["Use the commands", "Type them in the line below; they only read.", "scan   ip   ports IP   doctor NAME   status   list   read NAME   ping IP   check NAME   log NAME 600 5   open SCREEN", "help  shows all of them. Stop ends a long one, the up arrow brings back the last line.",
                "Or say it in your own words:  scan my network   read all tags of press   why is press not connecting"]


def _unknown(question, known):
    """A word that looks like the maker's name in 'connect ACME plc': not in any list here."""
    m = re.search(r"\b(?:connect(?:ing)?(?: to)?|read(?: from)?|for|from|my|an?|the)\s+(?:an?\s+|the\s+|my\s+)?([a-z][a-z0-9-]{2,})\s+(?:[a-z0-9-]+\s+)?(?:plc|cnc|drive|vfd|servo|controller|meter|hmi|robot)\b", question.lower())
    m = m or re.match(r"\s*([a-z][a-z0-9-]{2,}) (?:plc|cnc|drive|vfd|servo|controller)\b", question.lower())
    word = m.group(1) if m else ""
    return word if word and word not in known and SAME.get(word, word) not in known and not difflib.get_close_matches(word, [k for k in known if len(k) > 3], 1, 0.84) else ""


def _topic_text(title):
    _t, _m, _w, lines, key = next(t for t in TOPICS if t[0] == title)
    return "\n".join([title] + lines), key


def answer(question, places=()):
    """-> (text, screen key or ""). places: what the running app shows (where.collect), for 'where is ...'."""
    sum_ = quick_calc.answer(question)
    if sum_:
        return sum_, ""
    codes = comm_faults.find(question)
    if codes:
        return comm_faults.text_of(codes), ""
    word = glossary.find(question)
    if word:
        return f"{word[0]}: {word[1]}", ""
    known = _vocabulary()
    plain_text = fixed(question, known)
    meant_topic = next((title for rx, title in PHRASES if rx.search(plain_text)), "")
    if meant_topic.startswith("What ProtoProbe") and not re.match(r"\s*where (is|are)\b", question.lower()):
        return _topic_text(meant_topic)
    if where.asks(question) and (not meant_topic or re.match(r"\s*where (is|are)\b", question.lower())):      # "where is ..." is about a button first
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
            return where.place_text(found), "" if found[0].key.startswith("menu:") else found[0].key
        meant = find_screen(name, list(help_content.SCREENS)) if name and re.search(r"how (to|do i|can i) use|what (is|does)|explain|screen|page|tab", question.lower()) and not set(name.split()) & set(words(" ".join(p.name for p in plc_guide.PLCS))) - GENERIC else None
        if meant:
            return where.screen_text(meant), meant
    if COMMANDS.search(question.lower()):
        return "\n".join(COMMAND_TEXT), ""
    code = re.search(r"\b(f\d{4,5}|al\.?[0-9a-f]{2}|e\d{2,4}|0x[0-9a-f]{2,8})\b", question.lower())
    if code and re.search(r"fault|alarm|error|code|trip", question.lower()):
        return (f"I do not have the code {code.group(1).upper()}.\nLook it up in the manual of that exact drive or PLC, in the list of faults or alarms."
                "\nFor the communication settings, type the name of the drive or PLC without the code."), ""
    asked = set(words(question, known))
    if not asked:
        return "Type a question, for example: how do I connect an S7-1200", ""
    row = _plc(asked, question)
    if meant_topic and (not row or meant_topic in ANYWAY):
        return _topic_text(meant_topic)
    scored = []
    for i, (title, main, more, lines, key) in enumerate(TOPICS):
        strong, weak = set(main.split()) & asked, set(more.split()) & asked
        if title == "Connect a PLC" and asked & {"not", "problem", "fail"}:
            continue                                                           # it does not connect: the checks, not the first steps
        if title == "Report a problem" and "connect" in asked and "report" not in asked:
            continue
        if title.startswith("Mitsubishi inputs") and not (asked & {"mitsubishi", "melsec", "slmp", "gx"} or row and row.name.startswith("Mitsubishi")):
            continue                                                           # other makers have inputs and timers too
        if title == "PLC and Node-RED on one chart" and not ("red" in strong or "nodered" in strong) or title == "PLC and Node-RED on one chart" and not strong & {"chart", "graph", "plot"} or title == "Save the chart as a picture" and strong == {"save"}:
            continue                                                           # half of it is another topic
        if strong:
            share = (len(strong) + len(weak)) / len(asked)                     # how much of the question this topic explains
            scored.append((3 * len(strong) + len(weak) + 2 * share, -i))
    maker = asked & MAKERS
    stranger = "" if row or maker else _unknown(question, known)
    if not row and not maker and not stranger and re.search(r"\b(brand|manufacturer)\b", question.lower()):
        stranger = "this brand"
    if (maker and not row) or stranger:
        return "\n".join([(stranger or sorted(maker)[0]).capitalize()] + ANY_PLC), "connections"
    hits = sorted(scored, reverse=True)
    if not hits and "connect" in asked and not row:
        hits = [(9, -next(i for i, t in enumerate(TOPICS) if t[0] == "No answer from a PLC"))]
    top = TOPICS[-hits[0][1]] if hits else None
    if row and not (top and hits[0][0] >= 3.5 and set(top[1].split()) & asked - {"connect", "connection", "plc", "siemens", "s7", "tia", "mitsubishi", "melsec", "read", "value", "port", "modbus", "meter", "add", "setup", "register", "registers", "address", "tag"} - set(words(row.name + " " + row.words))):
        text = "\n".join(plc_guide.lines(row))
        family = next((t for start, t in FAMILY if row.name.startswith(start)), "")
        extra = next((t for t in TOPICS if t[0] == family), None)
        others = _others(row, asked)
        if others:
            text += "\n  Other types here (type the name): " + "; ".join(others[:6])
        if extra:
            text += "\n\n" + "\n".join([extra[0]] + extra[3])
        return text, "connections"
    if top is None or hits[0][0] < 3.5:
        port = re.search(r"\bport\D{0,12}(\d{2,5})\b", question.lower())
        uses = [p.name for p in plc_guide.PLCS if port and re.search(rf"\b{port.group(1)}\b", p.port)]
        if uses:
            return f"Port {port.group(1)} is used by: " + "; ".join(uses[:8]) + "\nIs it open? Network tools > Ports.", "network"
        trouble = [t for t, _c, _f in help_content.TROUBLESHOOTING if len(set(words(t)) & asked) >= 2]
        near = sorted(((len((set((m + " " + w).split())) & asked), -i) for i, (_t, m, w, _l, _k) in enumerate(TOPICS)), reverse=True)
        near = [TOPICS[-i][0] for n, i in near[:4] if n]
        if near:
            return ("I have no written answer for that. Did you mean one of these? Type its name:\n  " + "\n  ".join(near)
                    + "\nOr say it in other words: the PLC's name and what goes wrong.\nStill stuck? Press Report a problem."), ""
        return ("I have no written answer for that. I can answer about:\n  " + "\n  ".join(t[0] for t in TOPICS)
                + ("\nHelp (F1) also has: " + "; ".join(trouble[:3]) if trouble else "") + "\nStill stuck? Press Report a problem."), ""
    title, _m, _w, lines, key = top
    text = "\n".join([title] + lines)
    others = [TOPICS[-i][0] for s, i in hits[1:3] if s >= 0.7 * hits[0][0]]
    if others:
        text += "\nSee also: " + ", ".join(others)
    return text, key
