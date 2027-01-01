"""plc_guide.py -- which PLC connects how: the link, the port, what to set in the PLC, and what can read it (ProtoProbe, the PUSR M300, a Teltonika router).
Data and text only. The facts come from documents, not from trying each PLC; every row says which documents. Sources:
  W  Wecon PIStudio manual, PLC protocol pages (a third party: its values are the defaults of that HMI)   https://wecon.gitbook.io/pistudio-manual
  M  PUSR M300 manual, protocol table, and the protocol list of a gateway with firmware V1.1.90 (docs/m300-protocols.md)
  T  Teltonika RUT956 and RUTC41 datasheets: Modbus, OPC UA, DNP3, DLMS, BACnet router. No Siemens, Mitsubishi, Omron or EtherNet/IP reader is listed.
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
)
CAPTION = "From makers' and gateway documents, not tried on every PLC. The PLC's own manual decides."


def search(text):
    """Rows for a typed text: every word must be in the row. Empty text: all rows."""
    words = (text or "").lower().split()
    return [p for p in PLCS if all(w in (p.name + " " + p.words + " " + p.link).lower() for w in words)]


def lines(p):
    return [p.name, f"  Link: {p.link}", f"  Port: {p.port}", f"  In the PLC: {p.setting}", f"  ProtoProbe reads it: {p.protoprobe}", f"  M300 gateway: {p.m300}", f"  Teltonika router: {p.teltonika}"]
