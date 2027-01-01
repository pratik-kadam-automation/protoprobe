"""glossary.py -- "what is ...?": one short, general explanation of a word used on site. Words with a live answer on this laptop (ip, wifi) also name the command to run.
Only general knowledge that does not depend on a maker or a site; settings stay in ask.py and plc_guide.py."""
import re

ASKED = re.compile(r"^(?:please )?(?:tell me )?(?:(?:what|wat|whats|what's) ?(?:is|are|do you mean by|does)?|meaning of|define|explain|full form of)\s+(?:an? |the |meant by |meaning of |full form of )*(.+?)(?: mean| means| stand for)?$")
ALSO = re.compile(r"^(.+?) (?:meaning|full form|definition|kya hai|kya hota hai|matlab|means what|is what)$")

# word and its other names | explanation | command that shows it on this laptop, or ""
WORDS = """
IP address; ip, ip addres, ip adress, ipaddress, ip number | The number of a device on the network, for example 192.168.1.50. Every device needs its own. Two devices can talk directly when their numbers are in the same network, usually when the first three parts are equal. | ip
Wi-Fi; wifi, wi fi, wireless, wlan, hotspot | Network by radio instead of a cable. A PLC is normally reached by cable, so the laptop can use Wi-Fi for internet and the cable for the PLC at the same time, if the two networks have different numbers. | wifi
Internet; net | The worldwide network. Reading a PLC does not need it; sending data to a cloud does. | internet
Subnet mask; subnet, mask, netmask | Says which part of the IP address is the network. With 255.255.255.0 the first three numbers must be equal for two devices to talk directly. | ip
Default gateway; default gateway ip | The router's address. A device uses it to reach other networks. For a direct cable to a PLC leave it empty. |
IoT gateway; iot gateway, industrial gateway, edge gateway | A small computer beside the machine. It reads the PLC and sends the values to the server. |
Router | Joins two networks, for example the plant network and the internet. |
Network switch; switch, ethernet switch | Joins several devices of one network by cable. |
LAN; local network, local area network | The network inside one place: the devices joined by cable or Wi-Fi there. | ip
Ethernet; lan cable, rj45 | Network by cable. PLCs with an RJ45 socket usually use it. | ip
DHCP; automatic ip | The router gives each device its IP address. A PLC should have a fixed address instead, or it can change. |
Static IP; fixed ip | An IP address typed in by hand, which does not change. |
DNS | Turns a name into an IP address. Typing the IP address directly does not need it. |
MAC address; mac, mac id | The fixed number built into a network card, such as 00-11-22-33-44-55. Its first half tells the maker. |
Network port; tcp port, port number, port | A number that tells which program on a device is meant. Modbus TCP 502, Siemens S7 102, OPC UA 4840, MQTT 1883. See who uses one here: who 1883 |
TCP; tcp ip, tcp/ip | A network connection that checks that everything arrives. UDP sends without checking. |
UDP | Sends without checking that it arrives. Some Mitsubishi PLCs are set to UDP. |
Ping | Asks a device "are you there?". An answer means the cable and the IP address are right. It does not prove that the PLC can be read. Type: ping IP |
Firewall | Blocks network traffic that is not allowed. |
VPN | A protected tunnel to another network over the internet. | ip
PLC; programmable logic controller | The controller of the machine: it reads sensors, runs the program and switches outputs. |
HMI; human machine interface, touch panel | The operator's screen on the machine. It shows PLC values, so compare with it. |
SCADA | Software that shows and records many machines on one screen. |
Sensor | Measures or detects something, such as temperature or a part passing, and gives it to the PLC. |
VFD; drive, inverter, variable frequency drive, ac drive | Controls the speed of a motor. Many can be read by Modbus RS485. |
Encoder | Gives pulses as a shaft turns. The PLC counts them to get speed, length or position. |
Energy meter; mfm, multifunction meter, multi function meter | Measures voltage, current, power and energy. Most give their values by Modbus RS485. |
Modbus | A simple, common way to read values by number (registers). Over RS485 it is Modbus RTU, over the network Modbus TCP (port 502). |
Modbus RTU; rtu | Modbus over a serial line, usually RS485. Speed, parity and device ID must equal the device's own settings. |
Modbus TCP | Modbus over the network, normally port 502. |
RS485; rs 485, rs-485 | A two-wire line (A and B) that joins several devices. Each needs its own device ID. Wrong way round: nothing answers, so swap A and B once. | com
RS232; rs 232, rs-232 | An older serial line for one device and a short cable. | com
COM port; serial port | The name Windows gives a serial or USB-RS485 adapter, for example COM5. | com
CH340; usb converter, usb rs485 converter, usb to rs485 | The chip in many USB-RS485 adapters. Windows shows the adapter as a COM port. | com
Slave ID; device id, unit id, station number, slave address | The number of one device on a Modbus line, 1 to 247. Two devices must not have the same. |
Register; modbus register | A numbered place that holds 16 bits. A 32-bit value uses two. |
Tag | The name of one value, such as Motor_Current, with its address in the PLC. |
Float; float32, real | A number with decimals, in two registers. If it looks like nonsense, the word order is wrong: try CDAB. |
Integer; int, int16 | A whole number. In 16 bits: -32768 to 32767. |
Byte order; word order, cdab, abcd, endian | Which half of a 32-bit value comes first. Wrong order gives a huge or tiny number. |
Polling; polling time | Asking for the values again and again, for example every 2 seconds. |
Instantaneous value; inst, inst value, instantaneous | The value at this moment, such as temperature, speed or kW. A receiver shows its average, so never use it for a running total. |
Cumulative value; cum, cumulative, running total, totalizer | A total that only goes up, such as kWh or a part counter. The receiver works out last minus first. Sent as instantaneous it gets averaged, which means nothing. |
Delta value; delta | Only what was added since the last message. The receiver adds them up. |
kW | Power at this moment. Instantaneous. |
kWh; unit of electricity, kilowatt hour | Energy used: 1 kW for one hour. It only goes up, so it is cumulative. dkWh usually means the kWh added since the last message. |
JSON | Text with names and values, such as {"data": {"Speed": 12.5}}. Most gateways send it. Check one: Files and logs > Check sent data |
Payload; mqtt payload | The content of a message. |
Webhook | A web address that receives data: the sender posts JSON to it when something happens. |
API; rest api | A way for two programs to exchange data. |
MQTT broker; broker, mosquitto | The post office for MQTT: devices send messages to it, and it passes them to everyone who subscribed. This laptop's own uses port 1883. |
MQTT topic; topic | The name a message is sent under, such as plant/line1/data. Receivers subscribe to it. |
QoS | How surely MQTT delivers: 0 once without checking, 1 at least once (can come twice), 2 exactly once. |
Node-RED; nodered, node red | A program with boxes and wires that moves data. On a gateway it reads the PLC and sends the values. |
InfluxDB; influx | A database for values with a time. |
OPC UA | A standard way to read PLC and SCADA values by name over the network, usually port 4840. |
PROFINET | Siemens' network between a PLC and its modules. ProtoProbe does not read it; it reads the PLC itself. |
CAN bus; can, canopen | A two-wire bus inside machines and vehicles. ProtoProbe does not read it. |
Ladder logic; ladder, ladder diagram | A PLC program drawn like a wiring diagram. |
Downtime | The time the machine should run but does not. |
Cycle time | Seconds from one part to the next. |
"""


def _table():
    out = {}
    for line in WORDS.strip().splitlines():
        names, text, command = (part.strip() for part in line.split("|"))
        title, _, more = names.partition(";")
        for name in [title, *more.split(",")]:
            out[_plain(name)] = (title.strip(), text, command)
    return out


def _plain(text):
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", text.lower().replace("wi-fi", "wifi")).split())


TABLE = _table()


def find(question):
    """-> (title, explanation, command or '') when the question only asks what one of the words is, else None."""
    text = question.lower().strip(" ?.!")
    m = ASKED.match(text) or ALSO.match(text)
    return TABLE.get(_plain(m[1])) if m else None
