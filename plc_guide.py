"""plc_guide.py -- which PLC connects how: the link, the port, what to set in the PLC, and what can read it (ProtoProbe, the PUSR M300, a Teltonika router).
Data and text only. The facts come from documents, not from trying each PLC; every row says which documents. Sources:
  W  Wecon PIStudio manual, PLC protocol pages (a third party: its values are the defaults of that HMI)   https://wecon.gitbook.io/pistudio-manual
  M  PUSR M300 manual, protocol table, and the protocol list of a gateway with firmware V1.1.90 (docs/m300-protocols.md)
  T  Teltonika RUT956 and RUTC41 datasheets: Modbus, OPC UA, DNP3, DLMS, BACnet router. No Siemens, Mitsubishi, Omron or EtherNet/IP reader is listed.
  O  other makers' pages and manuals, and a few third-party ones, listed with links in comm_faults.SOURCES
  P  ProtoProbe's own drivers and docs/plc-connection-guide.html
Before this is relied on at a site, the PLC maker's manual decides."""
import collections

Plc = collections.namedtuple("Plc", "name link port setting protoprobe m300 teltonika source words")

YES_MODBUS = "Yes, by Modbus"
NET_ONLY = "Remote access only"

PLCS = (
    Plc("Siemens S7-1200", "Ethernet", "102", "PUT/GET access on; 'Optimized block access' off for each DB. Rack 0, slot 1.", "Yes", "Yes", NET_ONLY, "W M P", "s7 1200 tia siemens"),
    Plc("Siemens S7-1500", "Ethernet", "102", "PUT/GET access on; 'Optimized block access' off for each DB. Rack 0, slot 1.", "Yes", "Yes", NET_ONLY, "W M P", "s7 1500 tia siemens"),
    Plc("Siemens S7-300", "Ethernet (CPU with PN, or a CP card)", "102", "Rack 0, slot 2. A CPU with only MPI/DP has no Ethernet.", "Yes, over Ethernet", "Yes, Ethernet or MPI", NET_ONLY, "W M P",
        "s7 300 step7 siemens mpi profibus"),
    Plc("Siemens S7-400", "Ethernet", "102", "Rack and slot as in the hardware configuration.", "Yes, over Ethernet", "Yes, Ethernet or MPI", NET_ONLY, "M P", "s7 400 step7 siemens mpi"),
    Plc("Siemens S7-200 SMART", "Ethernet", "102", "Nothing found in the documents beyond the port.", "Not tried", "Yes", NET_ONLY, "W M", "s7 200 smart siemens"),
    Plc("Siemens S7-200", "RS485 (PPI)", "Serial", "Match speed and station.", "No", "Yes", NET_ONLY, "M", "s7 200 ppi siemens"),
    Plc("Mitsubishi FX5U", "Ethernet (SLMP)", "Set in GX Works3, often 5007", "External device configuration > SLMP connection, TCP or UDP, binary. Write, then power off and on.", "Yes (D, M, R, W)", "Yes",
        NET_ONLY, "W M P", "fx5u iq-f melsec gx works3 slmp mitsubishi"),
    Plc("Mitsubishi Q series", "Ethernet (E/V CPU, or QJ71E71)", "Set in GX Works2; may be shown in hex", "Open settings: MC protocol, binary. Write, then power off and on.", "Yes (D, M, R, W)", "Yes", NET_ONLY,
        "W M P", "q melsec gx works2 mc qj71e71 q03 q06 mitsubishi"),
    Plc("Mitsubishi FX3U", "RS422/RS232, or the ENET-ADP module", "Serial, or set in GX Works2", "Match speed and parity.", "No", "Yes", NET_ONLY, "M", "fx3u fx3g melsec mitsubishi"),
    Plc("Mitsubishi FX1S / FX1N / FX2N", "RS422/RS485/RS232", "Serial, 9600 to 115200", "Match speed and parity.", "No", "Yes", NET_ONLY, "W M", "fx1s fx1n fx2n melsec mitsubishi"),
    Plc("Omron CP / CJ / CS", "Ethernet (FINS TCP) or serial", "Set in the PLC", "FINS address of the PLC.", "No", "Yes, CP is named in the manual", NET_ONLY, "M", "omron cp1 cj cs fins"),
    Plc("Omron NX", "Ethernet (EtherNet/IP)", "44818", "Publish each tag: 'Publish Only' in Sysmac Studio.", "No (OPC UA if the CPU has it)", "Listed as EtherNet/IP, not proved", NET_ONLY, "W M",
        "omron nx sysmac ethernet/ip"),
    Plc("Allen-Bradley CompactLogix", "Ethernet (EtherNet/IP)", "44818", "Export the tag list as CSV.", "No", "Listed, not proved", NET_ONLY, "W M",
        "allen bradley rockwell ab compactlogix controllogix logix ethernet/ip studio 5000"),
    Plc("Allen-Bradley MicroLogix / SLC", "RS232 (DF1)", "Serial, 19200 8 N 1, station 1", "Match speed and station.", "No", "Not listed", NET_ONLY, "W", "allen bradley rockwell ab micrologix slc df1"),
    Plc("Delta DVP", "RS485 / RS232", "Serial", "Modbus slave settings of the port.", YES_MODBUS, "Yes", YES_MODBUS, "M T", "delta dvp wplsoft"),
    Plc("Delta AS / AH", "Ethernet or RS485 (Modbus)", "502 for Modbus TCP", "Modbus on.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "M T", "delta as200 ah500 ispsoft"),
    Plc("ABB AC500", "Ethernet or RS485 (Modbus)", "502 for Modbus TCP", "A Modbus server in the PLC project.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "M T", "abb ac500"),
    Plc("Fatek", "Serial or Ethernet", "Set in the PLC", "Match speed and station.", "No", "Yes", NET_ONLY, "M", "fatek fbs"),
    Plc("Inovance H1U / H2U", "Serial or Ethernet", "Set in the PLC", "Match speed and station.", "No", "Yes", NET_ONLY, "M", "inovance h1u h2u h3u h5u"),
    Plc("LS Electric XGK", "Ethernet (FEnet)", "2004", "FEnet module.", "No", "Not listed", NET_ONLY, "W", "ls lsis xgk xgt fenet"),
    Plc("Any PLC or drive with Modbus", "RS485, RS232 or Ethernet", "502 for Modbus TCP", "Station number, speed, parity; the maker's register list.", "Yes", "Yes", "Yes", "W M T P",
        "modbus schneider selec vfd drive inverter temperature controller plc"),
    Plc("Energy meter (Modbus)", "RS485, some Ethernet", "Serial, often 9600; 502 for Modbus TCP", "Station number, speed, parity; the register list of that exact model.", "Yes", "Yes", "Yes", "M T P",
        "energy meter mfm power kwh elite selec schneider secure"),
    Plc("Energy meter (DLMS)", "RS485, RS232 or optical", "Serial", "The utility's keys may be needed.", "No", "DL/T645 only", "Yes (DLMS/COSEM)", "M T", "energy meter dlms cosem utility"),
    Plc("Any OPC UA server (SCADA, HMI, newer PLC)", "Ethernet", "Often 4840; the server decides", "Server on, a login or security policy, and the certificate trusted.", "Yes", "Not listed as a source; it can serve OPC UA",
        "Yes (OPC UA client)", "M T P", "opc ua opcua scada wincc ignition aveva kepware"),
    Plc("BACnet/IP building controller", "Ethernet", "47808 (UDP)", "Device number.", "Yes, not tried on a device", "Yes", "Router only", "M T P", "bacnet hvac bms chiller"),
    Plc("Siemens LOGO!", "Ethernet", "102", "An S7 connection set up in LOGO!Soft Comfort.", "Not tried", "Not checked", NET_ONLY, "W",
        "siemens logo"),
    Plc("Mitsubishi L series", "Ethernet (built in)", "Set in GX Works2, example 1025", "Binary code; own port number. Write, then restart the PLC.", "Not tried", "Not checked", NET_ONLY, "W",
        "l02 l series melsec gx works2 mitsubishi"),
    Plc("Omron NJ / NX with OPC UA", "Ethernet (OPC UA)", "4840", "OPC UA server on in Sysmac Studio; trust the client's certificate there.", "By OPC UA, not tried", "Not checked", NET_ONLY, "O",
        "omron nj nx102 nx502 nx701 nj501 sysmac opc ua"),
    Plc("Schneider M221", "Ethernet or RS485 (Modbus)", "502", "Machine Expert Basic: ETH1 > Security Parameters > Modbus Server on.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "O M",
        "schneider modicon m221"),
    Plc("Schneider M241 / M251", "Ethernet or RS485 (Modbus)", "502, can be changed by a script", "Modbus server in the project.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "O M",
        "schneider modicon m241 m251"),
    Plc("Beckhoff TwinCAT 3", "Ethernet (ADS), or OPC UA / Modbus TCP", "48898 for ADS; PLC program on ADS port 851", "An AMS route on both sides.", "No ADS. OPC UA or Modbus if the PC has it", "Not checked", NET_ONLY, "O",
        "beckhoff twincat ads cx ipc"),
    Plc("Keyence KV-8000", "Ethernet (upper link)", "8501", "KV Studio, Unit settings: Upper Link Communication on. Then power off and on.", "No", "Not checked", NET_ONLY, "O",
        "keyence kv kv8000 kv7500"),
    Plc("Panasonic FP0H / FP7", "Ethernet (MEWTOCOL)", "FP0H 9094; FP7 set in the PLC", "System connection: MEWTOCOL-COM slave, TCP server.", "No", "Not checked", NET_ONLY, "O",
        "panasonic fp0h fp7 mewtocol fpwin"),
    Plc("Hitachi EHV", "Ethernet", "3004 to 3007", "IP address in the PLC, save, restart.", "No", "Not checked", NET_ONLY, "W",
        "hitachi ehv"),
    Plc("Yaskawa MP (iec types)", "Ethernet (Modbus TCP)", "502 for Modbus TCP", "Other MP types speak MEMOBUS through the 218IF module.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "O M",
        "yaskawa mp3300iec mp2000iec mp2300 memobus motion servo sigma"),
    Plc("Delta ASDA-B2 servo", "RS485 / RS232 (Modbus), connector CN3", "Serial", "P3-00 station, P3-01 speed, P3-02 format (6 = RTU 8 N 2), P3-05 RS485 or RS232.", YES_MODBUS, YES_MODBUS, YES_MODBUS, "O M",
        "delta asda b2 servo drive motion"),
    Plc("FANUC CNC", "Ethernet (FOCAS)", "8193", "FOCAS over Ethernet, an option on some controls; IP and TCP port on the CNC.", "No", "Not checked", NET_ONLY, "O",
        "fanuc cnc focas 0i 30i 31i"),
    Plc("Siemens SINUMERIK 840D sl / 828D", "Ethernet X130 (OPC UA)", "4840", "Licence Access MyMachine / OPC UA, administrator password, port open in the control's firewall, restart.", "By OPC UA, not tried", "Not checked", NET_ONLY, "O",
        "sinumerik 840d 828d cnc opc ua"),
    Plc("Haas CNC (Next Gen)", "Ethernet (MTConnect, or data collection)", "8082, or the port in Setting 143", "Setting 143 = port for data collection; not 8082 or 9090 to 9999.", "No", "Not checked", NET_ONLY, "O",
        "haas cnc ngc mtconnect"),
    Plc("Mitsubishi CNC M70 / M80 / M800", "Ethernet", "683", "IP address on the CNC.", "No", "Not checked", NET_ONLY, "O",
        "cnc m70 m80 m800 mitsubishi meldas"),
    Plc("Heidenhain TNC", "Ethernet (OPC UA, or DNC)", "19000 for DNC; OPC UA as set on the control", "TNC 640 / TNC7: option 56 (OPC UA) or option 18 (DNC).", "By OPC UA, not tried", "Not checked", NET_ONLY, "O",
        "heidenhain tnc 640 530 cnc"),
    Plc("Mazak / Okuma / Hurco CNC", "Ethernet (MTConnect)", "Often 5000 or 7878", "MTConnect, often an option of the machine maker.", "No", "Not checked", NET_ONLY, "O",
        "mazak okuma hurco cnc mtconnect"),
    Plc("BACnet MS/TP controller", "RS485", "Serial; same speed everywhere", "Own MAC number 0 to 127; Max Masters at least the highest one.", "Only through a BACnet router", "Not checked", NET_ONLY, "O",
        "bacnet mstp ms/tp hvac bms chiller"),
)
CAPTION = "From makers' and gateway documents, not tried on every PLC. The PLC's own manual decides."


def search(text):
    """Rows for a typed text: every word must be in the row. Empty text: all rows."""
    words = (text or "").lower().split()
    return [p for p in PLCS if all(w in (p.name + " " + p.words + " " + p.link).lower() for w in words)]


def lines(p):
    return [p.name, f"  Link: {p.link}", f"  Port: {p.port}", f"  In the PLC: {p.setting}", f"  ProtoProbe reads it: {p.protoprobe}", f"  M300 gateway: {p.m300}", f"  Teltonika router: {p.teltonika}"]
