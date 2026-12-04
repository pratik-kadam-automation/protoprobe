"""gateway_guide.py -- a step-by-step guide for setting up a PLC on the PUSR M300 gateway, one text per gateway protocol. Data and text only: no screens, no network.

Everything here comes from the owner's screenshots of the gateway (firmware V1.1.90), written down in docs/m300-protocols.md. It was NOT tried on a gateway by
whoever wrote it: a menu name or a field may differ on another firmware. The guide never writes to a PLC and never changes a gateway: it only tells an
engineer which fields to fill in, and with what, so that what ProtoProbe proved on the PLC is carried over to the gateway.
"""
import plc_catalog

# How a gateway protocol connects. "ethernet": the slave form asks for an IP and a port. "serial": the line is set first on Serial Port (UART01 / UART02).
ETHERNET = frozenset({
    "Modbus_TCP", "FX5U_TCP", "FX3U_ADP_TCP", "Q_TCP", "S7_200 Smart", "S7_1200", "S7_1500", "S7-300", "S7-400", "FINS_TCP", "IEC_104",
    "BACnet IP", "IEC61850", "h3_5u_tcp", "DNP3", "EtherNet/IP(Unconnected)", "EtherNet/IP(Compactlogix)",
})
SERIAL = frozenset({
    "Modbus_RTU", "Modbus_ASC", "DVP_RTU", "FATEK_COM", "FX1S_COM", "FX2N(1N)_COM", "FX3U_COM", "FX5U_COM", "S7_200 PPI", "FINS_COM", "DLT-645-2007",
})

_S7_BITS = "I, Q, M with Bit / Byte / Word / DWord forms (I IB IW ID, Q QB QW QD, M MB MW MD)"
# What the Register box offers, per protocol (the flags as the gateway shows them). `+` marks an area that was only partly seen.
REGISTERS = {
    "Virtual Slave": "No register list was seen (a made-up device, for example an HMI).",
    "Modbus_TCP": "flag 0 coils, 1 discrete inputs, 3 input registers, 4 holding registers; the number counts from 1 (preview 00001).",
    "Modbus_RTU": "flag 0 coils, 1 discrete inputs, 3 input registers, 4 holding registers; the number counts from 1 (preview 00001).",
    "Modbus_ASC": "flag 0 coils, 1 discrete inputs, 3 input registers, 4 holding registers (not in the Slave form's protocol list on the firmware seen).",
    "DVP_RTU": "X, Y, M, S, T, TV, C, CV, D (Delta DVP).",
    "FATEK_COM": "X Y M S T C as Bit / Word / DWord (X WX DWX ...), TMR and CTR values (RT, RC), data registers R and D.",
    "FX1S_COM": "X, Y, M0, M8000, S, T, C, CV0, CV200, D0, D8000.",
    "FX2N(1N)_COM": "X, Y, M0, M8000, S, T, C, CV0, CV200, D0, D8000.",
    "FX3U_COM": "X, Y, M0, M8000, S, TS, TN, CS, CN0, CN200, D0, D8000, R (a few entries between TS and TN may not have been seen).",
    "FX3U_ADP_TCP": "X, Y, M, M8000, S, TS, TN, CS, CN, CN200, D, D8000, R (a few entries between TS and TN may not have been seen).",
    "FX5U_COM": "X, Y, M, SM, L, F, S, B, SB, TS, TC, SS, SC, CS, CC, D, SD, TN, CN, SN, W, SW, R (an entry between F and S may not have been seen).",
    "FX5U_TCP": "X, Y, M, SM, L, F, S, B, SB, TS, TC, SS, SC, CS, CC, D, SD, TN, CN, SN, W, SW, R (an entry between F and S may not have been seen).",
    "Q_TCP": "X, Y, M, SM, L, F, B, SB, TS, TC, CS, CC, D, SD, TN, CN, W, SW, R (an entry between F and B may not have been seen).",
    "S7_200 Smart": _S7_BITS + ", and V (variable memory: V VB VW VD). Two numbers: byte, then bit (I0.0).",
    "S7_200 PPI": _S7_BITS + ", and V (variable memory: V VB VW VD). Two numbers: byte, then bit (I0.0).",
    "S7_1200": _S7_BITS + ", and DB (DBn.DBX / DBB / DBW / DBD). Two numbers: byte, then bit (I0.0).",
    "S7_1500": _S7_BITS + ", and DB (DBn.DBX / DBB / DBW / DBD). Two numbers: byte, then bit (I0.0).",
    "S7-300": _S7_BITS + ", V and DB (DBn.DBX / DBB / DBW / DBD). A real S7-300 has no V memory.",
    "S7-400": _S7_BITS + ", V and DB (DBn.DBX / DBB / DBW / DBD). A real S7-400 has no V memory.",
    "FINS_TCP": "CIO, WR (work), HR (holding bit), DM; two numbers: word, then bit (CIO0.0).",
    "FINS_COM": "CIO, WR (work), HR (holding bit), DM; two numbers: word, then bit (CIO0.0).",
    "DLT-645-2007": "one flag, `code`: the meter's data identifier (a long number, nine digits in the preview).",
    "IEC_104": "IEC 60870-5-104 type names: M_SP_NA_1, M_DP_NA_1, M_ST_NA_1, M_BO_NA_1, M_ME_NA_1 / NB_1 / NC_1, M_IT_NA_1, P_ME_NA_1 "
               "(measurements); C_* types are commands (writes).",
    "BACnet IP": "BI, BO, BV, AI, AO, AV, MSI, MSO, MSV (object types); the number is the object instance.",
    "IEC61850": "FC_ST (status), FC_MX (measurands), FC_CO (control = write); the register is a free-text object path.",
    "h3_5u_tcp": "M0, M8000, SM, B, S, TS, CS, X, Y, D, SD, R, TN, CN0, CN200 (entries between TS and CS may not have been seen; "
                 "the name suggests an Inovance H3U / H5U, not confirmed).",
    "DNP3": "object groups by flag: BI (G1, G2), BO (G10, G12), C (G20, G21, G22), AI (G30, G32), AO (G40, G41); two numbers, meaning not confirmed.",
    "EtherNet/IP(Unconnected)": "one flag, TAG: the point is a tag name (the way to type it was not seen).",
    "EtherNet/IP(Compactlogix)": "one flag, TAG: the point is a tag name (the way to type it was not seen).",
}

# What the PLC itself needs before any program (gateway or ProtoProbe) can read it.
PLC_FIRST = {
    "S7_1200": "In TIA Portal: the CPU must 'Permit access with PUT/GET communication from remote partner', and each data block you read needs 'Optimized block access' switched OFF.",
    "S7_1500": "In TIA Portal: the CPU must 'Permit access with PUT/GET communication from remote partner', and each data block you read needs 'Optimized block access' switched OFF.",
    "S7-300": "Check that the CPU allows PUT/GET access (setting depends on the CPU) and that the data blocks you read are not optimized.",
    "S7-400": "Check that the CPU allows PUT/GET access and that the data blocks you read are not optimized. Know the rack number and the CPU's slot.",
    "Q_TCP": "A name like Q64PN is the POWER SUPPLY, not the CPU. The port is the one set under 'Open settings' in GX Works2 (MC protocol); write the parameters to the PLC "
             "and power it off and on once. GX Works2 may show the port in hexadecimal: the gateway wants decimal.",
    "FX5U_TCP": "The SLMP port is set in GX Works3 (Ethernet port, external device communication); 5007 and 5006 are the usual choices.",
}

# Fields the Slave form has beyond the common ones.
SLAVE_EXTRAS = {
    "S7-400": "Two more required fields: Frame (the rack number, 0 on the form seen: a reading of the label) and CPU slot (3 on the form seen).",
    "S7-300": "No rack or slot field on the form: the gateway uses its own values (not stated).",
    "S7_1200": "No rack or slot field on the form: the gateway presumably assumes rack 0, slot 1 (not stated). If it never connects, this is a suspect.",
    "S7_1500": "No rack or slot field on the form: the gateway presumably assumes rack 0, slot 1 (not stated). If it never connects, this is a suspect.",
}

# Byte order of a 32-bit value: the gateway puts it in the Data Type's NAME. Only `32 Bit Float(CD AB)` was seen on a real node list.
_ORDER_WORDS = {"ABCD": "AB CD", "CDAB": "CD AB", "BADC": "BA DC", "DCBA": "DC BA"}


def gateway_data_type(kind, order):
    """The gateway's Data Type text for a 32-bit value read in ProtoProbe's word order ("ABCD", "CDAB", "BADC", "DCBA").
    Returns (text, seen): `seen` is True only for the one spelling seen on a real gateway (32 Bit Float(CD AB)); the others are the same pattern, not proven."""
    order = order.upper().replace(" ", "")
    if order not in _ORDER_WORDS:
        raise ValueError(f"unknown word order {order!r}: use ABCD, CDAB, BADC or DCBA")
    names = {"float": "32 Bit Float", "int": "32 Bit Signed", "uint": "32 Bit Unsigned"}
    if kind not in names:
        raise ValueError("kind must be float, int or uint")
    return f"{names[kind]}({_ORDER_WORDS[order]})", (kind == "float" and order == "CDAB")


def link_kind(key):
    if key in ETHERNET:
        return "ethernet"
    if key in SERIAL:
        return "serial"
    return "other"


def cloud_lines(keepalive_s=60, qos=0, cycle_s=30):
    """The Links and Reporting settings seen on a working gateway (the values are examples: yours come from your own broker and plan)."""
    return [
        "Edge Gateway > Links > Link-1 > Basic settings: Communication Protocol MQTT, Protocol Select MQTT-3.1.1, Remote Server Address = your broker, "
        "Remote Port 8883, Client ID = THIS gateway's own ID (never a production gateway's ID on a test device), "
        f"Heartbeat time {keepalive_s} s, Reconnection Interval 10 s, Clean Session on, SSL Protocol TLS1.2, Authentication Mode 'Self signed certificate' "
        "with the three files (CA, client certificate, client key) uploaded. Keep the certificate files private: do not paste them into a chat or a repository.",
        f"Publish settings: one topic of the form <root>/<deployment id>/<gateway id>/data, QoS {qos}, not retained. Subscribe settings: empty unless you send commands down.",
        f"Edge Gateway > Reporting: a rule with Up channel Link-1 and the same topic; periodic reporting on, cycle {cycle_s} (the unit was not shown, presumably seconds); "
        "Reporting data format 'Primitive data type'; a template with deployment_id, gateway_id, machine_id and a data object that maps each node name to itself; "
        "then the Node Table: Add the nodes you want sent (they are the nodes of Data Point).",
        "Reboot the gateway when all settings are done: the pages say changes take effect only after a reboot.",
        f"Data use: ProtoProbe's Output screen (Estimate data use) can work out the monthly MB for these settings: keep-alive {keepalive_s}, QoS {qos}, TLS on. "
        "QoS 0 with 'Report Cache Data' off probably loses readings while the connection is down (not tested).",
    ]


def steps(key, *, ip="<PLC IP>", port=None):
    """The ordered steps for one gateway protocol as a list of strings. `ip` / `port` are only echoed into the text (they are not looked up or stored)."""
    if key not in plc_catalog.GATEWAY_PROTOCOLS:
        raise KeyError(key)
    kind = link_kind(key)
    p = plc_catalog.get(key)
    out = []
    if p.driver:
        out.append(f"In ProtoProbe first: add a connection of type {key} and use Read a Value on one address. When it reads there, the PLC, the network and the settings are fine; "
                   "then copy the same address to the gateway.")
    else:
        out.append(f"ProtoProbe has no driver for {key}, so it cannot test this PLC for you: check the PLC side by its own manual before the gateway.")
    if key in PLC_FIRST:
        out.append("On the PLC first: " + PLC_FIRST[key])
    if kind == "serial":
        out.append("Edge Gateway > Serial Port: choose UART01 or UART02 and set Baud Rate, Data Bit, Stop Bit and Parity Bit to match the PLC's own serial settings; press apply. "
                   "(The Slave form has no serial settings of its own.)")
    out.append("Data Point > Add (a slave): Slave Name, Slave Description (optional), Acquisition protocol = " + key + " (it cannot be changed later: delete and add again to change it), "
               "Polling interval, Merge acquisition, Slave switch on"
               + (f", IP = {ip}, Port = " + (str(port) if port else "the PLC's port") + "." if kind == "ethernet"
                  else ". The slave card shows which UART it uses (UART1 / UART2); how that is chosen was not seen on the form: check the card." if kind == "serial" else "."))
    if key in SLAVE_EXTRAS:
        out.append("   " + SLAVE_EXTRAS[key])        # an indented line: part of the step above
    out.append("On the slave: Add a node: Node name, Register (flag + number): " + REGISTERS[key])
    out.append("Data Type: for 16-bit values choose 16 Bit Unsigned / Signed; for 32-bit values the word order is in the NAME, for example "
               + gateway_data_type("float", "CDAB")[0] + ". Use the order ProtoProbe's Modbus test screen showed to be right (ABCD, CDAB, BADC or DCBA): "
               "only the CD AB float spelling was seen on a gateway, the others follow the same pattern. Read Write Status: Only Read.")
    out.append("Check the Data column of the Data Point list: it shows the value the gateway just read. Compare it with ProtoProbe's value for the same address.")
    out.append("Then the cloud side (below), and reboot the gateway.")
    numbered, n = [], 0
    for line in out:
        if line.startswith("   "):
            numbered.append(line)
        else:
            n += 1
            numbered.append(f"{n}. {line}")
    return numbered


def guide_text(key, *, ip="<PLC IP>", port=None, keepalive_s=60, qos=0, cycle_s=30):
    """The whole guide for one protocol as plain text."""
    head = f"Gateway setup guide: {key}"
    body = "\n".join(steps(key, ip=ip, port=port))
    cloud = "\n".join("- " + l for l in cloud_lines(keepalive_s, qos, cycle_s))
    tail = ("From the owner's screenshots of the gateway (firmware V1.1.90), not tried on a gateway by this program. ProtoProbe is read only: nothing here writes to a PLC. "
            "The gateway's own 'Write bit' / 'DO Action' / command (C_*, FC_CO, w_data) features are the owner's choice and not part of this guide.")
    return f"{head}\n{'=' * len(head)}\n\n{body}\n\nCloud side (the same for every protocol)\n{cloud}\n\n{tail}\n"
