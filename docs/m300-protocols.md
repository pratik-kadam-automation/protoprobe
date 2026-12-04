# What the gateway offers per protocol (reference for ProtoProbe)

The PUSR M300 gateway (WukongEdge firmware V1.1.90) reads a PLC through "data points". Its *Add node* dialog shows, per protocol, which register types it knows.
This file records those lists as the owner saw them on 2026-11-19, so that ProtoProbe can offer the same protocols and the same names, and what ProtoProbe proves
will also work on the gateway. Source: screenshots of the dialog, nothing else. **Nothing here is a verified address map: take real addresses from the PLC manual.**
No client, site, machine or network names belong in this file (the repository is public).

## The dialog (all protocols)
Node name (required), Node desc, **Register** (a register flag, a number, and a green preview such as `00001(bit)` or `X0(bit)`), a data-type list, Read/Write,
Acquisition formula, Control formula, **Timeout** (default 2000 ms), Unit.

### Fields below the register, and the data-type list (seen 2026-12-04, FX3U_ADP_TCP, a register `R`)
After the register the dialog has: **Data Type**, **Decimal Number** (a dropdown), **Read Write Status** (radio), **Priority** (dropdown), Acquisition formula, Control formula, Timeout (2000 ms), Unit. The green preview names the type the register will be read as (`R0(ushort)`).
The **Data Type list** for a 16-bit register had five entries: **16 Bit Unsigned, 16 Bit Signed, 32 Bit Unsigned, 32 Bit Signed, 32 Bit Float**. No 64-bit, string or boolean entry was in that list (a bit register such as `X` probably has a different list: not seen). This matches the types ProtoProbe already decodes (uint16, int16, uint32, int32, float32). The meaning of **Priority** and **Decimal Number** was not shown; the byte or word order of 32-bit values on a serial/Ethernet PLC was not shown either.

### The slave form for a TCP device (Edit window, seen 2026-12-04, FX3U_ADP_TCP)
Fields, all required: **Slave Name**, **Slave Description** (optional), **Acquisition protocol** (greyed out in Edit: the protocol cannot be changed after the slave is created), **Polling interval** (ms; the unset value showed `0`), **Merge acquisition** (Open / Close: Open was selected; presumably it reads neighbouring registers in one request, the page does not say), **Slave switch** (on/off), **IP** and **Port** (unset values showed `-` and `0`). No rack/slot, station or byte-order field appears for this protocol. The serial slave form was not seen; the S7 slave form (rack/slot) was not seen.

### The slave form for S7-300 and S7-400 (Add window, seen 2026-12-04)
Same fields as the TCP form above (name, description, acquisition protocol, polling interval, merge acquisition, slave switch, IP, port; the port field showed **102**, the standard S7 port) with a difference between the two:
- **S7-300:** no more fields. There is **no rack or slot field**, so the gateway presumably uses fixed values for this protocol (not stated on the page).
- **S7-400:** two more required fields, **Frame** (value shown `0`) and **CPU slot** (value shown `3`). "Frame" is almost certainly the rack number (Siemens calls the S7-400 rack a "frame" in some tools): a reading from the labels, not stated. A CPU in an S7-400 often sits in slot 3, which fits the value shown.
- **S7_1200 and S7_1500** (seen 2026-12-04, two screenshots): the same as S7-300: name, description, protocol, polling interval, merge acquisition, slave switch, IP, port (102), and **no rack or slot field**. So of the four S7 entries only S7-400 asks for a frame and a CPU slot. ProtoProbe's S7 connection takes rack and slot (default 0 and 1); for an S7-400 the slot is usually not 1, so the field matters there.

### The slave form for a serial device (reported by the owner, 2026-12-04, no screenshot)
The owner reports that a serial slave's form holds **no serial settings** (no baud, parity, station number): the form is just the common fields. So the serial line itself (UART1 / UART2, baud, parity, stop bits) must be set on another gateway page, which has not been seen. Not verified from a screenshot.

### Serial Port page (Edge Gateway > Serial Port, seen 2026-12-04)
The serial line is set here, not in the slave form. A list on the left has **UART01** and **UART02**; each has **Basic settings**: **Baud Rate** (showed 9600), **Data Bit** (8), **Stop Bit** (1), **Parity Bit** (NONE), all dropdowns, and an **apply** button (greyed until something changes). The dropdown choices were not opened, and no RS-232 / RS-485 choice appears on this page (the port type is probably fixed by the hardware: unconfirmed). A serial slave's **Data Sources** (UART1 / UART2 on its card) says which of the two it uses, so a serial PLC needs: set the UART here to match the PLC, then add the slave and its nodes.
The left menu shows the structure: Edge Mode, Extension IO, IO Module, Data Point, Protocol, and **Edge Gateway** with Serial Port, **Links**, **Reporting**, **Linkage Control**. Links, Reporting and Linkage Control were not seen.

### Reporting page (Edge Gateway > Reporting, firmware V1.1.90, seen 2026-12-04)
This is the cloud side: what the gateway sends and how often. Buttons **New / Import / Export** above a list of reporting rules (one rule was shown); a rule has **Data Reporting rules** and a **Node Table** (Add / Delete) below. Fields of a rule (the real names, topic and IDs on the screenshot are NOT recorded here: the repository is public; the layout is written with placeholders):
| Field | What the page showed |
|---|---|
| Up channel | which **Link** it sends through (for example `Link-1`) |
| Public topic | the MQTT topic: of the shape `<root>/<deployment id>/<gateway id>/data` (for example `<root>/DP_ACME_001/GW_ACME_001_000001/data`) |
| interval reporting | switch (was off) |
| periodic reporting | switch (was **on**) |
| Reporting cycle time | a number (was `30`; the unit was not shown, presumably seconds) |
| Data change reporting | switch (was off) |
| report regularly | switch (was off) |
| Reporting data format | `Primitive data type` (other choices not seen) |
| Reporting Template | a JSON text: `deployment_id`, `gateway_id`, `machine_id`, then a `data` object mapping each name to itself (`"<tag name>": "<tag name>"`, the node's name stands in for its value) |
So the gateway fills a template with the node values and publishes it every cycle (here every 30 s, periodic). The template's top-level keys (`deployment_id`, `gateway_id`, `machine_id`, `data`) are the same layout ProtoProbe's Output screen produces ("Use the commissioning layout"); whether a `timestamp` key is also in the template was not visible (the box scrolls). **For the data-use estimate:** the cycle time (30), the topic length and the template give the PUBLISH size and the rate, so the estimate can be checked against this page and the dashboard's measured figure; the **Links** page gives keep-alive 60 s and TLS 1.2 (see below); the QoS is on the Publish settings tab, not seen.
The **Json** protocol page was seen again (Protocol > Json: switch on, an empty **Data Control** table with Add, and the downlink template text with `rw_prot`, `Ver`, `dir`, `id`, `r_data` and `w_data`, as in the table above; example values `Ver` 1.0.1, `dir` down, `id` 12345). The downlink side (`w_data`) can write: ProtoProbe never uses it (rule 5).

### Data Point page, the Reporting Node Table and Linkage Control (seen 2026-12-04, three screenshots; tag names, slave names and meter values are NOT recorded: public repo)
- **Data Point > List of slave points** (the page of slave cards; each card shows the slave's name, its data source `UART1` / `UART2` and protocol, with Edit / Delete). Under the cards, a table with a search box ("Point Screen") and **Add / Delete**; columns: ID, Node name, **Data Type**, **Decimal Number** (showed `3`), **Address**, Read Write Status (`Only Read`), **Priority** (`Level 0`), Timeout (ms, `2000`), **Data** (the live value the gateway just read), Acquisition formula, Control formula, Node desc (empty `--`), Operation (Edit / Delete). A banner says the gateway must be **rebooted after all settings are complete**.
- **The data type carries the byte order in its name**: the type shown was **`32 Bit Float(CD AB)`**. So the Data Type list is longer than the five plain entries seen in a 16-bit register's dropdown: for a 32-bit value the order of the two 16-bit words is part of the choice (`CD AB`; others such as `AB CD` presumably exist: not seen). This is the same idea as ProtoProbe's word-order choice (ABCD, CDAB, BADC, DCBA) in the Modbus test screen; the gateway's text puts a space between the letters.
- **Address** of a Modbus node was shown as two parts, a register flag and a number: `4 0224` = flag `4` (holding registers, from the Modbus table above) and number `0224`. The gateway's own numbers are written with leading zeros and counted as the Modbus table describes (from 1 or 0 not verified): convert deliberately.
- **Reporting > Node Table:** the list of nodes that go into the report. The owner says it is simply the data tags chosen in Data Point. Columns: ID, Node name, Slave Name, Data Type, Read Write Status, Operation (Delete). A node is added with **Add**.
- **Linkage Control > Add Linkage Event** (the page that triggers an action from a value): Event Name, Enable, **Minus Trigger Interval** (ms, `1000`), **Trigger condition** (dropdown with a help mark, not opened), **Trigger mode** (`All point match the conditions`; the other choices not seen), **Upper Threshold Limit** and **Lower Threshold Limit**, and an **Execution Action** list of four check boxes: **DO Action** (switch an output), **Write bit** (write to a device), **Reporting**, **SMS**. DO Action and Write bit are writes: ProtoProbe never uses them (rule 5); the owner's choice whether to use them on a gateway is not ProtoProbe's.

### Links page (Edge Gateway > Links, firmware V1.1.90, seen 2026-12-04, Basic settings tab)
The connection to the cloud. A list on the left has **Link-1** and **Link-2** (each with its own on/off switch); each link has three tabs, **Basic settings**, **Publish settings** and **Subscribe settings** (the last two were not seen). A banner says the changes take effect **only after the gateway is rebooted**. The broker address and the client ID on the screenshot are NOT recorded (public repo); the rest is:
| Field | Seen |
|---|---|
| Communication Protocol | `MQTT` (other choices not opened; the vendor diagram lists AWS IoT, ONENET and Huawei Cloud as targets) |
| Protocol Select | `MQTT-3.1.1` |
| Remote Server Address | a broker host name (here an AWS IoT Core endpoint of the form `<id>-ats.iot.<region>.amazonaws.com`) |
| Client ID | a text field; on the gateway seen it was the **gateway ID** (`GW_<client>_<site>_<number>` style) |
| Remote Port | `8883` (MQTT over TLS) |
| Heartbeat time | `60` s (this is the MQTT keep-alive) |
| Reconnection Internal [sic] | `10` s |
| Clean Session | on |
| Connection verification | off (probably a user name / password check: not shown) |
| Enable Last Will | off |
| SSL Protocol | `TLS1.2` (dropdown) |
| Authentication Mode | `Self signed certificate` (dropdown; other choices not opened) |
| CA File, Client Certificate File, Client Key File | three files uploaded to the gateway, each shown with its stored path under a per-link folder on the gateway (`.../channel/link1/mqtt/`) and a green tick |
| Enable Host Name | off |
| Report Cache Data | off (so, presumably, readings are not kept and re-sent after a lost connection: not stated) |
- **Publish settings tab** (seen 2026-12-04): a table with **Add / Delete** and the columns ID, **topic**, **QOS**, **message retained** [sic: "mssage retained" on the page], Description, Operation (Edit / Delete), and an **apply** button. One row was shown: the topic is the same `<root>/<deployment id>/<gateway id>/data` shape as the Reporting rule (real value not recorded), **QOS = `QOS0`**, **not retained**, no description.
- **Subscribe settings tab** (seen): the same table without the retained column (ID, topic, QOS, Description, Operation) and **"No data yet"**: the gateway subscribes to nothing on this link, so nothing can be sent down to it through MQTT here.
- **What QoS 0 + Report Cache Data off means (reading, not tested):** a QoS 0 message is sent once with no acknowledgement, and the cache is off, so readings published while the connection is down are probably **lost, not re-sent**. That would show as gaps in the dashboard's data, which fits the dashboard's data-gaps check. Whether the gateway really drops them was not tested.
- **Client ID rule.** The ADR-010 / ADR-014 rule applies to anything done with a gateway's identity: **a test device must never use a production gateway's client ID** (a second client with the same ID kicks the first one off AWS). ProtoProbe's Output screen has its own Client ID field for this reason.
- **For the data-use estimate.** This gateway uses **keep-alive 60 s, TLS 1.2, clean session on, reconnect wait 10 s**, MQTT 3.1.1, broker port 8883. ProtoProbe's estimate defaults to keep-alive 30 s: set it to 60 to match this gateway. The QoS is **0** (Publish settings tab): use QoS 0 in the estimate (no acknowledgement packets, so fewer bytes than QoS 1).
- The three certificate files are secrets of the owner's AWS IoT setup: never recorded or sent anywhere.

## Protocol list in the gateway
Virtual Slave, Modbus_TCP, Modbus_RTU, Modbus_ASC, DVP_RTU, FATEK_COM, FX1S_COM, FX2N(1N)_COM, FX3U_COM, FX5U_COM, FX5U_TCP, FX3U_ADP_TCP, Q_TCP, S7_200 Smart,
S7_1200, S7_200 PPI, S7_1500, FINS_TCP, FINS_COM, S7-300, S7-400, DLT-645-2007, IEC_104, BACnet IP, IEC61850, h3_5u_tcp, DNP3, EtherNet/IP (Unconnected),
EtherNet/IP (Compactlogix).

## In code
`plc_catalog.py` holds these lists as data (`CATALOG`: all 29 gateway PLC types; `connectable()`: the 9 ProtoProbe can connect to today; `readable_areas()`; `address_preview()`).
`tests/test_plc_catalog.py` checks it, including that nothing is called readable unless the driver really reads it. No screen uses it yet.

Order of the **Acquisition protocol** dropdown in the *Slave* form, seen in full on 2026-12-04 (four screenshots of the open list, scrolled top to bottom): Virtual Slave, Modbus_TCP, Modbus_RTU, DVP_RTU, FATEK_COM, FX1S_COM, FX2N(1N)_COM, FX3U_COM, FX5U_COM, FX5U_TCP, FX3U_ADP_TCP, Q_TCP, S7_200 Smart, S7_1200, S7_200 PPI, S7_1500, FINS_TCP, FINS_COM, S7-300, S7-400, DLT-645-2007, IEC_104, BACnet IP, IEC61850, h3_5u_tcp, DNP3, EtherNet/IP(Unconnected), EtherNet/IP(Compactlogix). That is 28 entries: **Modbus_ASC, listed above, did not appear between Modbus_RTU and DVP_RTU** in this form (it may belong to another firmware screen or version: unconfirmed). The list above is therefore the earlier reading; this order is the one on the Slave form.

## Seen so far

### Modbus_TCP, Modbus_RTU, Modbus_ASC (one list for all three)
| Flag | Area |
|---|---|
| 0 | Coils status |
| 1 | Discrete inputs |
| 3 | Input registers |
| 4 | Holding registers |

The preview `00001(bit)` for flag 0, number 1 shows the usual five-digit Modbus notation counted **from 1**. ProtoProbe's Modbus addresses are a different convention
until proven otherwise: convert deliberately, and test against a simulator.

### DVP_RTU (Delta)
Register flags: `X` input relay, `Y` output relay, `M` auxiliary relay, `S` step relay, `T` timer relay, `TV` timer value, `C` counter relay, `CV` counter value,
`D` data register. (The dialog labels `CV` and `D` as "Timer Value": almost certainly a typing mistake in the gateway.) Preview style `X0(bit)`.
The mapping of these names to Modbus addresses must come from the Delta manual.

### FATEK_COM
Each register flag has a **Bit / Word (16-bit) / DWord (32-bit)** form; the flag itself decides the width:
| Area | Bit | Word | DWord |
|---|---|---|---|
| X input relay | X | WX | DWX |
| Y output relay | Y | WY | DWY |
| M internal relay | M | WM | DWM |
| S step relay | S | WS | DWS |
| T timer relay | T | WT | DWT |
| C counter relay | C | WC | DWC |
| TMR timer present value | - | RT | DRT |
| CTR counter present value | - | RC | DRC |
| HR data register | - | R | DR |
| DR data register | - | D | DD |

The list scrolls; entries below `DR`, if any, were not seen.

### FX1S_COM and FX2N(1N)_COM (Mitsubishi FX, serial)
One column of flags, the same in both: `X` input relay, `Y` output relay, `M0` auxiliary relay, `M8000` special auxiliary relay, `S` status relay, `T` timer flag,
`C` counter flag, `CV0` counter value (C0-C199), `CV200` counter value (C200 and up), `D0` data register, `D8000` special data register. The FX2N(1N)_COM list was seen in full on 2026-12-04 (two screenshots, scrolled to the end: the last entry is `D8000`), and it is identical to FX1S_COM.
The flag chooses where an area starts (`M0` against `M8000`), and the number is the offset inside it. No timer-value flag was seen.
On Mitsubishi FX the X and Y numbers are written in **octal** (X0-X7, then X10): check the manual before turning them into decimal addresses.

### FX5U_TCP (Mitsubishi FX5U, Ethernet)
Seen 2026-12-04 in four screenshots of the register dropdown (the device card shows a TCP address and port: not recorded). The flags are the iQ-F / MELSEC names, a different set from the FX2N serial list:
| Flag | Area | Flag | Area |
|---|---|---|---|
| `X` | Input relay | `SC` | Retentive timer coil |
| `Y` | Output relay | `CS` | Counter contact |
| `M` | Auxiliary relay | `CC` | Counter coil |
| `SM` | Special auxiliary relay | `D` | Data register |
| `L` | Latch relay | `SD` | Special data register |
| `F` | Annunciator | `TN` | Timer value |
| `S` | Status relay | `CN` | Counter value |
| `B` | Link relay | `SN` | Retentive timer value |
| `SB` | Special link relay | `W` | Link register |
| `TS` | Timer contact | `SW` | Special link register |
| `TC` | Timer coil | `R` | File register |
| `SS` | Retentive timer contact | | |
Gaps: the first screenshot ends at `F` and the second starts at `S`, so one or more entries between them (possibly none) were not seen. The scrollbar was at the bottom at `R`, so `R` looks like the last entry. Timers, counters and retentive timers are split into contact / coil / value flags (`TS`/`TC`/`TN`), unlike the FX2N list. Preview style `X0(bit)`. The numbering base of each flag (octal X/Y on FX, hex for link areas B/W) must come from the Mitsubishi manual, not from this list.

### Q_TCP (Mitsubishi MELSEC Q series, Ethernet)
Seen 2026-12-04 in four screenshots of the register dropdown (the device card shows no usable address: not recorded). The list is shorter than FX5U_TCP: no retentive timers (`SS`/`SC`/`SN`) and `M` is named **Internal relay**, not auxiliary relay.
| Flag | Area | Flag | Area |
|---|---|---|---|
| `X` | Input relay | `CS` | Counter contact |
| `Y` | Output relay | `CC` | Counter coil |
| `M` | Internal relay | `D` | Data register |
| `SM` | Special auxiliary relay | `SD` | Special data register |
| `L` | Latch relay | `TN` | Timer value |
| `F` | Annunciator | `CN` | Counter value |
| `B` | Link relay | `W` | Link register |
| `SB` | Special link relay | `SW` | Special link register |
| `TS` | Timer contact | `R` | File register |
| `TC` | Timer coil | | |
Gap: the first screenshot ends at `F` and the third starts at `B`, so entries between them (a step relay `S`, or `V`, possibly none) were not seen. The scrollbar was at the bottom at `R`, so `R` looks like the last entry. Preview style `X0(bit)`. The same names as FX5U_TCP mean the same kind of area, but the number base and range differ per CPU: take them from the Mitsubishi manual. Remember the ProtoProbe hint for this PLC: a name like Q64PN is a power supply, the MC port is the one set in GX Works2 "Open settings".
The same session also showed the **Slave** form (Slave name, Slave description, **Acquisition protocol** dropdown, Polling interval, Merge acquisition, Slave switch; the address fields appear after a protocol is chosen). The dropdown order was confirmed: ... FX2N(1N)_COM, FX3U_COM, FX5U_COM, FX5U_TCP, FX3U_ADP_TCP, Q_TCP, S7_200 Smart, S7_1200 ...

### Siemens S7 family (S7_200 Smart, S7_200 PPI, S7_1200, S7_1500)
Seen 2026-12-04 in four screenshots of the register dropdown (device cards showed addresses: not recorded). Like FATEK, each area has a **Bit (1 bit) / Byte (8 bit) / Word (16 bit) / DWord (32 bit)** form and the flag decides the width. The Register box shows **two numbers**, the byte and then the bit (preview `I0.0(bit)`), so the address is written the way TIA Portal writes it.
| Area | Bit | Byte | Word | DWord | In S7_200 Smart and S7_200 PPI | In S7_1200 and S7_1500 |
|---|---|---|---|---|---|---|
| I (Input) | I | IB | IW | ID | yes | yes |
| Q (Output) | Q | QB | QW | QD | yes | yes |
| M (Bit memory) | M | MB | MW | MD | yes | yes |
| V (Variable memory) | V | VB | VW | VD | yes | no |
| DB (Data block) | DBn.DBX | DBn.DBB | DBn.DBW | DBn.DBD | no | yes |
So S7_200 Smart and S7_200 PPI have the same four areas (I, Q, M, V: the 200 family has V memory, no data blocks), and S7_1200 and S7_1500 have the same four (I, Q, M, DB). In the data-block row the `n` stands for the DB number and the column text is cut off on the page (`DBn.DBW...`); how the DB number is entered was not shown. Not seen here: the data-type list, and the settings fields (rack and slot).
ProtoProbe's own S7 reading already uses the same names (`MW10`, `Q0.5`, `DB1.DBW4`), but its driver reads only the 1200/1500/300/400 style (no V memory, no single bytes): S7_200 types stay "no driver".

### FINS_TCP and FINS_COM (Omron)
Seen 2026-12-04 in two screenshots: the two protocols show the same four areas.
| Flag | Area |
|---|---|
| `CIO` | CIO area |
| `WR` | Work area |
| `HR` | Holding bit area |
| `DM` | DM area |
The Register box again takes two numbers, a word and a bit (preview `CIO0.0(bit)`). On these two protocols the form showed the **Read/Write** choice selected (on the other protocols it was greyed out). No auxiliary (`AR`) or timer/counter areas were in the list. FINS_TCP uses a TCP address and port, FINS_COM a serial port (the cards showed both: not recorded). No driver for FINS in ProtoProbe.

### S7-300 and S7-400 (seen 2026-12-04, two screenshots)
Both show the **same five areas** with bit / byte / word / dword forms: `I`, `Q`, `M`, `V` (variable memory) and `DB` (`DBn.DBX/DBB/DBW/DBD`). So unlike S7_1200 / S7_1500 (no `V`) and S7_200 (no `DB`), the 300 and 400 entries list both. A real S7-300 or S7-400 has no V memory: the gateway's list shows what it offers, not what the CPU has. Preview `I0.0(bit)`, two numbers (byte, bit). Rack/slot field and data types: not seen.

### DLT-645-2007 (electricity meter, serial)
One flag only: `code` (Data code). The register box takes a long number (the preview showed nine digits, `000000000`; the meter's data identifier, written as the standard defines it). Read/Write greyed out. Which identifiers a meter offers must come from the DL/T 645-2007 standard and the meter's manual.

### IEC_104 (as a slave the gateway reads)
Register flags are IEC 60870-5-104 type names, each with a long description; the descriptions were cut off on the page. The number is the information object address (preview `M_SP_NA_10001(bit)` for type `M_SP_NA_1`, number 1: the preview text looked stale on later screenshots). Seen, in order: `M_SP_NA_1` single-point information, `M_DP_NA_1` double-point, `M_ST_NA_1` step position, `M_BO_NA_1` bitstring 32 bit, `M_ME_NA_1` measured value normalized, `M_ME_NB_1` measured value scaled, `M_ME_NC_1` measured value short float, `M_IT_NA_1` integrated totals, `P_ME_NA_1` parameter, then the **command** types `C_SC_NA_1` single command, `C_DC_NA_1` double command, `C_RC_NA_1` regulating step command, `C_SE_NA_1` / `C_SE_NB_1` / `C_SE_NC_1` set-point command (normalized / scaled / short float) and `C_BO_NA_1` bitstring command. The last screenshot ended at `C_BO_NA_1` with the scrollbar at the bottom. The command types write to the remote device: ProtoProbe would never use them (rule 5).

### BACnet IP (as a slave the gateway reads)
Nine object types: `BI`, `BO`, `BV` (binary input / output / value), `AI`, `AO`, `AV` (analog) and `MSI`, `MSO`, `MSV` (multi-state). The number is the object instance. Read/Write was selected on this protocol. The device card showed an address and port: not recorded. ProtoProbe's BACnet driver reads objects by name, so these flags map to its object types.

### IEC61850 (as a slave the gateway reads)
Three register flags, named after IEC 61850 functional constraints: `FC_ST` status information, `FC_MX` measurands (measured values), `FC_CO` control information. The register box is a free-text field with a small help mark (a data-object path, not a number: the format was not shown). Seen 2026-12-04, one screenshot; `FC_CO` is a control (write) area, which ProtoProbe would never use (rule 5).

### h3_5u_tcp (seen 2026-12-04, four screenshots)
The name suggests an Inovance H3U / H5U PLC over TCP, but the screenshots do not say so: unconfirmed. The list looks like the Mitsubishi-style names: `M0` auxiliary relay, `M8000` auxiliary relay (both labelled the same), `SM` special auxiliary relay, `B` link relay, `S` status relay, `TS` timer flag, then (not seen: the screenshot jumps) ..., `CS` counter flag, `X` input relay, `Y` output relay, `D` data register, `SD` special data register, `R` extended register, `TN` timer value, `CN0` counter value, `CN200` counter value (the last one: scrollbar at the bottom). Gap: between `TS` and `CS` (a timer coil `TC` and other flags may be there). Preview style `M0(bit)`; Read/Write was selected. The 16-bit and 32-bit counters are split at 200 (`CN0` / `CN200`), like `CV0` / `CV200` on the FX2N list.

### DNP3 (seen 2026-12-04, one screenshot)
The register is chosen by **object group**, not by area letter: a table of "Register flag" against three columns Reg-group1 / Reg-group2 / Reg-group3, then two number boxes (each with a help mark; the first showed `1`, the second `0`: probably variation / index, unconfirmed):
| Flag | Reg-group1 | Reg-group2 | Reg-group3 |
|---|---|---|---|
| BI (binary input) | G1 | G2 | none |
| BO (binary output) | G10 | G12 | none |
| C (counter) | G20 | G21 | G22 |
| AI (analog input) | G30 | G32 | none |
| AO (analog output) | G40 | G41 | none |
The list scrolls and the scrollbar was not at the bottom, so more rows may exist below `AO`. Read/Write greyed out. The groups are standard DNP3 object groups (binary input 1/2, binary output 10/12, counter 20/21/22, analog input 30/32, analog output 40/41); the meaning of the two numbers must come from the gateway manual.

### EtherNet/IP (Unconnected) and EtherNet/IP (Compactlogix) (seen 2026-12-04, two screenshots)
Both show the same single register flag: `TAG` (TAG area), i.e. the point is addressed by a **tag name** (the Rockwell way), not by an area letter and number. The number box next to it showed `0`, the preview just `0`; a "Decimal" field was visible below, and Read/Write was selected. How the tag name is typed in was not shown (the box looked like a number): to be checked on the gateway. The device cards showed an address and port: not recorded. ProtoProbe has no EtherNet/IP driver.

### FX3U_COM and FX5U_COM (Mitsubishi FX, serial; seen 2026-12-04, six screenshots)
- **FX5U_COM** shows the same list as FX5U_TCP: `X`, `Y`, `M`, `SM`, `L`, `F`, `S`, `B`, `SB`, `TS`, `TC`, `SS`, `SC`, `CS`, `CC`, `D`, `SD`, `TN`, `CN`, `SN`, `W`, `SW`, `R` (last entry `R`). The same gap after `F` (the screenshots jump from `F` to `S`) appears here too, so it is probably a screenshot gap, not a flag that only one of the lists has: unconfirmed.
- **FX3U_COM** follows the FX2N style: `X`, `Y`, `M0` auxiliary relay, `M8000` special auxiliary relay, `S`, `TS` timer flag, then (jump) `TN` timer value, `CS` counter flag, `CN0` counter value, `CN200` counter value, `D0` data register, `D8000` special data register, `R` extended register (last entry `R`). Compared with FX2N(1N)_COM it has **timer value `TN`** and **`R`**, and the flags are `TS`/`CS`/`CN` (not `T`/`C`/`CV`). Gap: between `TS` and `TN` (a timer coil `TC` may be there).
- Cards showed a serial port (UART2): serial settings not seen. Preview style `X0(bit)`; Read/Write greyed out.

### FX3U_ADP_TCP (Mitsubishi FX3U with an Ethernet adapter; seen 2026-12-04, two screenshots)
Same shape as FX3U_COM, with slightly different flag names: `X`, `Y`, `M` auxiliary relay, `M8000` special auxiliary relay, `S`, `TS` timer flag, then (jump) `TN` timer value, `CS` counter flag, `CN` counter value, `CN200` counter value, `D` data register, `D8000` special data register, `R` extended register (last entry `R`). Differences from FX3U_COM: `M`, `CN`, `D` here, `M0`, `CN0`, `D0` there. Gap between `TS` and `TN` as in FX3U_COM (a timer coil `TC` may be there). Preview `X0(bit)`, Read/Write greyed out. The card showed no usable address.

## The gateway's "Protocol" page: what it serves or sends upward (seen 2026-12-04)
Everything above is how the gateway **reads a PLC** (the *Add node* dialog). The gateway also has a **Protocol** page where it turns the values it collected into a server or a report for
other systems. A left-hand list (Modbus RTU, Modbus TCP, OPC UA, Json, BACnet, IEC104, IEC61850, HJ212, DNP3, SNMP; the list scrolls) selects a protocol; each has an on/off switch, a
**Basic settings** block with an **apply** button, and (except Json) a **Node mapping table** with Add / Delete: the table says which collected value ("Source (slave)") appears under which
name or address on this side. Source: screenshots of the pages, nothing else; defaults below are what the pages showed, not verified on a device. Only Modbus TCP, OPC UA, Json,
BACnet, IEC104, IEC61850, HJ212 and SNMP were seen; Modbus RTU and DNP3 were not.

| Page | Basic settings seen (default value in brackets when one was shown) | Node mapping table columns |
|---|---|---|
| **Modbus TCP** | Protocol: Close / TCP Client / **TCP Server**; Local port (502); Maximum of client; Slave configuration: slave address (1), a 16-bit conversion setting, 32-bit integer byte order (AB CD), 32-bit float byte order (AB CD), 64-bit integer byte order (ABCDEFGH, shown as text) | ID, Position name, Source (slave), Data type, **Mapping address**, Read/Write status, Operation |
| **OPC UA** | Server address (shown greyed out, the gateway's own); Local port (8001); Login enable (Disable / Enable: a user name and password appear when enabled); Communication encrypt enable (Disable / Enable); when encrypted, **Custom server information**: server URI, and server certificate, server key and client certificate files that live on the gateway | ID, Position name, Source (slave), Data type, Read/Write status, Operation (no address column: nodes are found by name) |
| **Json** | A **Data control** table (Select channel, Public topic, Subscribe topic, Operation) and a text box with a **template of downlink data**: an object `rw_prot` with `Ver`, `dir` ("down"), `id`, `r_data` (a list of `{name}` to read) and `w_data` (a list of `{name, value}` to write) | none |
| **BACnet** | Mode (BACnet MSTP, serial), Device ID, Serial port, MAC address, Maximum MAC of primary (127), Maximum frame count (1) | ID, Position name, Mapping address, Read/Write status, Operation |
| **IEC104** | Server address (greyed); Local port (2404); COT size (2); K (12), W (8), T0 (30), T1 (15), T2 (10), T3 (20); Maximum connection (10) | ID, Position name, Source (slave), Data type, Read/Write status, Mapping address, **ASDU**, Operation |
| **IEC61850** | Server address (greyed); Local port (102); IED name; Logic device name; Control mode (Direct / Select-before-operate, each with normal or enhanced security); Dataset enable; Control dataset (Din/Ain); Dataset content (DA); Report enable; Report period (1000); Report GI enable | ID, Position name, Logic device name, Logic node name, Source (slave), Data type, Read/Write status, **CDC type**, Operation |
| **HJ212** | Protocol version (HJ 212-2005); MN code; password; pollutant (for example surface water quality monitoring); **plat config** (the platform it reports to): report enable, IP, port (8888), report cycle (10), timeout (10 s), retry count (10) | ID, Position name, Source (slave), Data type, Read/Write status, **factor code**, **suffix**, Operation |
| **SNMP** | Local port (161, greyed out); user name; authentication type (**MD5** or **SHA**) and password; encryption type (**DES** or **AES**) and password (both passwords hidden on the page). This is SNMP version 3 style (user, authentication, privacy) | ID, Position name, Source (slave), Data type, **Public OID**, **Point OID**, Read/Write status, Operation |

Notes for whoever uses this file:
- **Direction.** On these pages the gateway is the *server* (Modbus TCP server, OPC UA server, IEC 104 server, IEC 61850 server, BACnet device) that a SCADA or another system polls, or, for HJ212 and Json, a *reporter*. A PLC is not involved.
- **Read/Write status** exists on every table, and the Json template has a `w_data` (write) list. ProtoProbe is read-only (CLAUDE.md rule 5): nothing in ProtoProbe writes through these, and that stays so unless the owner changes the rule.
- **Secrets.** The OPC UA page shows a login name and password and certificate paths. Those values (and the HJ212 password) are the owner's to set and change; they are not recorded here.
- **HJ212** is the Chinese environmental-monitoring reporting standard (a "plat config" is the monitoring platform's address); it is only relevant for water or air monitoring sites.

Notes on SNMP: the choice MD5 / SHA and DES / AES is the usual SNMPv3 "user-based security". MD5 and DES are old and weak; if SNMP is ever switched on, SHA and AES are the better choices. The page shows a default user name and masked passwords: those are the owner's to set and are not recorded here.

## The gateway's overall picture (from the vendor's data-flow diagram, seen 2026-12-04)
The diagram shows how the pieces fit, which helps to know what each gateway menu is for:
- **Up to the cloud:** a *Communication* block sends to MQTT, AWS IoT, ONENET or Huawei Cloud. It is fed by **Link** (Link-1, Link-2: the connections), **JSON** (the message format) and **Reporting** (what is sent and when).
- **The gateway itself:** a base unit with optional **Extension IO** and **IO modules** (each with a *Function* and a *Status* page).
- **Down to the machines:** the gateway reads devices over **RJ45** (Ethernet PLCs, Slave-1), a **Virtual Slave** (an HMI or a made-up device), **IO** (its own inputs and outputs, "IO Slave") and **serial ports** UART1 / UART2 (RS-232 / RS-485, Slave-2). Each slave has a **list of points** (the *Data Point* nodes of the *Add node* dialog above).
- **Linkage control:** data points can trigger a **DO control** (switch an output), a **cloud alarm** or an **SMS alarm**.
- **Protocol** (the section above) is the other direction: Modbus RTU, Modbus TCP and OPC UA (and the rest of the list) let other systems read the collected points from the gateway.
This matches how the Output screen's MQTT settings and the commissioning pack are used: the dashboard's gateway configuration is the *Link / JSON / Reporting* side, the PLC reading is the *Data Point* side.

## System management: Remote Management page (firmware V1.1.90, seen 2026-12-04)
System management > Remote management shows: a **Remote Management** switch (on), a **Private remote management service** switch (on) with a **server address** (the vendor's device-management host, `dm.usr.cn`) and a **port** (18003), a separate **Network manager** switch (off), and **Apply**. Read from the labels only: this is the vendor's cloud service for managing the gateway from outside, and the page showed it switched ON.
**Open question for the owner (not decided here):** if the gateway should be reachable only through the VPN, decide whether this vendor service should stay on. This is a setting on the gateway; ProtoProbe and the dashboard do not change it, and nothing was changed.

### What it could mean for ProtoProbe (ideas, none built)
1. **Read the gateway as a device.** A gateway with its Modbus TCP, OPC UA or BACnet server switched on can be read by ProtoProbe's existing Modbus, OPC UA and BACnet drivers: that is a way to check what the gateway really publishes (names, scaling, 32-bit byte order) against the PLC. The byte-order settings above (AB CD for integers and floats) are the same words ProtoProbe's Modbus test screen offers (ABCD, CDAB, BADC, DCBA); the gateway's own wording may differ ("AB CD" against "ABCD"), so test, do not assume.
2. **Settings as a checklist.** The commissioning wizard could tell the engineer which of these gateway pages to fill in for the chosen protocol (for example "OPC UA: local port, login, certificates, then map the nodes").
3. **Later.** IEC 104, IEC 61850 and HJ212 have no driver; they matter only if a customer's SCADA needs them.

## Still to collect
Register lists: **all 29 protocols have now been seen at least once** (Virtual Slave has none; Modbus_ASC was not in the Slave form's dropdown). What is still missing, for every protocol:
1. The **data-type dropdown** is now seen once (16/32-bit list above); still missing: the list for a bit register and for Modbus (which may add 64-bit or string), and what *Priority* and *Decimal Number* do.
2. The **device settings page**: a TCP slave (FX3U_ADP_TCP) is seen; S7-300 and S7-400 are seen (S7-400 has Frame and CPU slot); S7_1200 / S7_1500 are seen (no rack/slot). The serial slave form has no serial settings (owner's report), and the UART page is now seen (Serial Port: baud, data bits, stop bits, parity; the choices in each dropdown were not opened).
3. Small gaps in the lists: FX5U_TCP, Q_TCP and FX5U_COM after `F`; h3_5u_tcp, FX3U_COM and FX3U_ADP_TCP between `TS` and the next flag; DNP3 below `AO`; the DB number entry of the S7 `DBn` rows; how an EtherNet/IP tag name is typed.
4. From the *Protocol* page: Modbus RTU and DNP3 pages. Cloud side: the **Links** page: Basic settings seen; both tabs seen (QoS 0, not retained, no subscriptions); the Link-2 tab was not looked at and the **Reporting** page is seen (rule fields and template), and the Node Table, and Linkage Control (add-event form); the other data-format choices were not seen.
