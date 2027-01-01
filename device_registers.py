"""device_registers.py -- register lists of devices, copied from the maker's manual, so that nobody and no AI has to guess an address. Data only.
A device is added only with its manual as the source; word_order only when it was seen on a real device. Addresses count from 0."""
import collections
import re

Device = collections.namedtuple("Device", "name rx source register data_type word_order order_note rows")   # rows: {address: (what it is, unit, kind)}; unit None = the manual leaves it to the setting of the device

_I, _C = "instantaneous", "cumulative"
_MFM384 = {0: ("Voltage V1N", "V", _I), 2: ("Voltage V2N", "V", _I), 4: ("Voltage V3N", "V", _I), 6: ("Average voltage LN", "V", _I), 8: ("Voltage V12", "V", _I), 10: ("Voltage V23", "V", _I), 12: ("Voltage V31", "V", _I),
           14: ("Average voltage LL", "V", _I), 16: ("Current I1", "A", _I), 18: ("Current I2", "A", _I), 20: ("Current I3", "A", _I), 22: ("Average current", "A", _I), 24: ("kW1", "kW", _I), 26: ("kW2", "kW", _I), 28: ("kW3", "kW", _I),
           30: ("kVA1", "kVA", _I), 32: ("kVA2", "kVA", _I), 34: ("kVA3", "kVA", _I), 36: ("kVAr1", "kVAr", _I), 38: ("kVAr2", "kVAr", _I), 40: ("kVAr3", "kVAr", _I), 42: ("Total kW", "kW", _I), 44: ("Total kVA", "kVA", _I),
           46: ("Total kVAr", "kVAr", _I), 48: ("PF1", "", _I), 50: ("PF2", "", _I), 52: ("PF3", "", _I), 54: ("Average PF", "", _I), 56: ("Frequency", "Hz", _I), 58: ("kWh", "kWh", _C), 60: ("kVAh", "kVAh", _C), 62: ("kVArh", "kVArh", _C)}
_AREAS = (("A-B", "B-C", "C-A", "L-L Avg"), ("A-N", "B-N", "C-N", "L-N Avg"))
_PM2000 = {2699: ("Active Energy Delivered (into load)", "kWh", _C), 2701: ("Active Energy Received", "kWh", _C), 2707: ("Reactive Energy Delivered", "kVARh", _C), 2715: ("Apparent Energy Delivered", "kVAh", _C),
           2999: ("Current A", "A", _I), 3001: ("Current B", "A", _I), 3003: ("Current C", "A", _I), 3005: ("Current N", "A", _I), 3009: ("Current Avg", "A", _I),
           **{3019 + 2 * i: (f"Voltage {w}", "V", _I) for i, w in enumerate(_AREAS[0])}, 3027: ("Voltage A-N", "V", _I), 3029: ("Voltage B-N", "V", _I), 3031: ("Voltage C-N", "V", _I), 3035: ("Voltage L-N Avg", "V", _I),
           **{3053 + 8 * g + 2 * i: (f"{what} {w}", u, _I) for g, (what, u) in enumerate((("Active Power", "kW"), ("Reactive Power", "kVAR"), ("Apparent Power", "kVA"))) for i, w in enumerate(("A", "B", "C", "Total"))},
           3109: ("Frequency", "Hz", _I)}
_DPM = {**{0x100 + 2 * i: (f"Voltage {w}", "V", _I) for i, w in enumerate(_AREAS[1] + _AREAS[0])}, **{0x120 + 2 * i: (f"Current {w}", "A", _I) for i, w in enumerate(("A", "B", "C", "Avg", "N"))},
        **{0x132 + 2 * i: (f"Power factor {w}", "", _I) for i, w in enumerate(("total", "A", "B", "C"))}, 0x142: ("Frequency", "Hz", _I),
        **{0x144 + 8 * g + 2 * i: (f"{what} {w}", u, _I) for g, (what, u) in enumerate((("Active power", "kW"), ("Reactive power", "kVAR"), ("Apparent power", "kVA"))) for i, w in enumerate(("total", "A", "B", "C"))}}
_RISH = {2 * i: row for i, row in enumerate([(f"{what}{n}", u, _I) for what, u in (("V", "V"), ("I", "A"), ("W", "W"), ("VA", "VA"), ("VAR", "VAr"), ("PF", "")) for n in (1, 2, 3)])}
_RISH.update({0x2A: ("Volt Avg", "V", _I), 0x2E: ("Current Avg", "A", _I), 0x34: ("Watt Sum", "W", _I), 0x38: ("VA Sum", "VA", _I), 0x3C: ("VAr Sum", "VAr", _I), 0x3E: ("PF Avg", "", _I), 0x46: ("Freq", "Hz", _I),
              0x48: ("Wh import", "Wh", _C), 0x4A: ("Wh export", "Wh", _C), 0x4C: ("VArh Capacitive", "VArh", _C), 0x4E: ("VArh Inductive", "VArh", _C), 0x50: ("VAh", "VAh", _C)})
_PAC = {1 + 2 * i: (what, u, _I) for i, (what, u) in enumerate([(f"Voltage {w}", "V") for w in ("Va-n", "Vb-n", "Vc-n", "Va-b", "Vb-c", "Vc-a")] + [(f"{what} {w}", u) for what, u in
        (("Current", "A"), ("Apparent Power", "VA"), ("Active Power", "W"), ("Reactive Power", "var"), ("Power Factor", "")) for w in "abc"])}
_PAC.update({a: (what, u, _I) for a, what, u in ((55, "Frequency", "Hz"), (57, "Average Voltage Vph-n", "V"), (59, "Average Voltage Vph-ph", "V"), (61, "Average Current", "A"), (63, "Total Apparent Power", "VA"),
                                                (65, "Total Active Power", "W"), (67, "Total Reactive Power", "var"), (69, "Total Power Factor", ""))})


def _autonics(channels):
    return {1000 + 6 * c + i: (f"CH{c + 1} {what}" if channels > 1 else what, u, _I) for c in range(channels) for i, (what, u) in
            enumerate((("Present value (PV)", None), ("Decimal point position", ""), ("Unit (0 = C, 1 = F)", ""), ("Set value (SV)", None), ("Heating MV, tenths", "%"), ("Cooling MV, tenths", "%")))}


_DOT = "not needed. The value has no decimal point: read the decimal point position, it says how many of the last digits are decimals"
DEVICES = (
    Device("Selec MFM384 / MFM384-C", r"mfm ?-?384", "Selec MFM384 operating instructions, Modbus register addresses list: https://www.site-electrics.co.uk/pdfs/Selec_Multifunction_Meter_Manual.pdf",
           "input", "float32", "CDAB", "seen on a real meter on 2027-01-01; the manual does not say it", _MFM384),
    Device("Schneider EM6400 NG / PM2120 / PM2130 / PM2220 / PM2230", r"em ?-?6400 ?-?ng|pm ?-?2[12][23]0", "Schneider register list EM6400 / PM2xxx v1050_6, attached to https://www.se.com/in/en/faqs/FA349907",
           "holding", "float32", "", "not in the list. The list's own number is one higher (3110 here is 3109), which the list does not say either. Prove both first: read 3109, Frequency must be 45 to 65 Hz with the mains on. If it is not, save nothing and tell the engineer", _PM2000),
    Device("Delta DPM-C520", r"dpm ?-?c520", "Delta DPM-C520 user manual, chapters 7.1 and 9.3: https://www.dicomp.com.br/downloads/materiais_apoio/datasheet/18934-2.pdf",
           "holding", "float32", "CDAB", "from the manual, not tried on a real meter. Its energy counters (from 348) are 32-bit whole numbers and are not in this list", _DPM),
    Device("Delta DTB temperature controller", r"\bdtb", "Delta DTB instruction sheet: https://www.wolfautomation.com/content/delta-dtb-tempcontrol-datasheet.pdf",
           "holding", "int16", "", "not needed. A value is tenths: 253 is 25.3. 8002H to 8007H (shown as -32766 to -32761) is an error, not a temperature", {0x1000: ("Process value (PV)", None, _I), 0x1001: ("Set point (SV)", None, _I)}),
    Device("Omron E5CC / E5EC / E5AC / E5DC / E5GC temperature controller", r"\be5[ceadg]c\b", "Omron E5_C communications manual H175, chapter 5 (two-byte mode): https://files.omron.eu/downloads/latest/manual/en/h175_e5_c_communications_manual_en.pdf",
           "holding", "int16", "", "not needed. The value has no decimal point: read 9232, it says how many of the last digits are decimals",
           {0x2000: ("PV", None, _I), 0x2002: ("Internal Set Point", None, _I), 0x2004: ("MV Monitor (Heating), tenths", "%", _I), 0x2005: ("MV Monitor (Cooling), tenths", "%", _I), 0x2103: ("Set Point", None, _I), 0x2410: ("Decimal Point Monitor (0 to 3)", "", _I)}),
    Device("Fuji PXR temperature controller", r"\bpxr", "Fuji PXR MODBUS manual, address map of engineering unit data: https://core.instrumart.com/assets/PXR%20MODBUS%20Protocol.pdf",
           "input", "int16", "", "not needed. The value has no decimal point: the controller's setting P-dP says how many of the last digits are decimals", {1000: ("Process value (PV)", None, _I), 1001: ("Set value in use (SV)", None, _I)}),
    Device("Rishabh Rish Master 3440 (0.2S)", r"\b(rish ?master|rm) ?-?3440\b", "Rish Master 3440 0.2S interface definition, table 1: https://rishabh.co.in/uploads/product/rish-master-3440-class-02s-130/ID-RM3440-0.2s.pdf",
           "input", "float32", "ABCD", "the manual's normal order; the meter can be set to the reverse one, so compare one value with the display. Not tried on a real meter", _RISH),
    Device("Siemens SENTRON PAC3200", r"\bpac ?-?3200\b", "SENTRON PAC3200 manual A5E01168664B-04, table 3-6: https://cache.industry.siemens.com/dl/files/150/26504150/att_906558/v1/A5E01168664B-04_EN-US_122016_201612221316360495.pdf",
           "holding", "float32", "", "not in the pages read. Prove it first: read 55, Frequency must be 45 to 65 Hz with the mains on. If it is not, save nothing and tell the engineer. The energy counters are not in this list", _PAC),
    Device("Autonics TK temperature controller", r"\btk ?4", "Autonics TK communication manual, chapter 2.3: https://core.instrumart.com/assets/Autonics-TK-communication-manual.pdf", "input", "int16", "", _DOT, _autonics(1)),
    Device("Autonics TM2 temperature controller", r"\btm ?2\b|\btm2-", "Autonics TM communication manual MWA-TMC1: https://cdn.automationdirect.com/static/manuals/autonics/tmseriescommmanual.pdf", "input", "int16", "", _DOT, _autonics(2)),
    Device("Autonics TM4 temperature controller", r"\btm ?4\b|\btm4-", "Autonics TM communication manual MWA-TMC1: https://cdn.automationdirect.com/static/manuals/autonics/tmseriescommmanual.pdf", "input", "int16", "", _DOT, _autonics(4)),
    Device("Autonics CT counter / timer", r"\bct[46][msy]?\b|\bct[46][msy]-", "Autonics CT communication manual, chapter 2.4: https://www.wolfautomation.com/content/autonics-ct-comm-usermanual.pdf",
           "input", "int32", "CDAB", "from the manual. ProtoProbe cannot save whole numbers in this order yet: use the list for the gateway's table only", {1001: ("Present value of BATCH counter", "", _C), 1003: ("Present value of counter / timer", "", _C)}),
    Device("Yokogawa UT35A controller", r"\but ?35a", "Yokogawa UTAdvanced communication manual IM 05P07A01-01EN, D register tables: https://res.cloudinary.com/iwh/image/upload/q_auto,g_center/assets/1/26/UTAdvanced_Series_Communication_Interface_-RS-485_Ethernet-_Manual.pdf",
           "holding", "int16", "", "not needed. Compare one value with the display to see how many of the last digits are decimals", {2002: ("PV_L1, process value", None, _I), 2003: ("CSP_L1, control set point", None, _I)}),
)


def find(text):
    return next((d for d in DEVICES if re.search(d.rx, text or "", re.I)), None)


def same_unit(a, b):
    plain = lambda u: re.sub(r"[^a-z]", "", str(u or "").lower()).replace("volts", "v").replace("volt", "v").replace("amps", "a").replace("amp", "a")
    return plain(a) == plain(b) or not plain(b) and plain(a) in ("pf", "cos", "cosphi")


def wrong(device, register, address, data_type, unit):
    """Why a tag does not fit the maker's list, or ''."""
    row = device.rows.get(address)
    if register != device.register or data_type != device.data_type:
        return f"this device has {device.register} registers with {device.data_type}"
    if row is None:
        return f"{address} is not in the maker's list"
    if unit and row[1] is not None and not same_unit(unit, row[1]):
        right = [f"{a} = {w}" for a, (w, u, _k) in device.rows.items() if u and same_unit(unit, u)]
        return f"{address} is {row[0]}{' in ' + row[1] if row[1] else ', without a unit'}, not {unit}." + (f" With {unit}: {', '.join(right)}" if right else "")
    return ""
