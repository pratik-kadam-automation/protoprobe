"""Questions the way people type them (spelling slips, broken grammar, Hindi-English) -> the first line of the answer. Each answer was read and found right once;
a change that moves one of them must be looked at. New words people use: add the question here."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ask  # noqa: E402

CASES = """
plc not conecting | No answer from a PLC
plc is not comming online what to do | No answer from a PLC
siemens plc not conect | Siemens does not connect
semens s7 1200 connection faild | Siemens S7-1200
simens 1500 not reading data | Siemens S7-1500
mitsubshi plc not connecting | Mitsubishi does not connect
mitsibishi fx5 how conect | Mitsubishi FX5U
mitsubishi fx5u slmp setting where is | Mitsubishi FX5U
omran plc port | Omron CP / CJ / CS
omron cp1e not comunicating | Omron CP / CJ / CS
alen bradly plc how to conect | Allen-Bradley does not connect
allen bradley tag not coming | Allen-Bradley does not connect
delta plc rs485 not working | Delta DVP
dalta plc modbus | Delta DVP
shneider plc ip address | I don't know the PLC's IP
schnieder m221 modbus not enable | Schneider M221
panasonik fp7 | Panasonic FP0H / FP7
keyance plc | Keyence KV-8000
bekhoff plc | Beckhoff TwinCAT 3
fanuk cnc data | FANUC CNC
yokogava plc | Yokogawa FA-M3V (F3SP71 / F3SP76)
wekon plc modbus | Wecon LX3V / LX5V
plc connect nahi ho raha | No answer from a PLC
plc ka ip kaise pata kare | I don't know the PLC's IP
value galat aa rahi hai | Wrong or strange number
modbus data nahi aa raha | Modbus over RS485
ip address nahi pata | I don't know the PLC's IP
i dont know plc ip | I don't know the PLC's IP
how find ip of plc | I don't know the PLC's IP
what ip i give to my laptop | Set the laptop's IP
laptop ip how to change | Set the laptop's IP
value is comming wrong | Wrong or strange number
temprature showing 2500 but hmi 250 | Wrong or strange number
reading is 10 times more than hmi | Wrong or strange number
value is negative why | Wrong or strange number
float not correct | Wrong or strange number
values not updating | A value does not change
value stuck not changing | A value does not change
connection comes and goes | Connected, then it drops
it gets disconnected after some time | Connected, then it drops
plc disconect again and again | Connected, then it drops
rs485 wireing how to | Modbus over RS485
modbus no responce | No answer from a PLC
meter not reading | Modbus over RS485
energy meter kwh wrong | Energy meter (Modbus)
how to take kwh from meter | Modbus over RS485
what is baud rate | Modbus over RS485
which cable i need | Which cable
can this software stop my machine | Is it safe for the machine
is it safe to connect on running machine | Is it safe for the machine
can i change value in plc from here | Write a value to the PLC
how to on motor from this | Write a value to the PLC
will it damage plc | Is it safe for the machine
how to get tag list | Find or add tags
i have no tag list what to do | No tag list and no program
dont have plc program | No tag list and no program
plc password i dont know | PLC password or locked program
plc program locked | PLC password or locked program
how to make chart | Which chart
graph not showing | Look at old logs
open old data file | Look at old logs
excel me data chahiye | Save readings to a file (Excel)
save data to excel | Save readings to a file (Excel)
how i save reading in file | Save readings to a file (Excel)
take screenshot of graph | Save the chart as a picture
send error to you | Report a problem
app is hang | Report a problem
software not working | Report a problem
how to do oee | OEE
count is not matching | Counter formula
production count wrong | Counter formula
which plc supported | Which PLCs it reads
what all plc it can read | Which PLCs it reads
does it support profinet | PROFINET and PROFIBUS
opc conection refused | OPC UA
certficate error opc | OPC UA refused (certificate)
intuch connect | InTouch (AVEVA) by OPC UA
ignetion opc | Ignition by OPC UA
mqtt data not going | MQTT
data not going to cloud | Dashboard or VPN
vpn not connecting | Dashboard or VPN
node red how to open | Node-RED in the Test lab
how to test without machine | Practise without a PLC
no machine here how i learn | Practise without a PLC
what is this app for | What ProtoProbe does, and where to start
what can you do | What ProtoProbe does, and where to start
help me | What ProtoProbe does, and where to start
where i start | What ProtoProbe does, and where to start
i am new how to start | What ProtoProbe does, and where to start
what should i check on site first | First visit to a machine
put get kaha hai | PUT/GET on a Siemens PLC
putget enable kaise kare | PUT/GET on a Siemens PLC
optimised block kya hai | Optimized block access
db not reading optimise | Optimized block access
bacnet device not showing | BACnet/IP building controller
servo not comunicating | Servo or drive does not communicate
vfd modbus setting | Modbus over RS485
port 502 is closed | Port 502 is used by: Delta AS / AH; ABB AC500; Fatek; Any PLC or drive with Modbus; Energy meter (Modbus); Schneider M221; Schneider M241 / M251; Yaskawa MP (iec types)
ping ok but not connecting | No answer from a PLC
ping working but plc not connect | No answer from a PLC
firewall problem | Firewall
tell me a joke | I have no written answer for that. I can answer about:
what is weather today | I have no written answer for that. Did you mean one of these? Type its name:
price of plc | I have no written answer for that. Did you mean one of these? Type its name:
acme plc how to connect | Acme
my plc is not talking with laptop | No answer from a PLC
seimens plc ip not pinging | No answer from a PLC
s71200 connect problem | Siemens S7-1200
fx5 not giving data | Mitsubishi FX5U
melsec q connection timeout | Mitsubishi does not connect
gx works me port kaha set karna hai | Mitsubishi FX5U
mitsubishi input x20 not correct | Mitsubishi does not connect
ab plc micrologix cable | Allen-Bradley MicroLogix / SLC
rockwel plc read possible | Allen-Bradley does not connect
abb drive not reading modbus | ABB ACS580 drive
danfos drive parameter for modbus | Danfoss FC 300 drive
yaskawa vfd modbus | Yaskawa GA700 / A1000 drive
lenz drive | Lenze i550 drive
schnider energy meter | Energy meter (Modbus)
selec meter address | Selec MFM384 / MFM383 meter
l&t meter modbus | Modbus over RS485
temperature controller selec | Any PLC or drive with Modbus
which usb cable for rs485 | Modbus over RS485
how many meter in one line rs485 | Modbus over RS485
a and b wire reverse | Which cable
slave id not know | Modbus over RS485
what is holding register | Modbus register types
difference between input register and holding register | Modbus register types
illegal address error | Illegal address or function
crc error coming | RS485 line faults
timeout error coming | No answer from a PLC
what is rack slot | Rack and slot
what is mqtt | MQTT
laptop showing different network | Set the laptop's IP
plc ip 192.168.1.50 what i put in laptop | Set the laptop's IP
how to scan network | I don't know the PLC's IP
find all devices in network | I don't know the PLC's IP
two plc same ip | Two devices with the same IP
can i read 2 plc same time | Several PLCs at once
how to delete connection | Edit or remove a connection
how to add tag | Find or add tags
how to add new machine | Commission a machine
import excel tag list | Find or add tags
tia portal tags export | Siemens does not connect
how to read ladder | Read drawings or a PLC program
pdf drawing not reading | Read drawings or a PLC program
how to see trend | Which chart
live graph | PLC and Node-RED on one chart
how to zoom graph | Look at old logs
compare yesterday and today data | Compare two days or batches
logbook matching how | Compare with the logbook
kwh per heat | Power and energy formula
power factor formula | Power and energy formula
4 to 20 ma value convert | Scaling formula
pressure value scaling | Scaling formula
word swap | 32-bit value from two registers
bit read in siemens | Siemens does not connect
machine id where to get | Machine, gateway and deployment ID
m300 setup | Send to the gateway
teltonika router setup | Teltonika router
report pdf kaise banaye | Make a report
licence expired | Licence or trial
license problem | Licence or trial
app update how | Update or version
which version is this | Update or version
no internet will it work | Does it need internet
need internet | Does it need internet
run as administrator why | Run as administrator
wireshark file open | See the network traffic
fanuc cnc spindle load | FANUC CNC
siemens 828d | Siemens SINUMERIK 840D sl / 828D
bacnet ahu controller | Chiller, AHU or HVAC
chiller data | Chiller, AHU or HVAC
elevator plc | Elevator
robot kuka | Kuka
i hate this | I have no written answer for that. I can answer about:
thank you | I have no written answer for that. I can answer about:
plc comunication error showing in hmi | No answer from a PLC
my fx3u not reading protoprobe | Mitsubishi FX3U
s7 300 cp343 connect | Siemens S7-300
siemens drive g120 modbus parametr | Siemens SINAMICS G120
omron nj opcua | Omron NJ / NX with OPC UA
wago 750 modbus adress | WAGO PFC200
plc is connected but tag value all zero | All values are zero
what is exception code 3 | Modbus exception: 3
slave not respond | No answer from a PLC
energy meter value not match with display | Energy meter (Modbus)
voltage showing 23000 | Wrong or strange number
meter showing 0 kwh | All values are zero
rs232 cable pinout for fx | Which cable
usb to rs485 driver | COM port
com port not showing | COM port
which com port | COM port
access denied com port | COM port
how to give static ip windows 10 | Set the laptop's IP
ping timeout | No answer from a PLC
destination host unreachable | No answer from a PLC
how fast it can read | How often it reads
polling time change | How often it reads
how to export live data | Save readings to a file (Excel)
chart colour change | Look of the app
dark mode off | Look of the app
should i stop plc before connect | Is it safe for the machine
is my data going to internet | Does it need internet
save project | Save or open your work
machine stopped after i connect | The machine stopped
make plc program for me | Work on the PLC's program
convert ladder to structured text | Work on the PLC's program
how to take plc backup | Work on the PLC's program
upload program from plc | Work on the PLC's program
download to plc | Work on the PLC's program
ai check tags | AI check of the tags
ai answer wrong | AI check of the tags
contact number support | Report a problem
furnace tap count | Counter formula
reject count not available | OEE
plc got stop when i plug laptop | The machine stopped
line tripped after connecting protoprobe | The machine stopped
s7 1200 stopped after i read | The machine stopped
plc hang after reading | The machine stopped
software hang after connect | Report a problem
plc crashed when i connect | The machine stopped
negative temperature coming 65530 | Wrong or strange number
can it control vfd | Write a value to the PLC
fx5u all values zero | All values are zero
hmi and plc comunication fail | No answer from a PLC
siemens s7 1200 password protected | PLC password or locked program
i want to write bit in s7 1200 | Write a value to the PLC
which ip adress for laptop if plc is 192.168.1.50 | Set the laptop's IP
modbuss slave adress how to know | Modbus over RS485
yesterday it was working today not | No answer from a PLC
connection ok but no value | A value does not change
gateway not sending data | Send to the gateway
temp value is 10x | Wrong or strange number
how i confirm the tag is right | Commission a machine
how many plc i can connect | Several PLCs at once
what is baudrate parity | Modbus over RS485
fx5u x input octal or hex | Mitsubishi inputs, outputs, timers and counters
counter value of c5 fx5u | Mitsubishi inputs, outputs, timers and counters
get kwh from elite 440 meter | Energy meter (Modbus)
how to record wireshark | See the network traffic
batch compare how | Compare two days or batches
export chart to pdf | Save the chart as a picture
usb cable for siemens s7 200 | Siemens S7-200
simens 1200 put get wher to on | PUT/GET on a Siemens PLC
omron cj2m node no problem | Omron CP / CJ / CS
delta plc tcp port no | Delta DVP
mitsubishi a1sj plc | Mitsubishi does not connect
keyence kv 7500 error | Keyence KV-8000
meter slave id change how | Modbus over RS485
plc showing in scan but not connect | I don't know the PLC's IP
modbus device not found in scan | No answer from a PLC
i want temperature graph | Which chart
opc server login asking | OPC UA
kepware port | Kepware by OPC UA
how connect protoprobe to dashboard | Dashboard or VPN
visit photo where store | First visit to a machine
how to send tags to ai | AI check of the tags
node red chart line not coming | PLC and Node-RED on one chart
abb plc port | ABB AC500
lathe machine cnc data | Data from a CNC
ups modbus | Modbus over RS485
weighing scale rs232 | Modbus over RS485
what is subnet mask | Subnet mask: Says which part of the IP address is the network. With 255.255.255.0 the first three numbers must be equal for two devices to talk directly.
beckhof ads route | Beckhoff TwinCAT 3
s7 1500 opc ua certificate | OPC UA refused (certificate)
"""


class People(unittest.TestCase):
    def test_each_question_gets_the_answer_that_was_checked(self):
        for line in CASES.strip().splitlines():
            question, start = line.split(" | ")
            with self.subTest(question):
                self.assertEqual(ask.answer(question)[0].splitlines()[0], start)

    def test_every_phrase_leads_to_a_topic(self):
        titles = [t[0] for t in ask.TOPICS]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual([t for _rx, t in ask.PHRASES if t not in titles], [])


if __name__ == "__main__":
    unittest.main()
