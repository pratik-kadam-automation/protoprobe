"""comm_faults.py -- connection faults by maker: error codes (CODES) and what to check (TOPICS, read by ask.py). Data and text only; no network.

Every code, port and setting comes from a document, in our own words; the source key is beside it and the page is in SOURCES. The plain order of checking (cable, IP, port, other
programs), the advice on fast signals and on industrial PCs are general practice, not from a page. Not tried on each PLC or machine: the maker's manual decides.
A source marked (third party) is not the maker's own page. No code, port or setting may be added here without a source."""
import collections
import re

SOURCES = {
    "fx5": ("Mitsubishi FX5 User's Manual (Ethernet Communication), troubleshooting chapter", "https://www.mitsubishielectric.com/dl/fa/document/manual/plcf/sh082625eng/sh082625engd.pdf"),
    "fins": ("AutomationDirect C-more help, Omron CS/CJ FINS Ethernet error codes (third party)", "https://cdn.automationdirect.com/static/helpfiles/c-more/cm5/Content/465.htm"),
    "fins-set": ("Omron knowledge base, CP1L-EM and CJ2M-CPU33 by FINS/UDP", "https://automation-knowledge-base.omron.eu/support/solutions/articles/103000352741"),
    "nj": ("Omron W588, NJ/NX OPC UA user's manual", "https://files.omron.eu/downloads/latest/manual/en/w588_nj_nx-series_opc_ua_cpu_units_users_manual_en.pdf"),
    "cip": ("AutomationDirect C-more help, EtherNet/IP error codes (third party)", "https://cdn.automationdirect.com/static/helpfiles/c-more/cm5v9/content/353.htm"),
    "s7": ("python-snap7 error reference (the library ProtoProbe reads Siemens with)", "https://python-snap7.readthedocs.io/en/latest/error-reference.html"),
    "modbus": ("PTC Kepware help, Modbus exception codes (third party)", "https://support.ptc.com/help/kepware/drivers/en/kepware/drivers/modbus-exception-codes_8.html"),
    "ua": ("OPC Foundation, OPC UA Part 4, common status codes", "https://reference.opcfoundation.org/Core/Part4/v105/docs/7.38"),
    "focas": ("Telit deviceWISE help, FANUC CNC driver error codes (third party)", "https://docs.devicewise.com/Content/Products/GatewayDevelopersGuide/Devices/DeviceTypes/FANUCCNC/FANUC-CNC-driver-troubleshooting.htm"),
    "focas-set": ("Advantech WebAccess/CNC, FANUC FOCAS connection manual (third party)", "https://advdownload.advantech.com/productfile/Downloadfile3/1-1QDBVWV/[SE_TNC_WebAccess%20CNC]%20WebAccess%20CNC%20FANUC%20FOCAS%20Connection%20Manual.pdf"),
    "cnc": ("MachineMetrics connectivity overview (third party)", "https://docs.machinemetrics.com/docs/machine-connectivity"),
    "sinumerik": ("Siemens, SINUMERIK Access MyMachine / OPC UA configuration manual", "https://cache.industry.siemens.com/dl/files/643/109772643/att_1001368/v1/840Dsl_828D_OPCUA_config_man_0819_en-US.pdf"),
    "haas": ("Haas, Machine Data Collection, NGC", "https://www.haascnc.com/service/troubleshooting-and-how-to/how-to/machine-data-collection---ngc.html"),
    "mstp": ("Chipkin, troubleshooting BACnet MS/TP (third party)", "https://docs.chipkin.com/articles/troubleshooting-guide-for-bacnet-mstp-networks/"),
    "bacip": ("Chipkin, BACnet discovery and network architecture (third party)", "https://docs.chipkin.com/articles/bacnet-discovery-network-architecture-reference/"),
    "ethercat": ("SEW-EURODRIVE, EtherCAT AL status codes", "https://download.sew-eurodrive.com/download/html/26613778/en-EN/21593086091.html"),
    "asda": ("Delta ASDA-B2 manual, communication chapter", "https://forum.linuxcnc.org/media/kunena/attachments/25067/asda-b2-modbus.pdf"),
    "mrj": ("Mitsubishi MELSERVO manuals, troubleshooting", "https://manualslib.com/manual/2151175/Mitsubishi-Electric-Melservo-J2-Super-Series.html?page=282"),
    "sinamics": ("Siemens SINAMICS G120XA manual, fault F08501", "https://manualslib.com/manual/1654917/Siemens-Sinamics-G120xa.html?page=807"),
    "schneider": ("Schneider FAQ, M221 Ethernet ports", "https://www.se.com/uk/en/faqs/FAQ000255091/"),
    "schneider2": ("Schneider FAQ, Modbus TCP port of M241 / M251", "https://www.se.com/us/en/faqs/FA372974/"),
    "kv": ("PLC communication library notes, KEYENCE KV-8000 (third party)", "https://fa-yoshinobu.github.io/plc-comm-docs-site/plc-setup/kv/kv-8000/"),
    "fp0h": ("Panasonic infohub, connect the FP0H to the network", "https://infohub.industry.panasonic.eu/data/fpi4c/en/topics/t-0000034199.html"),
    "ads": ("Industrial Monitor Direct, TwinCAT error 1861 (third party)", "https://industrialmonitordirect.com/blogs/knowledgebase/beckhoff-cx8190-modbustcp-timeout-error-1861-fix"),
    "yaskawa": ("Software Toolbox, Yaskawa MP Ethernet driver manual (third party)", "https://help.softwaretoolbox.com/hubfs/faq/files/documentation/topserver/yaskawa-mp-ethernet-manual.pdf"),
    "intouch": ("AVEVA InTouch HMI documentation, OPC UA server", "https://docs.aveva.com/bundle/intouch-hmi/page/732922.html"),
    "ignition": ("Inductive Automation, OPC UA security", "https://docs.inductiveautomation.com/docs/8.3/ignition-modules/opc-ua/opc-ua-security"),
    "wincc": ("Siemens, WinCC Runtime Advanced, OPC UA security concept", "https://docs.tia.siemens.cloud/r/it-it/v20/opc-per-runtime-advanced-panels-comfort-panels-rt-advanced/concetto-di-sicurezza-di-opc-ua-panels-comfort-panels-rt-advanced"),
    "kepware": ("PTC community and Opto 22 note, KEPServerEX OPC UA (third party)", "https://documents.opto22.com/2111_Kepware_Settings_for_groov_Technical_Note.pdf"),
    "dcom": ("Microsoft KB5004442, DCOM hardening", "https://support.microsoft.com/en-us/help/5004442"),
    "dcom2": ("Seeq, DCOM hardening (third party)", "https://support.seeq.com/kb/latest/cloud/dcom-hardening"),
    "ge": ("AutomationDirect C-more help, GE RX3i SRTP; GE manual GFK-2224 (third party)", "https://cdn.automationdirect.com/static/helpfiles/c-more/cm5/content/357.htm"),
    "unitronics": ("Unitronics VisiLogic help, TCP/IP socket init", "https://unitronicsplc.com/Download/SoftwareHelp/VisiLogic_Knowledgebase/Ladder/Functions/Communications-Ladder_Functions/Ethernet/TCP_IP_Socket_Init.htm"),
    "xinje": ("Maple Systems, Xinje XD Modbus TCP guide (third party)", "https://maplesystems.com/support-center/controller-connection-guides/xinje-xd-series-modbus-tcp-ip-ebpro/"),
    "wago": ("WAGO PFC200 manual, Ports and Services", "https://www.manualslib.com/manual/1809164/Wago-750-8215.html?page=209"),
    "ctrlx": ("Bosch Rexroth community, ports of the ctrlX CORE", "https://community.boschrexroth.com/ctrlx-core-25gnfzl4/post/ports-that-uses-the-core-gVUpMPQePARy6h2"),
    "click": ("AutomationDirect, CLICK Ethernet setup", "https://cdn.automationdirect.com/static/helpfiles/c-more/cm5v9/content/500.htm"),
    "productivity": ("AutomationDirect, Productivity Modbus TCP port", "https://cdn.automationdirect.com/static/helpfiles/productivity/html5/content/195.htm"),
    "danfoss": ("Danfoss FC 300, Modbus RTU", "https://files.danfoss.com/test/Drives/MG92B102.pdf"),
    "acs580": ("ABB ACS580 and ACQ580 firmware manuals, group 58", "https://www.manualslib.com/manual/1621417/Abb-Acs580.html?page=295"),
    "fuji": ("Maple Systems, Fuji SPH2000 / 3000 guide (third party)", "https://maplesystems.com/support-center/controller-connection-guides/fuji-sph2000-3000-iec-mode-ethernet-ebpro/"),
    "fatek": ("FATEK FBs-CM25E datasheet", "https://sterowniki-plc.net/image/catalog/karty-katalogowe/fatek/Karta-katalogowa-FBs-CM25E.pdf"),
    "yokogawa": ("Yokogawa IM 34M06P15-03E, Modbus/TCP functions", "https://web-material3.yokogawa.com/IM34M06P15-03E.us.pdf"),
    "toshiba": ("Kepware Toshiba Ethernet driver help (third party)", "https://downloads.softwaretoolbox.com/demodnld/prod_docs/topserver_help_pdf/Common/toshiba-ethernet-manual.pdf"),
    "br": ("B&R community, OPC UA server steps", "https://community.br-automation.com/t/opc-ua-server-enable-steps-for-x20cp1584/3036"),
    "honeywell": ("Honeywell HC900 communications manual", "https://www.manualsdir.com/manuals/92028/honeywell-hc900.html?page=9"),
    "eaton": ("Eaton easyE4 firmware 2.30 notes", "https://es-assets.eaton.com/AUTOMATION/DOWNLOAD/DOWNLOADCENTER/EASY/easyE-series/easyE4/ReleaseNotes/easyE4_FW_V230_MZ049013EN.pdf"),
    "phoenix": ("Cybus, PLCnext guide (third party)", "https://docs.cybus.io/guides/machine-connectivity/plcs-industrial-controllers/connecting-a-phoenix-contact-plcnext-controller"),
    "idec": ("IDEC FC6A communications manual, Modbus TCP server", "https://www.manualslib.com/manual/1410939/Idec-Fc6a-C16k1ce.html?page=150"),
    "festo": ("Festo CPX-E data sheet", "https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2020/EN/CPX-E_EN.PDF"),
    "parker": ("Parker, PAC series and what replaces the PAC320", "https://parkermotion.atlassian.net/wiki/spaces/EIPKB1/pages/112132154/What+Replaces+the+PAC320"),
    "lenze": ("Lenze i550 operating instructions", "https://www.motionworld.com/assets/Lenze-i550-Cabinet-Frequency-Inverter-Manual.pdf"),
    "turck": ("Turck TBEN-L instructions", "https://www.turck.us/attachment/100033264.pdf"),
    "vipa": ("ENLYZE, Yaskawa (VIPA) controllers (third party)", "https://docs.enlyze.com/en/connect/ot-connectivity/supported-controller-brands/yaskawa"),
    "triconex": ("Triconex communication guide, Tricon v9 to v10", "https://www.nrc.gov/docs/ml0932/ml093290422.pdf"),
    "invt": ("INVT GD20 manual V2.1, group P14", "https://www.invt.com/uploads/file1/20250902/GD20%20VFD%20Manual_V2.1.pdf"),
    "kinco": ("Kinco K2 manual, communication ports", "https://anaheimautomation.com/media/anaheim/files/manuals/plc/L011421_-_User_Manual_for_K2_PLC.pdf"),
    "haiwell": ("Haiwell PLC catalogue and communication manual", "https://haiwell.com/daruanjianen/Haiwell%20PLC%20Catalogue.pdf"),
    "weconplc": ("Wecon LX3VP-ETH-BD manual", "https://UnitMC.ru/wp-content/uploads/2020/05/Wecon-LX3VP-ETH-BD-User-manual.pdf"),
    "weintek": ("Simplinx and Maple Systems, Modbus server of the HMI (third party)", "https://support.simplinx.com/sx-io/weintek/"),
    "messung": ("Messung NX-ERA product page", "https://www.messungautomation.co.in/products/nx-era-premium-plc/"),
    "selec": ("Selec MFM384 operating instructions", "https://www.site-electrics.co.uk/pdfs/Selec_Multifunction_Meter_Manual.pdf"),
    "codesys": ("CODESYS help, OPC UA server", "https://content.helpme-codesys.com/en/CODESYS%20Communication/_comm_opcua_server_config.html"),
    "saia": ("Maple Systems, Saia S-Bus guide (third party)", "https://maplesystems.com/support-center/controller-connection-guides/saia-s-bus-ethernet-ebpro/"),
    "opto": ("Opto 22 form 1678, Modbus/TCP guide", "https://documents.opto22.com/1678_Modbus_TCP_Protocol_Guide.pdf"),
    "horner": ("Horner Cscape help, Ethernet", "https://cscapehelp.hornerautomation.com/Content/HW_Config/ETN-LAND.htm"),
    "trio": ("Modbus.org, Trio Motion entry", "https://www.modbus.org/viewcompany.php?id=140"),
    "moxa": ("Moxa ioLogik E1200 manual", "https://pct.wiki.uib.no/images/2/29/Moxa-iologik-e1200-series-manual-v15.10.pdf"),
    "eurotherm": ("Eurotherm EPC3000 manual", "https://core.instrumart.com/assets/eurotherm-epc3000-temperature-controller-manual.pdf"),
    "altivar": ("Schneider FAQ, ATV12 and ATV320 Modbus setup", "https://www.se.com/ca/en/faqs/FA175844/"),
    "ms300": ("Delta MS300 manual, communication addresses", "https://forum.linuxcnc.org/media/kunena/attachments/25835/DELTAMS300RS485ParametersLinuxCNC.pdf"),
    "ga700": ("Yaskawa GA700 manual, MEMOBUS/Modbus", "https://www.manualslib.com/manual/1342671/Yaskawa-Ga700.html?page=258"),
    "frdrive": ("Mitsubishi FR-D700 manual, Modbus RTU", "https://manualslib.com/manual/3216934/Mitsubishi-Electric-Fr-D720-0-4k.html?page=210"),
    "v20": ("Siemens SINAMICS V20 instructions", "https://cache.industry.siemens.com/dl/files/056/104426056/att_70877/v1/v20_operating_instructions_complete_en-US_en-US.pdf"),
    "g120": ("Siemens SINAMICS G120 instructions", "https://manualslib.com/manual/1334290/Siemens-Sinamics-G120.html?page=244"),
    "micro800": ("Rockwell, Micro800 Ethernet page", "https://www.rockwellautomation.com/en-us/docs/factorytalk-design-workbench/1-00-00/ftdw-help-ditamap/micro800-controller/micro800-controller-configuration/ethernet-configuration-page.html"),
    "m580": ("Schneider FAQ, M580 answers ping but does not connect", "https://www.se.com/ca/en/faqs/FA374996/"),
    "ur": ("Universal Robots, Modbus server", "https://www.universal-robots.com/articles/ur/interface-communication/modbus-server/"),
    "bachmann": ("Bachmann, Modbus slave data sheet", "https://www.bachmann.info/media/287/download/Software_Modbus-Slave_en.pdf?v=3"),
    "fast": ("Rockwell FactoryTalk View, guaranteed logging rates", "https://www.rockwellautomation.com/en-us/docs/factorytalk-view/16-00-00/me-help-ditamap/graphic-objects-drawing-elements/activex-control/csv-or-datastoreplus-activex-config/guaranteed-logging-rates.html"),
}

Code = collections.namedtuple("Code", "family code meaning check source")
# family: (shown as, words that name it in a question)
FAMILIES = {
    "modbus": ("Modbus exception", "modbus exception rtu"),
    "mc": ("Mitsubishi SLMP / MC (FX5 manual)", "mitsubishi melsec slmp mc fx5u fx5 q iq-r gx"),
    "fins": ("Omron FINS", "omron fins cj cp cs cx"),
    "cip": ("EtherNet/IP (Allen-Bradley)", "allen bradley rockwell ab cip ethernet/ip compactlogix controllogix logix micrologix"),
    "s7": ("Siemens S7", "siemens s7 snap7 tia"),
    "ua": ("OPC UA", "opc ua opcua"),
    "focas": ("FANUC FOCAS", "fanuc focas cnc"),
    "ethercat": ("EtherCAT (AL status)", "ethercat servo al drive"),
    "drive": ("Drive", "servo drive sinamics siemens profinet"),
    "ads": ("Beckhoff ADS", "beckhoff twincat ads"),
    "dcom": ("OPC DA (Windows DCOM)", "opc da dcom"),
}
_ALIVE = "The cable, the switch and the power of the other device."
_RAW = (
    ("modbus", "1", "The device does not know this function.", "Use the other read function: 3 holding or 4 input registers.", "modbus"),
    ("modbus", "2", "The address, or address plus count, does not exist in the device.", "Start address and count against the register list. Try one less: many lists start at 1.", "modbus"),
    ("modbus", "3", "A field of the request is wrong, for example the count. It is not about the register's value.", "Ask for fewer registers.", "modbus"),
    ("modbus", "4", "The device failed while doing it.", "The device's own display and fault list.", "modbus"),
    ("modbus", "5", "Accepted, but it takes long.", "Ask again later.", "modbus"),
    ("modbus", "6", "The device is busy.", "Poll slower and try again.", "modbus"),
    ("modbus", "8", "Memory error in the device.", "Try again. If it stays, the device may need service.", "modbus"),
    ("modbus", "0A", "The gateway has no free path to the device.", "The gateway's settings and load.", "modbus"),
    ("modbus", "0B", "The gateway works, the device behind it does not answer.", "Station number, RS485 wiring, and that device's power.", "modbus"),
    ("mc", "4031", "The device number is outside the PLC's range.", "The address against the range in the PLC parameters.", "fx5"),
    ("mc", "C012", "The port number is already used by another open connection, or given twice (TCP).", "Another port number, in the PLC and in ProtoProbe.", "fx5"),
    ("mc", "C013", "The port number is already used by another open connection (UDP).", "Another port number.", "fx5"),
    ("mc", "C017", "The TCP connection could not be opened.", "Port, IP, the open method, and the cable.", "fx5"),
    ("mc", "C020", "The message is too long.", "Read fewer addresses at once.", "fx5"),
    ("mc", "C027", "Sending failed.", _ALIVE, "fx5"),
    ("mc", "C0DE", "Receiving failed.", _ALIVE, "fx5"),
    ("mc", "C035", "The other device did not answer the alive check.", _ALIVE, "fx5"),
    ("mc", "C050", "The PLC is set to ASCII and got something else.", "Set the communication data code to Binary, write, restart the module.", "fx5"),
    ("mc", "C051", "Too many bits at once.", "Read fewer.", "fx5"),
    ("mc", "C052", "Too many words at once.", "Read fewer.", "fx5"),
    ("mc", "C053", "Too many bits at once (random read).", "Read fewer.", "fx5"),
    ("mc", "C054", "Too many words at once (random read).", "Read fewer.", "fx5"),
    ("mc", "C056", "The read goes past the last address.", "A lower start address or fewer points.", "fx5"),
    ("mc", "C058", "The length in the message does not fit its content.", "Binary or ASCII set the same on both sides.", "fx5"),
    ("mc", "C059", "The PLC does not know this command.", "The frame type (3E) and the PLC model.", "fx5"),
    ("mc", "C05B", "The PLC cannot read this device.", "Another device letter.", "fx5"),
    ("mc", "C05C", "Wrong request, for example bits asked from a word device.", "Word or bit: the data type of the tag.", "fx5"),
    ("mc", "C05E", "The PLC's CPU answered its Ethernet module too late.", "A longer monitoring timer.", "fx5"),
    ("mc", "C05F", "This CPU cannot do that request.", "Network number, station number and module I/O number.", "fx5"),
    ("mc", "C060", "Wrong content for a bit device.", "The data type of the tag.", "fx5"),
    ("mc", "C061", "The length does not match the data.", "Binary or ASCII set the same on both sides.", "fx5"),
    ("mc", "C06F", "The PLC is set to Binary and got ASCII. It gives no answer at all.", "Binary on both sides.", "fx5"),
    ("mc", "C201", "The port is locked by a remote password.", "The machine owner unlocks it.", "fx5"),
    ("fins", "0103", "The sending side has no buffer free.", "Poll slower.", "fins"),
    ("fins", "0201", "The IP address of the other node is not set right.", "The IP address of the PLC and its FINS node.", "fins"),
    ("fins", "0202", "No node with that unit address.", "Node and unit number.", "fins"),
    ("fins", "0205", "No answer in time, or a damaged one.", "A longer timeout, then the network load.", "fins"),
    ("fins", "0304", "The same unit number is used twice.", "The unit number switches in the rack.", "fins"),
    ("fins", "0401", "The PLC does not know this command.", "The PLC model.", "fins"),
    ("fins", "0501", "Routing table: the destination is set wrong.", "The routing table in CX-Programmer.", "fins"),
    ("fins", "0502", "There is no routing table.", "Needed only to reach a PLC behind another PLC.", "fins"),
    ("fins", "0503", "Error in the routing table.", "The routing table in CX-Programmer.", "fins"),
    ("fins", "1001", "The command is too long.", "Electrical noise and earthing.", "fins"),
    ("fins", "1002", "The command is too short.", "Electrical noise and earthing.", "fins"),
    ("fins", "1003", "The number of items does not match the data.", "Electrical noise and earthing.", "fins"),
    ("fins", "1005", "The station number in the command is not the module's.", "FINS node number on both sides.", "fins"),
    ("fins", "1101", "That address does not exist in the PLC.", "The memory address.", "fins"),
    ("fins", "1103", "That memory area cannot be reached.", "The memory area.", "fins"),
    ("fins", "2305", "The IP address could not be made from the routing table.", "The IP conversion setting.", "fins"),
    ("cip", "01/0100", "The connection is already in use, or the slot points at the Ethernet module.", "The CPU's slot number, and other programs on the PLC.", "cip"),
    ("cip", "01/0113", "The PLC has no connection free.", "Close other programs or panels.", "cip"),
    ("cip", "01/0203", "The connection timed out.", "The network and the timeout.", "cip"),
    ("cip", "01/0204", "No answer in time.", "Is the slot empty? Then the network.", "cip"),
    ("cip", "01/0205", "Wrong parameter in the request.", "Path and slot.", "cip"),
    ("cip", "01/0311", "That port does not exist in the path.", "The path.", "cip"),
    ("cip", "01/0312", "That address does not exist in the path.", "The slot number.", "cip"),
    ("cip", "01/0315", "The path is wrong.", "The CPU's slot number.", "cip"),
    ("cip", "04", "The tag name could not be understood.", "Spelling, and External Access of the tag: Read Only or Read/Write.", "cip"),
    ("cip", "05", "The tag does not exist.", "Spelling, and Program:Name.Tag for a program tag.", "cip"),
    ("cip", "08", "The PLC does not support this request.", "The PLC model.", "cip"),
    ("cip", "0F", "No right to do this.", "Access rights of the tag and the PLC.", "cip"),
    ("cip", "13", "Too little data in the request.", "The data type and length.", "cip"),
    ("cip", "14", "The attribute is not supported.", "The PLC model.", "cip"),
    ("cip", "16", "The object does not exist.", "The PLC model and the tag.", "cip"),
    ("s7", "function refused by CPU", "PUT/GET is off, or the DB is optimized.", "Ask: where is PUT/GET", "s7"),
    ("s7", "Function not available", "This CPU does not offer that function.", "The CPU model.", "s7"),
    ("s7", "Item not available", "Wrong DB number, no such DB, or the address is outside it.", "DB number and offset.", "s7"),
    ("s7", "Address out of range", "The read goes past the end of the DB.", "Start plus size against the DB's length.", "s7"),
    ("s7", "Function not authorized for current protection level", "The PLC is password protected.", "The machine owner decides.", "s7"),
    ("s7", "Unreachable peer", "The PLC cannot be reached.", "IP, subnet, cable.", "s7"),
    ("ua", "BadSecurityChecksFailed", "A security check failed.", "Trust the certificate on both sides; same security policy.", "ua"),
    ("ua", "BadCertificateUntrusted", "The certificate is not trusted.", "Someone must trust it on the other side.", "ua"),
    ("ua", "BadCertificateTimeInvalid", "The certificate is expired or not valid yet.", "The clock of both computers, then the dates of the certificate.", "ua"),
    ("ua", "BadCertificateUriInvalid", "The application's name (URI) is not the one in its certificate.", "Make a new certificate after renaming a computer.", "ua"),
    ("ua", "BadIdentityTokenRejected", "The login was refused.", "User name, password, and whether anonymous is allowed.", "ua"),
    ("ua", "BadUserAccessDenied", "This user may not do that.", "The user's rights on the server.", "ua"),
    ("ua", "BadNodeIdUnknown", "That point does not exist.", "The node ID and its namespace number: browse again.", "ua"),
    ("ua", "BadNotReadable", "That point may not be read.", "Its access level on the server.", "ua"),
    ("ua", "BadSecurityPolicyRejected", "The server does not accept this security policy.", "Press Find endpoints and choose one it offers.", "ua"),
    ("ua", "BadTimeout", "It took too long.", "Network, server load, timeout.", "ua"),
    ("focas", "-17", "Wrong data from the Ethernet board.", "The maker's service.", "focas"),
    ("focas", "-16", "Socket error: no connection.", "CNC power, Ethernet cable, interface board, IP and port.", "focas"),
    ("focas", "-15", "The library file for this CNC series is missing.", "The FOCAS library files that belong to the series.", "focas"),
    ("focas", "-8", "Wrong handle number.", "Connect again.", "focas"),
    ("focas", "-7", "The library does not fit the CNC's version.", "Another library version.", "focas"),
    ("focas", "-2", "RESET or STOP was pressed.", "Connect again.", "focas"),
    ("focas", "-1", "The CNC is busy.", "Wait and try again.", "focas"),
    ("focas", "1", "The function is not available, or something must run before it.", "The FOCAS option on the CNC.", "focas"),
    ("focas", "4", "Wrong attribute, for example the axis number.", "The axis or data type.", "focas"),
    ("focas", "6", "The CNC does not have that option.", "The machine maker or FANUC.", "focas"),
    ("focas", "11", "Wrong path number.", "The path of a multi-path machine.", "focas"),
    ("focas", "15", "The CNC is in alarm.", "Clear the alarm.", "focas"),
    ("focas", "17", "The data is protected on the CNC.", "The machine owner decides.", "focas"),
    ("ethercat", "0011", "A change of state that is not allowed.", "Restart the master.", "ethercat"),
    ("ethercat", "0016", "Wrong mailbox settings.", "The right device file (ESI) and the configuration.", "ethercat"),
    ("ethercat", "0017", "Wrong sync manager settings.", "The right device file (ESI) and the configuration.", "ethercat"),
    ("ethercat", "001A", "Synchronization error.", "Restart master and drive, then power off and on. It stays: replace the device.", "ethercat"),
    ("ethercat", "001B", "No process data in time (watchdog).", "Restart master and drive, then power off and on. It stays: replace the device.", "ethercat"),
    ("ethercat", "001D", "Wrong output settings.", "The right device file (ESI) and the configuration.", "ethercat"),
    ("ethercat", "001E", "Wrong input settings.", "The right device file (ESI) and the configuration.", "ethercat"),
    ("ethercat", "0027", "Free run is not supported.", "Switch distributed clocks on.", "ethercat"),
    ("ethercat", "0028", "Synchronization is not supported.", "Switch distributed clocks off.", "ethercat"),
    ("ethercat", "002C", "Fatal synchronization error.", "Power off and on, then restart the master.", "ethercat"),
    ("drive", "F08501", "Siemens drive: the PLC's setpoints over PROFINET stopped.", "PLC in RUN, PROFINET cable, device name, same telegram in PLC and drive.", "sinamics"),
    ("drive", "AL.8E", "Mitsubishi servo: serial link to the PC is faulty.", "The cable, then the PC's port.", "mrj"),
    ("drive", "AL.8A", "Mitsubishi servo: the serial link went silent too long.", "The cable, and the time-out parameter of the amplifier.", "mrj"),
    ("ads", "1861", "No answer in time.", "The AMS route on both sides, and the firewall.", "ads"),
    ("dcom", "80070005", "Access denied.", "Windows user, DCOM rights, and the DCOM hardening update: the authentication level must be Packet Integrity.", "dcom2"),
)
CODES = tuple(Code(*row) for row in _RAW)

# the same shape as ask.TOPICS: title, key words, supporting words, lines, screen; then the sources
TOPICS = (
    ("Omron does not connect", "omron fins cx-programmer", "connect connection fail why problem not plc port node help timeout cp1l cj2m",
     ["CP / CJ / CS, FINS: port 9600, UDP or TCP.", "1. IP, subnet mask and FINS node number are set in CX-Programmer, built-in Ethernet.", "2. Omron's example makes the node number equal to the last number of the IP (… .2 = node 2).",
      "3. CJ2M: the rotary switch on the front must show the same node number.", "4. Each program needs its own node number.", "NJ / NX: use OPC UA if the CPU has it (port 4840).", "ProtoProbe has no FINS reader yet: ping and port check only."], "network", "fins-set nj"),
    ("Allen-Bradley does not connect", "allen bradley rockwell compactlogix controllogix logix micrologix", "connect connection fail why problem not plc port slot tag help",
     ["1. Port 44818 open? Network tools > Ports.", "2. Slot: that of the CPU, not of the Ethernet module.", "3. Tag not found: spelling, and External Access must be Read Only or Read/Write.", "4. Connection in use or refused: close other programs on the PLC.",
      "ProtoProbe has no EtherNet/IP reader yet. A gateway, or an OPC UA server such as Kepware, can read it."], "network", "cip"),
    ("Schneider does not connect", "schneider modicon m221 m241 m251", "connect connection fail why problem not plc port enable modbus help",
     ["M221: EcoStruxure Machine Expert Basic > Configuration > ETH1 > Security Parameters > tick Modbus Server. Port 502.", "M241 / M251: port 502; it can be changed by a script on an SD card, so ask.", "Then: Modbus test, choose Modbus TCP."], "modbus_test", "schneider schneider2"),
    ("Beckhoff TwinCAT does not connect", "beckhoff twincat ads", "connect connection fail why problem not plc port route ams help",
     ["ADS needs an AMS route on both sides: the other computer's IP and its AMS Net ID.", "Error 1861 = no answer in time: route missing or wrong, or port 48898 blocked.", "The PLC program answers on ADS port 851 (TwinCAT 3).",
      "ProtoProbe has no ADS reader. Ask for the OPC UA server or Modbus TCP on that PC."], "opcua_test", "ads"),
    ("Keyence does not connect", "keyence kv", "connect connection fail why problem not plc port help studio",
     ["KV Studio > Unit settings: IP address, and Upper Link Communication on. Port 8501.", "Power the PLC off and on afterwards (the machine owner decides).", "ProtoProbe has no Keyence reader: port check only."], "network", "kv"),
    ("Panasonic does not connect", "panasonic fpwin mewtocol", "connect connection fail why problem not plc port help fp0h fp7",
     ["FP0H: FPWIN > System registers > Ethernet > System connections: MEWTOCOL-COM slave, TCP, server, port 9094.", "FP7: a user connection as server, with its own port number. Each connection needs another port.",
      "ProtoProbe has no MEWTOCOL reader: port check only. Ask for Modbus on that PLC."], "network", "fp0h"),
    ("FANUC CNC does not connect", "fanuc focas", "cnc connect connection fail why problem not machine port option help",
     ["1. The CNC needs FOCAS over Ethernet. Older or basic controls: an option from FANUC or the machine maker.", "2. On the CNC (SYSTEM key, Ethernet / FOCAS page): IP address, TCP port 8193.", "3. Port 8193 open? Network tools > Ports.",
      "4. Error -16 = no connection. -15 = library for this CNC series missing. -1 = busy, try again.", "ProtoProbe has no FOCAS reader: ping and port check only."], "network", "focas focas-set cnc"),
    ("Data from a CNC", "cnc haas mazak okuma heidenhain sinumerik mtconnect hurco brother citizen", "mitsubishi siemens data read connect connection machine which how port tool spindle not fail",
     ["FANUC: FOCAS, port 8193 (option on the CNC).", "Siemens 840D sl / 828D: OPC UA, port 4840. Needs the licence 'Access MyMachine / OPC UA', an administrator password, port 4840 open in the control's firewall, connector X130, and a restart.",
      "Haas (Next Gen): MTConnect on 8082, or Setting 143 = port for data collection. Do not use 8082 or 9090 to 9999 for Setting 143.", "Mitsubishi M70 / M80 / M800: port 683.",
      "Heidenhain TNC 640 / TNC7: OPC UA with option 56; older way: option 18.", "Mazak, Okuma, Hurco: MTConnect, often port 5000 or 7878. Often an option of the machine maker.",
      "ProtoProbe can test the OPC UA ones; for the others only ping and ports. No spindle data by option? Wire the cycle signal to a gateway input."], "opcua_test", "cnc sinumerik haas focas-set"),
    ("BACnet MS/TP does not work", "mstp", "bacnet connect connection fail why problem not device missing rs485 wire token mac help find",
     ["Serial BACnet on RS485. Check in this order:", "1. A and B not swapped. One line from device to device, no star.", "2. 120 ohm at the two ends only.", "3. Shield earthed at one end only.", "4. Same speed everywhere: one wrong device disturbs all.",
      "5. Every MAC number once: 0 to 127 for masters.", "6. Some devices missing: Max Masters must be at least the highest MAC number.", "ProtoProbe reads BACnet/IP only: use a BACnet router (MS/TP to IP)."], "connections", "mstp"),
    ("BACnet/IP finds no device", "bacnet bbmd who-is", "ip connect connection fail why problem not device missing find port help",
     ["1. The right network adapter: Ethernet, not Wi-Fi.", "2. Port 47808 UDP allowed in Windows Firewall and in the network.", "3. The same subnet: the search does not cross a router. Another subnet or a VPN needs a BBMD in the building.",
      "4. Every device number (instance) only once.", "5. Seen by one tool and not by the BMS: some systems ignore a direct answer."], "connections", "bacip"),
    ("Servo or drive does not communicate", "servo sinamics asda v90 melservo servopack", "drive connect connection fail why problem not motor read speed torque alarm help monitor profinet",
     ["A servo usually talks to its PLC over EtherCAT, PROFINET, CC-Link IE or MECHATROLINK. Do not tap into that cable: read speed, torque and alarm from the PLC's own tags.",
      "Siemens drive F08501: setpoints from the PLC stopped. PLC in RUN, cable, device name, same telegram on both sides.", "Delta ASDA-B2: RS485 Modbus on CN3. Set P3-00 station, P3-01 speed, P3-02 format (6 = RTU 8 N 2, 7 = RTU 8 E 1, 8 = RTU 8 O 1). Then Modbus test, choose Modbus RTU (serial).",
      "Mitsubishi AL.8E / AL.8A: serial link to the PC: cable, then the time-out parameter.", "EtherCAT drive: type the AL status code here, for example  ethercat 001B"], "modbus_test", "sinamics asda mrj ethercat"),
    ("EtherCAT drive does not run", "ethercat", "servo connect connection fail why problem not op state drive help",
     ["1. Read the drive's AL status code in the PLC software and type it here, for example  ethercat 001B", "2. Settings codes (0016, 0017, 001D, 001E): wrong device file (ESI) or configuration.", "3. Running codes (001A, 001B, 002C): restart master and drive, then power off and on.",
      "4. Cable in the IN socket, out of the OUT socket, in the order of the project.", "A laptop cannot listen on EtherCAT as on normal Ethernet: read the values from the PLC."], "", "ethercat"),
    ("Fast signals", "highspeed fast encoder pulse pulses millisecond ms microsecond", "plc counter read signal missed miss count servo motion log value",
     ["A laptop or gateway asks the PLC a few times a second. Anything shorter is missed, in every tool.", "1. Count in the PLC (high-speed counter input) and read the total: no pulse is lost.", "2. Short event: let the PLC hold the bit until it is read, or count it.",
      "3. A curve (speed, torque, press force): store it in the PLC in an array with a time, and read the whole array. Or use the trace of the PLC software.", "4. Rule: read at least twice as often as the shortest thing you must see.",
      "The PLC programmer adds 1 to 3. ProtoProbe never writes."], "live_values", "fast"),
    ("InTouch (AVEVA) by OPC UA", "intouch aveva wonderware", "opc opcua connect connection scada certificate port fail not read server help",
     ["1. Switch the OPC UA server on in the InTouch Application Manager. Default port 48032.", "2. Windows Firewall must allow InTouch.OPCUA.ServiceHost.exe.", "3. OPC UA test: opc.tcp://IP:48032 > Find endpoints. The first try is refused: that is normal.",
      "4. On the InTouch PC the refused certificate lies in C:\\ProgramData\\AVEVA\\PCS\\OPC UA Rejected Client Certificates\\certs. Its owner imports it to Local Machine > Trusted People and deletes it from that folder.", "5. Connect again with a login."], "opcua_test", "intouch"),
    ("Ignition by OPC UA", "ignition", "opc opcua connect connection scada certificate port fail not read server help",
     ["1. OPC UA test: opc.tcp://IP:62541 > Find endpoints. The gateway's OPC UA page shows the real port.", "2. Refused: on the Ignition gateway page, its menu Connections, OPC, Security Settings, Server tab: the certificate is under Quarantined. Its owner presses Trust.",
      "3. Connect again with a login."], "opcua_test", "ignition"),
    ("WinCC by OPC UA", "wincc", "opc opcua connect connection scada siemens certificate port fail not read server help",
     ["1. The OPC UA server must be switched on in the WinCC project. Its port is in the project's OPC settings.", "2. OPC UA test: opc.tcp://IP:port > Find endpoints.", "3. Refused: the owner moves ProtoProbe's certificate from the folder 'rejected' to 'certs' on the WinCC PC.",
      "4. Still refused: port and firewall."], "opcua_test", "wincc"),
    ("Kepware by OPC UA", "kepware kepserver kepserverex", "opc opcua connect connection scada certificate port fail not read server help",
     ["1. OPC UA Configuration Manager on that PC: an endpoint on the network card, not only localhost. Default port 49320.", "2. Windows Firewall: allow TCP 49320 inwards.", "3. Refused: Trusted Clients > trust ProtoProbe's certificate. Then reinitialize the runtime.",
      "4. Login: anonymous is off by default, so type a user."], "opcua_test", "kepware"),
    ("OPC DA (classic) does not connect", "dcom da classic opcda", "opc connect connection fail why problem not server windows access denied help",
     ["OPC DA goes through Windows DCOM. Since Microsoft's hardening update both sides need the authentication level Packet Integrity or higher.", "Access denied (0x80070005): user, DCOM rights, or that update.",
      "Simplest: use the OPC UA side of the same server, or a DA to UA gateway. OPC UA does not use DCOM.", "ProtoProbe reads OPC UA only."], "opcua_test", "dcom dcom2"),
    ("Industrial PC (soft PLC)", "ipc softplc soft-plc industrial", "pc plc connect connection fail why problem not read help data windows",
     ["Windows and the soft PLC can have different network ports and IPs: ask which port belongs to the PLC.", "Ways in, best first: 1. OPC UA server. 2. Modbus TCP. 3. The PLC's own protocol.", "Windows Firewall on that PC blocks by default: its owner must allow the port.",
      "See what is open: Network tools > Ports of one device.", "Logs on that PC (CSV) open in Files and logs > Log lab."], "network", ""),
    ("OPC UA refused (certificate)", "certificate trust trusted untrusted rejected quarantined", "opcua connect connection fail why not server login help",
     ["Trust is needed on both sides.", "1. Connect once: the server puts ProtoProbe's certificate in its rejected or quarantined list.", "2. The server's owner trusts it there.", "3. Connect again with the same security policy.",
      "Clock wrong on one computer, or a computer renamed after its certificate was made: also refused.", "Type the error name here, for example  BadCertificateUntrusted"], "opcua_test", "ua ignition"),
    ("RS485 line faults", "termination terminator bias crc noise polarity", "rs485 modbus mstp wire cable fail error problem line resistor",
     ["1. One line from device to device, short branches, no star.", "2. 120 ohm at the two ends only.", "3. A and B the same everywhere. Makers name them differently: swap once to try.", "4. Shield earthed at one end only, and away from motor cables.",
      "5. Same speed and parity everywhere; every station number once.", "6. CRC errors that come and go: noise, a loose wire, or two devices with one number."], "modbus_test", "mstp"),
    ("Connected, then it drops", "drops drop dropping disconnect disconnects disconnecting intermittent intermittently sometimes", "connect connection why problem plc not help s7 siemens mitsubishi omron",
     ["1. Another device with the same IP? Network tools > Devices.", "2. Another program took the PLC's last free connection: close panels and software one by one.", "3. Cable or switch port: try another.", "4. Polling too fast: use a longer interval.",
      "5. See it happen: Network tools > Capture traffic."], "network", "s7 cip"),
)


def _flat(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _named(asked_words):
    """Families the question names."""
    return {f for f, (_t, words) in FAMILIES.items() if set(words.split()) & asked_words}


def find(question):
    """[Code] for the error codes typed in a question, or []. A short number counts only when its protocol is named or the question says code / error / exception."""
    low = question.lower()
    told = set(re.findall(r"[a-z][a-z0-9/]*", low))
    families, talk = _named(told), told & {"code", "codes", "error", "errors", "exception", "alarm", "fault", "status"}
    flat, hits = _flat(question), []
    for c in CODES:                                                            # names: BadTimeout, item not available, F08501, AL.8E
        name = _flat(c.code)
        if len(name) >= 8 and not name.isdigit() and name in flat:
            hits.append(c)
    if hits:
        return hits
    for token in re.findall(r"(?<![\w./:-])(-?(?:0x)?[0-9a-z][0-9a-z./]*?h?)(?![\w/:-]|\.\d)", low):
        plain = re.sub(r"^0x|h$", "", token).strip(".").upper()
        if not re.search(r"\d", plain) and plain not in ("0A", "0B", "C0DE"):
            continue
        for c in CODES:
            short = len(c.code.lstrip("-")) <= 2
            same = plain == c.code.upper() or c.family == "drive" and _flat(plain) == _flat(c.code)
            if c.family in ("modbus", "focas", "cip", "ethercat") and re.fullmatch(r"-?[0-9A-F]+", plain):
                same = same or plain.lstrip("0") == c.code.lstrip("0") and plain != "0"
                same = same or c.family == "modbus" and {"10": "0A", "11": "0B"}.get(plain) == c.code
            if c.family == "cip" and "/" in c.code:
                same = same or plain.lstrip("0") in (c.code[3:].lstrip("0"), c.code.replace("/", "").lstrip("0"))
            if not same:
                continue
            clear = re.search(r"[A-F]", plain) and not short and len(plain) >= 4 or len(plain) >= 5
            if c.family in families or (not families and (talk or clear)):
                if c not in hits:
                    hits.append(c)
    if "exception" in told and not families - {"modbus"}:
        hits = [c for c in hits if c.family == "modbus"] or hits
    return hits


def search(text):
    """Codes for the window's search box: every typed word must be in the row."""
    asked = text.lower().split()
    return [c for c in CODES if all(w in " ".join((FAMILIES[c.family][0], FAMILIES[c.family][1], c.code, c.meaning, c.check)).lower() for w in asked)]


def text_of(codes):
    """The answer for codes, the same look as every other answer."""
    out = []
    for c in codes[:5]:
        out += [f"{FAMILIES[c.family][0]}: {c.code}", f"  Meaning: {c.meaning}", f"  Check: {c.check}", f"  Source: {SOURCES[c.source][0]}"]
    if len(codes) > 1:
        out.append("The same code means something else per protocol: add its name, for example  modbus " + codes[0].code)
    return "\n".join(out)


def hint(error_text, protocol=None):
    """One short sentence for an error ProtoProbe just met (Mitsubishi end code or a Siemens refusal), or ""."""
    if protocol in (None, "mc_protocol_3e"):
        m = re.search(r"end code error: 0x([0-9A-Fa-f]{4})", error_text)
        c = m and next((c for c in CODES if c.family == "mc" and c.code == m.group(1).upper()), None)
        if c:
            return f"{c.meaning} Check: {c.check}"
    if protocol == "s7comm":
        c = next((c for c in CODES if c.family == "s7" and c.code.lower() in error_text.lower()), None)
        if c:
            return f"{c.meaning} Check: {c.check}"
    return ""
