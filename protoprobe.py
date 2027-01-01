#!/usr/bin/env python3
"""
protoprobe.py

Step 2: migrates the working multi-PLC Connections/Tags manager,
Live Values table, and JSON/MQTT Output screen into the sidebar
shell from Step 1. Dashboard now reflects real connections instead
of a placeholder. Network Tools and Settings remain placeholders
for Steps 4-5.
"""

import ast
import scrollwheel
import math
import struct
try:
    import sv_ttk
    SV_TTK_AVAILABLE = True
except ImportError:
    SV_TTK_AVAILABLE = False
import csv
import json
import logging
import operator
import os
import queue
import re
import subprocess
import sys
import threading
import asyncio
import time
import uuid
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog

APP_NAME = "ProtoProbe"
APP_VERSION = "0.7.2"
APP_TAGLINE = "Multi-vendor industrial protocol diagnostics and edge gateway configuration"


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


sys.path.insert(0, resource_path("edge-gateway"))
from drivers.modbus_driver import ModbusDriver
from drivers.s7_driver import S7Driver
from drivers import mc_driver
from drivers.mc_driver import MCProtocolDriver
from drivers.opcua_driver import OPCUADriver
from drivers.bacnet_driver import BACnetDriver
from commissioning_screen import CommissioningScreen
from guided_screen import GuidedScreen
from node_red_screen import NodeRedScreen
from lab_screen import LabScreen
from workflow_screen import WorkflowScreen
from home_screen import HomeScreen
from crosswalk_screen import CrosswalkScreen
from plc_reader import build_range_tags
import plc_catalog
import gateway_guide_ui
import update_ui
import find_plc
import find_plc_ui
import support_send
import support_ui
import updater
import s7_address
import value_compare
import signal_hints
import candidates
import output_json
import data_estimate
import tag_import
import workspace
import app_licence
import locked
import records_view
import arpscan
import netcheck
import modbus_scan
from modbus_screen import ModbusTestScreen
from opcua_screen import OpcUaScreen, cert_folder
from project_files_screen import ProjectFilesScreen
from console_screen import ConsoleScreen
from send_check_screen import SendCheckScreen
from log_lab_screen import LogLabScreen
import ask
import comm_faults
import console
import plc_guide_ui
import problem_report
import evidence
import help_content
import help_ui
import prefs
import conn_report
import connection_dialog
import diagnostics
import ui_style
import themes
import appearance
import capture
import tshark_tools
import wireshark_tools
import tshark_live
import netstat_tools

NAV_ITEMS = [
    ("dashboard", "Home"),
    ("console", "Ask / commands"),
    ("connections", "Connections"),
    ("scan_results", "Scan results"),
    ("live_values", "Live values"),
    ("workflow", "Workflow"),
    ("guided", "Site visit"),
    ("commission", "Commissioning"),
    ("nodered", "Node-RED flow"),
    ("lab", "Test lab"),
    ("evidence", "Evidence"),
    ("oee", "OEE config"),
    ("output", "Publish from this laptop"),
    ("crosswalk", "Resolve crosswalk"),
    ("project_files", "Project files"),
    ("log_lab", "Log lab"),
    ("send_check", "Check sent data"),
    ("network", "Network tools"),
    ("modbus_test", "Modbus test"),
    ("opcua_test", "OPC UA test"),
    ("settings", "Settings"),
]

DRIVER_FACTORY = {
    "modbus_tcp": lambda cfg: ModbusDriver("conn", cfg, transport="tcp"),
    "modbus_rtu": lambda cfg: ModbusDriver("conn", cfg, transport="rtu"),
    "s7comm": lambda cfg: S7Driver("conn", cfg),
    "mc_protocol_3e": lambda cfg: MCProtocolDriver("conn", cfg),
    "opcua": lambda cfg: OPCUADriver("conn", cfg),
    "bacnet_ip": lambda cfg: BACnetDriver("conn", cfg),
}

PROTOCOL_LABELS = {
    "modbus_tcp": "Modbus TCP",
    "modbus_rtu": "Modbus RTU",
    "s7comm": "S7comm (Siemens)",
    "mc_protocol_3e": "MC Protocol / SLMP (Mitsubishi)",
    "opcua": "OPC UA",
    "bacnet_ip": "BACnet/IP",
}

INTERFACE_FIELDS = {
    "modbus_tcp": [("ip", "192.168.1.50"), ("port", "502"), ("unit_id", "1")],
    "modbus_rtu": [("port", "COM3"), ("baudrate", "9600"), ("parity", "N"),
                   ("stopbits", "1"), ("bytesize", "8"), ("unit_id", "1")],
    "s7comm": [("ip", "192.168.1.50"), ("rack", "0"), ("slot", "1")],
    "mc_protocol_3e": [("ip", "192.168.3.250"), ("port", "5010"), ("transport", "tcp"), ("xy_numbers", "not set")],
    "opcua": [("endpoint", "opc.tcp://192.168.1.70:4840")],
    "bacnet_ip": [("local_ip", "192.168.1.10"), ("device_instance", "260001"), ("device_ip", "192.168.1.20"),
                  ("remote_device_instance", "0"), ("device_port", "47808")],
}

TAG_FIELDS = {
    "modbus_tcp": [("address", "100"), ("register_type", "holding"), ("data_type", "int16")],
    "modbus_rtu": [("address", "100"), ("register_type", "holding"), ("data_type", "int16")],
    "s7comm": [("area", "DB"), ("db_number", "1"), ("start_byte", "0"), ("bit_offset", "0"), ("data_type", "float32_be")],
    "mc_protocol_3e": [("device_code", "D"), ("device_number", "100"), ("data_type", "int16")],
    "opcua": [("node_id", "ns=2;s=Machine.Tag")],
    "bacnet_ip": [("object_type", "analogInput"), ("object_instance", "1"), ("data_type", "float32")],
}

FIELD_OPTIONS = {
    "data_type": {
        "options": ["int16", "uint16", "int32", "uint32", "float32_be", "float32_le", "bit"],
        "hint": "int16/uint16 = signed/unsigned 16-bit whole number. int32/uint32 = "
                "32-bit whole number. float32 = decimal value (_be/_le = byte order -- "
                "try _be first, switch to _le if the number looks wildly wrong). "
                "bit = a single on/off value (Siemens I/Q/M with Bit offset below; Mitsubishi X, Y, M, TS, CS).",
    },
    "area": {
        "options": ["DB", "I", "Q", "M"],
        "hint": "DB = data block (byte offset, usually word/float values). I = physical "
                "inputs -- usually documented from wiring, so manual entry beats scanning. "
                "Q = physical outputs -- same. M = internal markers/flags -- not tied to "
                "physical wiring, so scanning M can be as useful as scanning a DB. I/Q/M "
                "are typically single bits -- set Data type to 'bit' and Bit offset 0-7.",
    },
    "register_type": {
        "options": ["holding", "input", "coil"],
        "hint": "holding = most PLC data (read/write). input = read-only sensor "
                "registers. coil = single on/off bit.",
    },
    "device_code": {
        "options": ["D", "M", "R", "W", "X", "Y", "TN", "TS", "TC", "CN", "CS", "CC"],
        "hint": "D = data register. M = relay. R = file register. W = link register (type its number in decimal: W1F is 31). "
                "X = input, Y = output: type the number as in GX Works, data type bit. "
                "TN / CN = timer / counter value. TS / CS = its contact, TC / CC = its coil: data type bit.",
    },
    "object_type": {
        "options": ["analogInput", "analogOutput", "analogValue", "binaryInput",
                    "binaryOutput", "binaryValue"],
        "hint": "BACnet object type -- matches what's configured on the device.",
    },
}

DEFAULT_TEMPLATE = json.dumps({
    "deployment_id": "__DEPLOYMENT_ID__",
    "gateway_id": "__GATEWAY_ID__",
    "machine_id": "__MACHINE_ID__",
    "timestamp": "__TIMESTAMP__",
    "data": "__METRICS__",
}, indent=2)

# The layout ProtoProbe used before the commissioning IDs were added; "Use the commissioning layout" replaces it.
OLD_TEMPLATE = json.dumps({"deviceId": "__DEVICE_ID__", "timestamp": "__TIMESTAMP__", "metrics": "__METRICS__"}, indent=2)


BACNET_TYPE_ABBR = {
    "analogInput": "AI", "analogOutput": "AO", "analogValue": "AV",
    "binaryInput": "BI", "binaryOutput": "BO", "binaryValue": "BV",
}


def format_address(protocol: str, tag_fields: dict) -> str:
    """Compact, conventional address notation per protocol -- 'D100'
    instead of 'device_code=D, device_number=100'."""
    if protocol == "mc_protocol_3e":
        return f"{tag_fields.get('device_code', '')}{tag_fields.get('device_number', '')}"
    if protocol in ("modbus_tcp", "modbus_rtu"):
        return f"{tag_fields.get('register_type', '')}[{tag_fields.get('address', '')}]"
    if protocol == "s7comm":
        area = tag_fields.get("area", "DB")
        start_byte = tag_fields.get("start_byte", "")
        base = f"DB{tag_fields.get('db_number', '')}.{start_byte}" if area == "DB" else f"{area}{start_byte}"
        if tag_fields.get("data_type") == "bit":
            base += f".{tag_fields.get('bit_offset', 0)}"
        return base
    if protocol == "opcua":
        return tag_fields.get("node_id", "")
    if protocol == "bacnet_ip":
        obj_type = tag_fields.get("object_type", "")
        abbr = BACNET_TYPE_ABBR.get(obj_type, obj_type)
        return f"{abbr}{tag_fields.get('object_instance', '')}"
    return ", ".join(f"{k}={v}" for k, v in tag_fields.items() if k not in ("name", "data_type"))


def coerce(value):
    try:
        if "." in value:
            return float(value)
        return int(value)
    except ValueError:
        return value


def substitute_template(node, sentinel_values):
    if isinstance(node, dict):
        return {k: substitute_template(v, sentinel_values) for k, v in node.items()}
    if isinstance(node, list):
        return [substitute_template(v, sentinel_values) for v in node]
    if isinstance(node, str) and node in sentinel_values:
        return sentinel_values[node]
    return node


# --- safe formula evaluator (OEE screen) --------------------------------------

_ALLOWED_BINOPS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow, ast.Mod: operator.mod,
}
_ALLOWED_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


class FormulaError(Exception):
    pass


def safe_eval(expr: str, variables: dict) -> float:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Syntax error: {e}")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise FormulaError("Only numbers are allowed as literals")
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise FormulaError(f"Unknown tag name in formula: {node.id}")
            return variables[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise FormulaError("Division by zero")
            return _ALLOWED_BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY:
            return _ALLOWED_UNARY[type(node.op)](_eval(node.operand))
        raise FormulaError(f"Unsupported expression: {ast.dump(node)}")

    return _eval(tree)


def extract_tag_names(expr: str) -> list:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return []
    return sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)})


# --- domain model --------------------------------------------------------------

# --- background scan workers (shared by single-area and full-PLC scans) -----

SCAN_BATCH_SIZE = 200
SCAN_SAFETY_CEILING = 20000


def explain_s7_error(message):
    """A plain-words hint for a snap7 error text, for when a probe or read of a DB fails. The texts are snap7's (they vary a little
    between versions), so this matches on the words that matter and returns None when it does not know the error."""
    m = str(message).lower()
    if "address out of range" in m or "item not available" in m or "invalid address" in m or "does not exist" in m:
        return ("that DB does not exist, or it has no variables yet (size 0), or it uses 'optimized block access' (then absolute addresses "
                "cannot be read: in TIA Portal turn off 'Optimized block access' for that DB and compile)")
    if "function not available" in m or "not allowed" in m or "access to object" in m or "protection" in m:
        return ("the PLC refuses the read: in TIA Portal enable 'Permit access with PUT/GET communication from remote partner' "
                "(S7-1200/1500) and check the CPU's protection level")
    if "timed out" in m or "timeout" in m or "recv tcp" in m or "connection reset" in m or "connection refused" in m or "unreachable" in m:
        return "the PLC does not answer on port 102: check the IP address, the cable or VPN, and that this PC is on the PLC's network"
    if "iso" in m and ("pdu" in m or "connect" in m or "negotiating" in m):
        return "the PLC refused the connection: check rack and slot (S7-1200/1500: rack 0, slot 1; S7-300: rack 0, slot 2)"
    return None


READS_OK = {"seen": False}
RING = diagnostics.RingHandler()


def read_tags_once(conn, tags, driver_factory=None):
    """Read several tags once over ONE connection: {name: (value, None)} or {name: (None, "what went wrong")}. The drivers log a failed tag
    instead of raising, so their warning text is collected and returned as the reason; a failure to connect is the reason for every tag."""
    collector = PollLogCollector()
    loggers = [logging.getLogger(n) for n in DRIVER_LOGGERS]
    for lg in loggers:
        lg.addHandler(collector)
    entries = []
    for tag in tags:
        entry = {"multiplier": 1.0, "offset": 0.0, "mqtt_key": tag["name"]}
        entry.update(tag)
        entries.append(entry)
    cfg = {"interface": conn.interface, "tags": entries}
    if conn.protocol in ("modbus_tcp", "modbus_rtu"):
        cfg = {"interface": conn.interface, "devices": [{"unit_id": conn.interface.get("unit_id", 1), "tags": entries}]}
    factory = driver_factory or DRIVER_FACTORY

    async def run():
        driver = factory[conn.protocol](cfg)
        await driver.connect()
        try:
            return await driver.poll()
        finally:
            try:
                await driver.disconnect()
            except Exception:
                pass

    try:
        values = asyncio.run(run())
    except Exception as exc:
        reason = explain_exception(exc, conn.protocol, ip=conn.interface.get("ip"))
        failed = {t["name"]: (None, reason) for t in tags}
        conn_report.read_result(conn.name, conn.protocol, conn.interface, tags, failed)
        return failed
    finally:
        for lg in loggers:
            lg.removeHandler(collector)
    fallback = next(iter(collector.errors.values()), "no value came back")
    result = {t["name"]: ((values[t["name"]], None) if t["name"] in values else (None, collector.errors.get(t["name"]) or fallback)) for t in tags}
    if any(err is None for _, err in result.values()):
        READS_OK["seen"] = True                      # the Start here list on the Dashboard ticks "read one value"
    conn_report.read_result(conn.name, conn.protocol, conn.interface, tags, result)
    return result


def _net_hint(ip, adapters=None):
    """The subnet hint for a PLC address, "" if there is no address or this PC's addresses cannot be read."""
    if not ip:
        return ""
    import netcheck
    if adapters is None:
        adapters = netcheck.local_adapters(hidden_kwargs=hidden_subprocess_kwargs())
    hint = netcheck.network_hint(ip, adapters)
    return (" " + hint) if hint else ""


def explain_exception(exc, protocol=None, ip=None, adapters=None):
    """An exception in plain words, never an empty text. A TimeoutError has NO text of its own, so a failed read used to show only "failed:" or "TimeoutError"."""
    text = str(exc).strip()
    winerror = getattr(exc, "winerror", None)
    mc_hint = (" For a Mitsubishi Q series the port is the one set under 'Open settings' in GX Works2 (GX Works may show it in hexadecimal, 1388 hex = 5000 decimal, and ProtoProbe wants decimal); "
               "scan 5000-5020 under Network tools > Ports of one device, or run Connection doctor. If Open settings says UDP, set the connection's transport to udp.") if protocol == "mc_protocol_3e" else ""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or winerror == 10060:
        return ("no answer from the PLC (timeout). Usual causes: a wrong IP or port, this PC is in another subnet, a firewall, the cable, "
                "or the PLC has no communication port open on this port." + mc_hint + _net_hint(ip, adapters))
    if isinstance(exc, ConnectionRefusedError) or winerror == 10061:
        return "connection refused: the PLC answered but nothing listens on that port. Wrong port?" + mc_hint
    if winerror in (10051, 10065) or getattr(exc, "errno", None) in (101, 113):
        return "the PLC's address cannot be reached from this PC: check the IP and that this PC is in the same subnet (or has a route)." + _net_hint(ip, adapters)
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError)):
        return "the PLC closed the connection. " + (text or "") + mc_hint
    hint = comm_faults.hint(text, protocol)
    return (text + " -- " + hint if hint else text) or exc.__class__.__name__


def read_tag_once(conn, tag, driver_factory=None):
    """Read ONE tag once: (value, None) or (None, "what went wrong"). For the Test read and Read now buttons."""
    return read_tags_once(conn, [tag], driver_factory)[tag["name"]]


def discover_db_numbers_sync(conn, max_db, out_queue=None, errors=None):
    """Blocking-safe (runs inside an already-running asyncio.run via a
    nested async function) probe of DB1..max_db. Returns a list of DB
    numbers that responded. Pushes progress to out_queue if given.
    If `errors` is a list, every failed read is appended to it as (db, message), so
    the caller can tell "no DB exists" from "the PLC refuses every read"."""
    from drivers.s7_driver import S7Driver

    async def run_probe():
        driver = S7Driver("probe", {"interface": conn.interface, "tags": []})
        await driver.connect()
        loop = asyncio.get_event_loop()
        found = []
        for db in range(1, max_db + 1):
            if out_queue:
                out_queue.put(("status", f"Probing DB{db}..."))
            try:
                await loop.run_in_executor(None, driver.client.db_read, db, 0, 4)
                found.append(db)
            except Exception as exc:
                if errors is not None:
                    errors.append((db, str(exc)))
        await driver.disconnect()
        return found

    return asyncio.run(run_probe())


def doctor_not_for(protocol, ip=""):
    """Plain words for why the Connection doctor does not run on the selected connection, and what to use instead."""
    if protocol == "mc_protocol_3e":
        return "This connection has no IP address, which the doctor needs. Edit the connection and type the PLC's IP."
    if protocol == "s7comm":
        return ("The Connection doctor only checks Mitsubishi (MC / SLMP) connections, and the row you selected is Siemens S7.\n\n"
                "For a Siemens PLC use:\n"
                " - Read a Value: it reads one address and says in words why a read is refused (PUT/GET off, optimized block, wrong rack/slot).\n"
                " - Capture traffic: it shows whether the PLC answers the S7 connect request (run ProtoProbe as administrator).\n"
                " - Network tools > Devices: to check that the IP is the PLC.\n\n"
                "To use the doctor, select a Mitsubishi row first.")
    return ("The Connection doctor only checks Mitsubishi (MC / SLMP) connections; the row you selected is a different type.\n\n"
            "Use Read a Value and Capture traffic for this connection, or select a Mitsubishi row to use the doctor.")


def hidden_subprocess_kwargs(platform=None):
    """Keyword arguments that start a child program (ping, arp ...) WITHOUT a window. ProtoProbe.exe has no console of its own, so on
    Windows every child process otherwise opens its own black console window: an IP scan of 254 addresses opened 254 of them, many at
    once, and they took the focus away so the app could not be used meanwhile. Elsewhere nothing is needed."""
    if not (platform or sys.platform).startswith("win"):
        return {}
    kwargs = {"creationflags": 0x08000000}                 # CREATE_NO_WINDOW
    if hasattr(subprocess, "STARTUPINFO"):                 # Windows only; also asks the program to start hidden
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0                               # SW_HIDE
        kwargs["startupinfo"] = info
    return kwargs


def ping_once(ip, platform=None, runner=None):
    """True if `ip` answers one ping. The ping runs hidden (see hidden_subprocess_kwargs). `runner` is a stand-in for subprocess.run in tests."""
    platform = platform or sys.platform
    cmd = ["ping", "-n", "1", "-w", "500", ip] if platform.startswith("win") else ["ping", "-c", "1", "-W", "1", ip]
    try:
        result = (runner or subprocess.run)(cmd, capture_output=True, timeout=2, **hidden_subprocess_kwargs(platform))
        return result.returncode == 0
    except Exception:
        return False


def run_db_discovery(conn, max_db, out_queue):
    """The background half of the "Discover DBs" button. Whatever happens it puts exactly one final message on out_queue, so the window
    can always recover: ("db_discovery_done", (dbs, errors)) or ("db_discovery_error", text). (Before this, a failed connection killed the
    thread silently and the button stayed disabled on "Probing..." for ever.)"""
    errs = []
    try:
        dbs = discover_db_numbers_sync(conn, max_db, out_queue, errs)
    except Exception as exc:
        reason = explain_exception(exc, "s7comm", ip=conn.interface.get("ip"))
        conn_report.record("FAIL", "discover DBs", getattr(conn, "name", ""), getattr(conn, "protocol", ""), conn.interface, reason)
        out_queue.put(("db_discovery_error", reason))
        return
    conn_report.record("OK" if dbs else "FAIL", "discover DBs", getattr(conn, "name", ""), getattr(conn, "protocol", ""), conn.interface, "DBs found: %s; %s" % (dbs, errs[:3]))
    out_queue.put(("db_discovery_done", (dbs, errs)))


def discovery_status(kind, data):
    """(text, colour) for the status line of the "Discover DBs" row, from a final message of run_db_discovery."""
    if kind == "db_discovery_error":
        hint = explain_s7_error(data)
        return f"Could not connect: {data}" + (f" -- {hint}" if hint else ""), "red"
    dbs, errs = data
    if dbs or not errs:
        return f"Done -- {len(dbs)} DB(s) found", "gray"
    missing = [(d, m) for d, m in errs if "does not exist" in m.lower()]
    refused = [(d, m) for d, m in errs if "does not exist" not in m.lower()]
    if missing and refused:
        # The PLC answers differently for a DB that is not there and for one that is there but refuses the read: the second kind exists.
        names = ", ".join(f"DB{d}" for d, _m in refused[:8]) + (" ..." if len(refused) > 8 else "")
        reason = refused[0][1]
        return (f"Done -- 0 readable. {names} {'exists' if len(refused) == 1 else 'exist'} but refuse{'s' if len(refused) == 1 else ''} the read ({reason}): "
                f"most likely the DB has no variables yet (size 0), or 'Optimized block access' is on for it, or the CPU's protection blocks it. "
                f"The other {len(missing)} probed DB(s) do not exist."), "red"
    counts = {}
    for _db, msg in errs:
        counts[msg] = counts.get(msg, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    reasons = "; ".join(f"{n} x {m}" for m, n in ranked[:2])
    hint = explain_s7_error(ranked[0][0])
    return (f"Done -- 0 DB(s) found; all {len(errs)} probed DBs failed ({reasons}; first: DB{errs[0][0]})"
            + (f" -- {hint}" if hint else "")), "red"


def type_label_for_tag(protocol, tag):
    """Which device-code/area/register-type this tag belongs to, for
    grouping and filtering scan results."""
    if protocol == "mc_protocol_3e":
        return tag.get("device_code", "?")
    if protocol == "s7comm":
        return tag.get("area", "DB")
    if protocol in ("modbus_tcp", "modbus_rtu"):
        return tag.get("register_type", "?")
    return protocol


def is_bit_packed_area(protocol, tag):
    """True for memory that holds one digital signal per BIT (S7 process-image
    inputs I and outputs Q). A 16-bit/float32 reading of such a word is
    meaningless: it is 16 separate on/off channels, not a number. (Analog
    channels also live in I/Q but as whole 16-bit words -- that is why the
    int16 value stays visible.)"""
    return protocol == "s7comm" and tag.get("area") in ("I", "Q")


def s7_word_bits(area, start_byte, raw):
    """Bits set in one S7 word read at `start_byte`: S7 is big-endian, so the
    first byte is the HIGH byte. Returns [(byte, bit), ...]."""
    out = []
    for b in range(8):
        if (raw >> (8 + b)) & 1:
            out.append((start_byte, b))
    for b in range(8):
        if (raw >> b) & 1:
            out.append((start_byte + 1, b))
    return out


def format_bits(area, bits, changed=()):
    """'I0.3, I1.0*' (* = this bit changed during the scan)."""
    changed = set(changed)
    return ", ".join(f"{area}{b}.{k}" + ("*" if (b, k) in changed else "") for b, k in bits)


def hint_for_result(r):
    """What a scan row might be good for (signal_hints.Hint), from how it behaved during the scan; None when there is nothing to say."""
    if r.get("bit_area"):
        if r.get("bits_series"):
            return signal_hints.classify_bits(r["bits_series"])
        if r.get("bits_on"):
            return signal_hints.Hint("steady_on", "bit(s) on the whole time: a permanent condition (power ok, guard closed ...)")
        return signal_hints.Hint("idle", "no bit was on")
    return signal_hints.classify_word(r["values"]) if r.get("values") else None


def hint_text(hint):
    if hint is None:
        return ""
    tags = [f"OEE: {hint.oee}" if hint.oee else "", f"predictive: {hint.predictive}" if hint.predictive else ""]
    tags = [t for t in tags if t]
    return hint.text + (f"   [{'; '.join(tags)}]" if tags else "")


def bits_summary(area, bits_on, bits_changed):
    """Text for the results table: the bits that are on (* = changed during the scan) and the bits that changed but are off in the last
    snapshot. 'no bits on' when there is nothing to show."""
    changed = set(bits_changed)
    parts = []
    if bits_on:
        parts.append("on: " + format_bits(area, bits_on, changed))
    gone = sorted(changed - set(bits_on))
    if gone:
        parts.append("changed, now off: " + ", ".join(f"{area}{b}.{k}*" for b, k in gone))
    return "; ".join(parts) if parts else "no bits on"


def _raw_word_from_int16(decoded_value: int) -> int:
    """Reverses BaseDriver's int16 decode -- gets back the original raw
    16-bit register content from the signed value the scan stored."""
    return int(decoded_value) & 0xFFFF


def _plausible_float(value: float) -> bool:
    if not math.isfinite(value):
        return False
    if value == 0.0:
        return True
    return 1e-6 < abs(value) < 1e7


def guess_float32_pair(current_value, next_value):
    """Given two adjacent addresses' latest int16-decoded values, try
    reading them as one float32 value instead (big-endian first, since
    that's this tool's own default word order). Returns the float if it
    looks like a plausible real-world number, else None. This is a
    heuristic to help you spot likely 32-bit/float tags among what a
    scan assumed were separate 16-bit values -- not a certain answer;
    confirm against the HMI or known behavior the same as any other
    scan result.

    Both-zero pairs are deliberately excluded even though 0x00000000
    is technically a valid float32 (positive zero) -- on any real
    scan, the overwhelming majority of unused/unpopulated register
    pairs are also zero, so flagging every one of them as 'possible
    float32 = 0.0' is just noise that drowns out genuine signal. A
    real float32 tag sitting at exactly 0.0 at scan time is a rare
    enough edge case that it's better caught on a later scan once its
    value has actually moved (and 'Changed = Yes' would flag it then
    anyway)."""
    try:
        hi = _raw_word_from_int16(current_value)
        lo = _raw_word_from_int16(next_value)
        if hi == 0 and lo == 0:
            return None
        raw_be = struct.pack(">HH", hi, lo)
        value_be = struct.unpack(">f", raw_be)[0]
        if _plausible_float(value_be):
            return round(value_be, 4)
        raw_le = struct.pack(">HH", lo, hi)
        value_le = struct.unpack(">f", raw_le)[0]
        if _plausible_float(value_le):
            return round(value_le, 4)
    except (struct.error, OverflowError, ValueError):
        pass
    return None


def compute_32bit_candidates(current_value, next_value):
    """Every 32-bit interpretation this tool's own drivers can actually
    decode -- int32, uint32 (both big-endian word order, matching
    base_driver.decode_value), and float32_be/float32_le. Unlike
    guess_float32_pair, this returns every candidate regardless of how
    'plausible' it looks -- used for search-by-value, where the point
    is an exact numeric match, not a guess about what looks reasonable."""
    candidates = {}
    try:
        hi = _raw_word_from_int16(current_value)
        lo = _raw_word_from_int16(next_value)
        raw_be = struct.pack(">HH", hi, lo)
        candidates["int32"] = struct.unpack(">i", raw_be)[0]
        candidates["uint32"] = struct.unpack(">I", raw_be)[0]

        value_be = struct.unpack(">f", raw_be)[0]
        if math.isfinite(value_be):
            candidates["float32_be"] = round(value_be, 4)

        raw_le = struct.pack(">HH", lo, hi)
        value_le = struct.unpack(">f", raw_le)[0]
        if math.isfinite(value_le):
            candidates["float32_le"] = round(value_le, 4)
    except (struct.error, OverflowError, ValueError):
        pass
    return candidates


# The drivers log under "edge_collector.s7", "edge_collector.mc", "edge_collector.modbus" ...; a handler on the parent catches all of them.
# (It was once written as "drivers.s7_driver", which no driver uses: a stand-in logger of that name made the tests pass while the real
# warnings still went to the console.)
DRIVER_LOGGERS = ("edge_collector",)


class ScanLogCollector(logging.Handler):
    """Collects the drivers' per-address warnings during a scan instead of letting Python print every one of them to the console (an
    unreadable range of 1000 addresses printed 1000 lines per snapshot). `counts` maps the error text to how many times it happened."""
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.counts = {}

    def emit(self, record):
        try:
            text = str(record.args[-1]) if record.args else record.getMessage()
        except Exception:
            text = "error"
        self.counts[text] = self.counts.get(text, 0) + 1

    def top(self):
        return max(self.counts, key=self.counts.get) if self.counts else None


def last_readable_offset(readable, start, end, step=2):
    """The highest offset in start..end (stepping by `step`) that `readable(offset)` accepts, found by halving: about log2(range) probes
    instead of one read per address. Assumes memory is readable from `start` up to some limit and not beyond. None if `start` itself is not readable."""
    if not readable(start):
        return None
    if readable(end):
        return end
    lo, hi = start, end                      # lo is readable, hi is not
    while hi - lo > step:
        mid = lo + max(step, ((hi - lo) // (2 * step)) * step)
        if readable(mid):
            lo = mid
        else:
            hi = mid
    return lo


def run_range_scan(conn, protocol, tags, num_snapshots, delay_s, job_label, out_queue, stop_event=None):
    """Reads `tags` num_snapshots times (batched, with progress pushed to
    out_queue), diffs them, and pushes one ('results', (conn.name,
    job_label, results_list)) message when this sub-scan finishes.
    Connects and disconnects its own driver -- callers running multiple
    sub-scans call this once per sub-area/device-code sequentially.
    If stop_event is set mid-scan, stops after the current batch and
    still reports whatever was read so far, rather than discarding it."""
    if len(tags) > SCAN_SAFETY_CEILING:
        out_queue.put(("status", f"[{job_label}] skipped -- {len(tags)} addresses is unreasonably large"))
        return

    if not tags:
        out_queue.put(("status", f"[{job_label}] skipped -- empty range"))
        return

    scan_tags = list(tags)                  # what is really scanned: for Siemens it is cut down to the readable part of the range
    batches = [scan_tags[i:i + SCAN_BATCH_SIZE] for i in range(0, len(scan_tags), SCAN_BATCH_SIZE)]

    if protocol in ("modbus_tcp", "modbus_rtu"):
        group_cfg = {"interface": conn.interface,
                     "devices": [{"unit_id": conn.interface.get("unit_id", 1), "tags": []}]}
    else:
        group_cfg = {"interface": conn.interface, "tags": []}

    driver = DRIVER_FACTORY[protocol](group_cfg)

    def set_batch_tags(batch):
        if protocol in ("modbus_tcp", "modbus_rtu"):
            driver.config["devices"][0]["tags"] = batch
        else:
            driver.config["tags"] = batch

    async def run_scan():
        await driver.connect()
        snapshots = [dict() for _ in range(num_snapshots)]
        stopped_early = False
        if protocol == "s7comm":
            # Find where the PLC's memory really ends before reading it address by address: asking for memory that is not there
            # (an input area of 1024 bytes scanned up to 2000) only fails, thousands of times.
            first = scan_tags[0]
            area, db = first["area"], first.get("db_number", 0)
            loop = asyncio.get_event_loop()

            def readable(offset):
                try:
                    driver._read_area_blocking(area, db, offset, 2)
                    return True
                except Exception:
                    return False

            first_byte, last_byte = first["start_byte"], scan_tags[-1]["start_byte"]
            last_ok = await loop.run_in_executor(None, last_readable_offset, readable, first_byte, last_byte)
            if last_ok is None:
                out_queue.put(("status", f"[{job_label}] nothing readable at byte {first_byte}: the PLC has no memory here, or access is refused"))
                scan_tags[:] = []
                batches[:] = []
            elif last_ok < last_byte:
                scan_tags[:] = [t for t in scan_tags if t["start_byte"] <= last_ok]
                batches[:] = [scan_tags[i:i + SCAN_BATCH_SIZE] for i in range(0, len(scan_tags), SCAN_BATCH_SIZE)]
                out_queue.put(("status", f"[{job_label}] the PLC has {last_ok + 2 - first_byte} bytes here (up to byte {last_ok + 1}): scanning those, not up to {last_byte}"))
        for i in range(num_snapshots):
            done_count = 0
            for batch in batches:
                if stop_event is not None and stop_event.is_set():
                    out_queue.put(("status", f"[{job_label}] stopped -- reporting {done_count}/{len(scan_tags)} read so far"))
                    stopped_early = True
                    break
                set_batch_tags(batch)
                values = await driver.poll()
                snapshots[i].update(values)
                done_count += len(batch)
                out_queue.put((
                    "status",
                    f"[{job_label}] snapshot {i + 1}/{num_snapshots} -- {done_count}/{len(scan_tags)} read"
                ))
                out_queue.put(("progress", (i + done_count / max(1, len(scan_tags))) / max(1, num_snapshots)))
            if stopped_early:
                break
            if i < num_snapshots - 1:
                await asyncio.sleep(delay_s)
        await driver.disconnect()
        return snapshots

    collector = ScanLogCollector()
    loggers = [logging.getLogger(n) for n in DRIVER_LOGGERS]
    for lg in loggers:
        lg.addHandler(collector)            # quiet: a handler here also stops Python printing every warning to the console
    try:
        snapshots = asyncio.run(run_scan())
    except Exception as e:
        reason = explain_exception(e, protocol, ip=conn.interface.get('ip'))
        conn_report.record("FAIL", "scan " + job_label, conn.name, protocol, conn.interface, reason)
        out_queue.put(("status", f"[{job_label}] failed: {reason}"))
        return
    finally:
        for lg in loggers:
            lg.removeHandler(collector)
    if collector.counts:
        out_queue.put(("status", f"[{job_label}] {sum(collector.counts.values())} reads failed; most common: {collector.top()}"))
    got = sum(1 for t in scan_tags if any(t["name"] in snap for snap in snapshots))
    conn_report.record("OK" if got == len(scan_tags) else "PARTLY" if got else "FAIL", "scan " + job_label, conn.name, protocol, conn.interface,
                       "%d of %d addresses answered%s" % (got, len(scan_tags), "; most common failure: %s" % collector.top() if collector.counts else ""))

    results = []
    for tag in scan_tags:
        name = tag["name"]
        vals_present = [snap[name] for snap in snapshots if name in snap]
        if not vals_present:
            continue
        changed = len(set(vals_present)) > 1
        results.append({
            "name": name, "tag": tag, "changed": changed, "latest": vals_present[-1], "values": list(vals_present),
            "raw_value": _raw_word_from_int16(vals_present[-1]),
            "type_label": type_label_for_tag(protocol, tag),
        })
        if is_bit_packed_area(protocol, tag) or (protocol == "s7comm" and tag.get("area") == "M"):
            # I/Q: only bits. M holds flags too (clock memory, status bits) next to words and counters, so M rows get the bits as well as the word.
            raws = [_raw_word_from_int16(v) for v in vals_present]
            all_bits = set()
            for rw in raws:
                all_bits.update(s7_word_bits(tag["area"], tag["start_byte"], rw))
            now = set(s7_word_bits(tag["area"], tag["start_byte"], raws[-1]))
            ever_changed = {bt for bt in all_bits if len({bt in set(s7_word_bits(tag["area"], tag["start_byte"], rw)) for rw in raws}) > 1}
            results[-1]["bit_area"] = is_bit_packed_area(protocol, tag)
            results[-1]["bits_on"] = sorted(now)
            results[-1]["bits_changed"] = sorted(ever_changed)
            results[-1]["bits_series"] = {bt: [1 if bt in set(s7_word_bits(tag["area"], tag["start_byte"], rw)) else 0 for rw in raws]
                                          for bt in ever_changed}

    # 32-bit pairing: adjacent entries in `tags` are adjacent addresses
    # by construction (build_range_tags steps by 1 device number or 2
    # bytes), so results[i] and results[i+1] are a valid pair to try as
    # one 32-bit value.
    #
    # The displayed "float32_guess" is only shown when at least one of
    # the pair actually changed across snapshots. A static bit pattern
    # that happens to decode plausibly is indistinguishable from two
    # unrelated static/unused int16 values that coincidentally combine
    # into something plausible-looking -- with thousands of addresses
    # scanned, that coincidence is common, not meaningful. Requiring
    # real movement as corroborating evidence is what actually
    # distinguishes a likely float tag from noise.
    #
    # candidates_32bit (used by Search) is still computed regardless --
    # a deliberate search for a known static setpoint value is a
    # legitimate use case even without observed change.
    latest_by_name = {r["name"]: r["latest"] for r in results}
    changed_by_name = {r["name"]: r["changed"] for r in results}
    result_by_name = {r["name"]: r for r in results}
    for i, tag in enumerate(tags[:-1]):
        name = tag["name"]
        next_name = tags[i + 1]["name"]
        if result_by_name.get(name, {}).get("bit_area") or result_by_name.get(next_name, {}).get("bit_area"):
            continue  # digital inputs/outputs are bits, not numbers: no 32-bit/float reading
        if name in latest_by_name and next_name in latest_by_name:
            result_by_name[name]["candidates_32bit"] = compute_32bit_candidates(
                latest_by_name[name], latest_by_name[next_name]
            )
            has_evidence = changed_by_name.get(name) or changed_by_name.get(next_name)
            if has_evidence:
                guess = guess_float32_pair(latest_by_name[name], latest_by_name[next_name])
                result_by_name[name]["float32_guess"] = guess
                result_by_name[name]["float32_pair_with"] = next_name if guess is not None else None
            else:
                result_by_name[name]["float32_guess"] = None
                result_by_name[name]["float32_pair_with"] = None

    out_queue.put(("results", (conn.name, job_label, results)))


def run_full_plc_scan_job(conn, protocol, options, num_snapshots, delay_s, out_queue, stop_event=None):
    """Runs multiple run_range_scan() calls back to back, covering
    every selected device-code/area/register-type -- the 'scan the
    whole PLC' entry point. Runs entirely in a background thread;
    the caller can close any dialog immediately after starting this.
    Checks stop_event between sub-scans (and run_range_scan itself
    checks it between batches), so Stop takes effect promptly rather
    than only between whole device-codes/areas."""
    max_addr = options["max_address"]

    if protocol == "mc_protocol_3e":
        for code in options["device_codes"]:
            if stop_event is not None and stop_event.is_set():
                out_queue.put(("status", "Stopped -- remaining device codes skipped"))
                break
            tags = build_range_tags(protocol, {"device_code": code, "start": 0, "end": max_addr})
            run_range_scan(conn, protocol, tags, num_snapshots, delay_s, f"{code} (0-{max_addr})", out_queue, stop_event)

    elif protocol == "s7comm":
        if "DB" in options["areas"]:
            out_queue.put(("status", "Discovering DBs before scanning..."))
            try:
                db_list = discover_db_numbers_sync(conn, options.get("max_db_probe", 50), out_queue)
            except Exception as e:
                db_list = []
                out_queue.put(("status", f"DB discovery failed: {explain_exception(e, 's7comm', ip=conn.interface.get('ip'))}"))
            if not db_list:
                out_queue.put(("status", "No DBs found to scan"))
            for db in db_list:
                if stop_event is not None and stop_event.is_set():
                    out_queue.put(("status", "Stopped -- remaining DBs skipped"))
                    break
                tags = build_range_tags(protocol, {"area": "DB", "db_number": db, "start": 0, "end": max_addr})
                run_range_scan(conn, protocol, tags, num_snapshots, delay_s, f"DB{db} (0-{max_addr})", out_queue, stop_event)

        for area in ("I", "Q", "M"):
            if stop_event is not None and stop_event.is_set():
                break
            if area in options["areas"]:
                tags = build_range_tags(protocol, {"area": area, "start": 0, "end": max_addr})
                run_range_scan(conn, protocol, tags, num_snapshots, delay_s, f"{area} (0-{max_addr})", out_queue, stop_event)

    else:  # modbus
        for rtype in options["register_types"]:
            if stop_event is not None and stop_event.is_set():
                out_queue.put(("status", "Stopped -- remaining register types skipped"))
                break
            tags = build_range_tags(protocol, {"register_type": rtype, "start": 0, "end": max_addr})
            run_range_scan(conn, protocol, tags, num_snapshots, delay_s, f"{rtype}[0-{max_addr}]", out_queue, stop_event)

    out_queue.put(("job_done", None))


class PollLogCollector(logging.Handler):
    """Keeps the drivers' per-tag warnings of the latest poll ("[group] tag NAME decode error: TEXT"; the driver leaves that tag out of its answer),
    so the Live values screen can say WHICH tag failed and why. Also stops Python printing those warnings to the console."""
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.errors = {}

    def emit(self, record):
        try:
            args = record.args or ()
            tag = str(args[1]) if len(args) >= 2 else "*"
            text = str(args[-1]) if len(args) >= 3 else "read failed"
        except Exception:
            tag, text = "*", "error"
        self.errors[tag] = text

    def take(self):
        errors, self.errors = self.errors, {}
        return errors


def show_value(value):
    """A live value for the table: 1.0 -> 1, 20.0 -> 20 (the drivers scale everything as a float), other numbers as they are."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


HEALTH_COLOURS = {"green": "#2fb463", "amber": "#e0a100", "red": "#e0483f", "grey": "#8a8a8a"}


def connection_health(status, health, tag_count):
    """(colour, text) for one connection: green = connected and every tag reads, amber = connecting / some tags fail, red = no connection or no
    tag reads, grey = not polling. `status` is the connection's status string, `health` the poller's last report (or None)."""
    status = status or "idle"
    if status.startswith("error"):
        return "red", "No connection: " + status[len("error:"):].strip() if status.startswith("error:") else "No connection"
    if status in ("idle", "stopped"):
        return "grey", "Not reading"
    if status == "connecting":
        return "amber", "Connecting..."
    if not health or not health.get("polls"):
        return "amber", "Connected, waiting for the first reading"
    bad = len(health.get("bad", {}))
    if tag_count and bad >= tag_count:
        first = next(iter(health["bad"].values()), "no value")
        return "red", f"Connected, but no tag can be read ({first})"
    if bad:
        return "amber", f"Reading {max(0, tag_count - bad)} of {tag_count} tags; {bad} failing"
    return "green", f"Reading {tag_count} tag(s) OK, {health.get('cycle_ms', 0):.0f} ms per poll"


class Connection:
    def __init__(self, name, protocol, interface, plc_type=None, enabled=True, poll_interval_s=2.0):
        self.name = name
        self.protocol = protocol
        self.interface = interface
        self.enabled = enabled              # a disabled connection is kept but not polled
        self.poll_interval_s = poll_interval_s
        self.plc_type = plc_type            # the gateway's PLC-type name (plc_catalog), or None when only a protocol was chosen
        self.tags = []
        self.thread = None
        self.latest_values = {}
        self.last_updated = {}
        self.status = "idle"
        self.health = None                  # the poller's last report: polls, errors, cycle_ms, bad {tag: error text}


class PollerThread(threading.Thread):
    def __init__(self, conn: Connection, interval_s: float, out_queue: queue.Queue):
        super().__init__(daemon=True)
        self.conn = conn
        self.interval_s = interval_s
        self.out_queue = out_queue
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        asyncio.run(self._run_async())

    async def _run_async(self):
        group_cfg = self._build_driver_config()
        driver = DRIVER_FACTORY[self.conn.protocol](group_cfg)
        collector = PollLogCollector()
        loggers = [logging.getLogger(n) for n in DRIVER_LOGGERS]
        for lg in loggers:
            lg.addHandler(collector)
        try:
            await self._poll_loop(driver, collector)
        finally:
            for lg in loggers:
                lg.removeHandler(collector)

    async def _poll_loop(self, driver, collector):
        polls = errors = 0
        try:
            self.out_queue.put(("conn_status", (self.conn.name, "connecting")))
            await driver.connect()
            self.out_queue.put(("conn_status", (self.conn.name, "connected")))
        except Exception as e:
            self.out_queue.put(("conn_status", (self.conn.name, f"error: {explain_exception(e, self.conn.protocol, ip=self.conn.interface.get('ip'))}")))
            return

        while not self._stop_event.is_set():
            cycle_start = time.monotonic()
            try:
                values = await driver.poll()
                ts = time.strftime("%H:%M:%S")
                self.out_queue.put(("values", (self.conn.name, values, ts)))
                polls += 1
                bad = collector.take()
                for t in self.conn.tags:                   # a tag with no value and no message still failed
                    if t["name"] not in values:
                        bad.setdefault(t["name"], "no value")
                known = {t["name"] for t in self.conn.tags}
                bad = {k: v for k, v in bad.items() if k in known}
                errors += len(bad)
                self.out_queue.put(("health", (self.conn.name, {
                    "polls": polls, "errors": errors, "cycle_ms": (time.monotonic() - cycle_start) * 1000, "bad": bad, "at": ts})))
                self.out_queue.put(("conn_status", (self.conn.name, "connected")))
            except Exception as e:
                errors += 1
                self.out_queue.put(("conn_status", (self.conn.name, f"error: {explain_exception(e, self.conn.protocol, ip=self.conn.interface.get('ip'))}")))

            elapsed = time.monotonic() - cycle_start
            wait_left = max(0, self.interval_s - elapsed)
            slept = 0.0
            while slept < wait_left and not self._stop_event.is_set():
                step = min(0.1, wait_left - slept)
                time.sleep(step)
                slept += step

        try:
            await driver.disconnect()
        except Exception:
            pass
        self.out_queue.put(("conn_status", (self.conn.name, "stopped")))

    def _build_driver_config(self):
        tags = []
        for t in self.conn.tags:
            entry = {"name": t["name"], "mqtt_key": t["name"], "multiplier": 1.0, "offset": 0.0}
            entry.update({k: v for k, v in t.items() if k != "name"})
            tags.append(entry)

        if self.conn.protocol in ("modbus_tcp", "modbus_rtu"):
            return {
                "interface": self.conn.interface,
                "devices": [{"unit_id": self.conn.interface.get("unit_id", 1), "tags": tags}],
            }
        return {"interface": self.conn.interface, "tags": tags}


TLS_CHOICES = [("auto", "Auto (best version both sides support)"), ("1.0", "TLS 1.0 (old, insecure)"), ("1.1", "TLS 1.1 (old, insecure)"),
               ("1.2", "TLS 1.2"), ("1.3", "TLS 1.3")]
MQTT_VERSIONS = [("3.1.1", "MQTT 3.1.1"), ("3.1", "MQTT 3.1")]
QOS_CHOICES = [("0", "0 - at most once"), ("1", "1 - at least once"), ("2", "2 - exactly once")]


def build_tls_context(tls_version="auto", ca_cert=None, client_cert=None, client_key=None, verify=True):
    """The ssl context for an MQTT connection, set like the gateway's TLS page: a fixed version (1.0 to 1.3) or auto, the CA file, the
    client certificate and key (mutual TLS), and whether the broker's certificate is checked. Reading TLS 1.0 / 1.1 needs an OpenSSL that
    still allows them: it is asked for, but a modern system may refuse (the connect error then says so)."""
    import ssl
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    versions = {"1.0": ssl.TLSVersion.TLSv1, "1.1": ssl.TLSVersion.TLSv1_1, "1.2": ssl.TLSVersion.TLSv1_2, "1.3": ssl.TLSVersion.TLSv1_3}
    if tls_version in versions:
        if tls_version in ("1.0", "1.1"):
            try:
                ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
            except ssl.SSLError:
                pass
        ctx.minimum_version = ctx.maximum_version = versions[tls_version]
    elif tls_version != "auto":
        raise ValueError(f"unknown TLS version {tls_version!r}")
    if verify:
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        if ca_cert:
            ctx.load_verify_locations(cafile=ca_cert)
        else:
            ctx.load_default_certs()
    else:                                              # for a test broker with its own certificate only: nothing proves who answers
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if client_cert:
        ctx.load_cert_chain(certfile=client_cert, keyfile=client_key or None)
    return ctx


class MQTTPublisher:
    def __init__(self):
        self.client = None
        self.connected = False
        self.qos = 1
        self.retain = False
        self.last_error = ""

    def connect(self, host, port, client_id, username, password,
                use_tls, ca_cert, client_cert, client_key, tls_version="auto", verify=True,
                qos=1, retain=False, keepalive=30, clean_session=True, mqtt_version="3.1.1"):
        import paho.mqtt.client as mqtt

        self.qos, self.retain, self.last_error = int(qos), bool(retain), ""
        protocol = mqtt.MQTTv31 if mqtt_version == "3.1" else mqtt.MQTTv311
        # A test must never reuse a production client id (ADR-010): an empty id gets a random one.
        cid = client_id or f"protoprobe-{uuid.uuid4().hex[:8]}"
        kwargs = {"client_id": cid, "protocol": protocol, "clean_session": bool(clean_session)}
        api = getattr(mqtt, "CallbackAPIVersion", None)
        self.client = mqtt.Client(api.VERSION2, **kwargs) if api else mqtt.Client(**kwargs)
        if username:
            self.client.username_pw_set(username, password or "")
        if use_tls:
            try:
                self.client.tls_set_context(build_tls_context(tls_version, ca_cert, client_cert, client_key, verify))
            except Exception as exc:
                self.last_error = f"TLS settings: {exc}"
                return False

        def on_connect(c, userdata, flags, rc, *extra):
            self.connected = (getattr(rc, "value", rc) == 0)
            if not self.connected:
                self.last_error = f"the broker refused the connection ({rc})"

        def on_disconnect(c, userdata, *args):
            self.connected = False

        self.client.on_connect = on_connect
        self.client.on_disconnect = on_disconnect
        try:
            self.client.connect(host, port, keepalive=int(keepalive))
        except Exception as exc:                       # includes ssl errors: wrong TLS version, certificate not trusted, refused port
            self.last_error = str(exc)
            return False
        self.client.loop_start()

        for _ in range(50):
            if self.connected:
                return True
            time.sleep(0.1)
        return self.connected

    def publish(self, topic, payload_dict, qos=None, retain=None):
        if not self.client or not self.connected:
            return False
        result = self.client.publish(topic, json.dumps(payload_dict), qos=self.qos if qos is None else int(qos),
                                     retain=self.retain if retain is None else bool(retain))
        result.wait_for_publish(timeout=5)
        return result.is_published()

    def disconnect(self):
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
        self.connected = False


# --- OEE Configuration --------------------------------------------------------

class OEEScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.test_value_entries = {}
        self._build()

    def refresh_cards(self):
        oee = self.app.compute_oee()
        cfg = self.app.oee_config
        if oee["oee"] is not None:
            total = f"{oee['oee']:.1f}%"
        elif cfg.get("last_result") is not None:          # the last manual formula test, until the mapping is complete
            total = f"{cfg['last_result']:.1f}%" if cfg.get("as_percent") else f"{cfg['last_result']:.2f}"
        else:
            total = "--"
        values = (f"{oee['availability']:.1f}%" if oee["availability"] is not None else "--",
                  str(oee["cycles"]) if oee["cycles"] is not None else "--", oee["mode"] or "--", total)
        for label, value in zip(self.cards, values):
            label.configure(text=value)

    def _build(self):
        ttk.Label(self, text="OEE configuration", font=(ui_style.FONT, 16)).pack(
            anchor="w", padx=20, pady=(20, 4)
        )
        ttk.Label(
            self,
            text="Use tag names in the formula. Type test values to check it.",
            foreground=themes.colour("muted"), wraplength=760, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 12))

        cards = ttk.Frame(self)                                 # today's figures, once the formula is set and polling runs
        cards.pack(fill="x", padx=20, pady=(0, 6))
        self.cards = []
        for i, title in enumerate(("Availability today", "Cycles today", "Mode", "OEE (est.)")):
            cards.columnconfigure(i, weight=1)
            card = ttk.Frame(cards, relief="ridge", borderwidth=1)
            card.grid(row=0, column=i, padx=4, sticky="nsew")
            ttk.Label(card, text=title, foreground=themes.colour("muted"), font=(ui_style.FONT, 9)).pack(anchor="w", padx=10, pady=(4, 0))
            value = ttk.Label(card, text="--", font=(ui_style.FONT, 14))
            value.pack(anchor="w", padx=10, pady=(0, 4))
            self.cards.append(value)

        std_frame = ttk.LabelFrame(self, text="Standard mapping (optional -- fills the formula box for you)")
        std_frame.pack(fill="x", padx=20, pady=6)

        self.run_status_entry = self._labeled_entry(std_frame, "Run status tag name", "Run_Status")
        self.total_count_entry = self._labeled_entry(std_frame, "Total count tag name", "Total_Count")
        self.reject_count_entry = self._labeled_entry(std_frame, "Reject count tag name", "Reject_Count")
        self.planned_time_entry = self._labeled_entry(std_frame, "Planned production time (min)", "480")
        self.ideal_cycle_entry = self._labeled_entry(std_frame, "Ideal cycle time (s)", "30")

        ttk.Button(std_frame, text="Fill formula from standard mapping", command=self.fill_standard_formula).pack(
            anchor="w", padx=8, pady=8
        )

        formula_frame = ttk.LabelFrame(self, text="Custom formula")
        formula_frame.pack(fill="x", padx=20, pady=6)
        ttk.Label(
            formula_frame,
            text="Example: (Total_Count - Reject_Count) / Total_Count",
            foreground=themes.colour("muted"), wraplength=760, justify="left",
        ).pack(anchor="w", padx=8, pady=(8, 4))

        self.formula_text = tk.Text(formula_frame, height=2, font=("Consolas", 10))
        self.app.dark_aware_texts.append(self.formula_text)
        self.formula_text.insert("1.0", "(Total_Count - Reject_Count) / Total_Count")
        self.formula_text.pack(fill="x", padx=8, pady=4)

        self.as_percent = tk.BooleanVar(value=True)
        ttk.Checkbutton(formula_frame, text="Show result as a percentage (x 100)", variable=self.as_percent).pack(
            anchor="w", padx=8, pady=(0, 8)
        )

        ttk.Button(formula_frame, text="Load test-value fields for this formula", command=self.load_test_fields).pack(
            anchor="w", padx=8, pady=(0, 8)
        )

        self.test_frame = ttk.LabelFrame(self, text="Test values (type numbers, or pull from live data)")
        self.test_frame.pack(fill="x", padx=20, pady=6)
        self.test_fields_container = ttk.Frame(self.test_frame)
        self.test_fields_container.pack(fill="x", padx=8, pady=8)
        ttk.Label(self.test_fields_container, text="Click \"Load test-value fields\" above first.", foreground=themes.colour("muted")).pack()
        ttk.Button(self.test_frame, text="Fill from live data", command=self.fill_from_live).pack(
            anchor="w", padx=8, pady=(0, 8)
        )

        result_frame = ttk.Frame(self)
        result_frame.pack(fill="x", padx=20, pady=10)
        ttk.Button(result_frame, text="Test formula", command=self.test_formula).pack(side="left")
        ttk.Button(result_frame, text="Save OEE config", command=self.save_config).pack(side="left", padx=8)
        self.result_label = ttk.Label(result_frame, text="", font=(ui_style.FONT, 12))
        self.result_label.pack(side="left", padx=16)

        session_frame = ttk.LabelFrame(self, text="Live session (since the last reset)")
        session_frame.pack(fill="x", padx=20, pady=(10, 20))
        self.session_labels = {}
        grid = ttk.Frame(session_frame)
        grid.pack(fill="x", padx=8, pady=8)
        for i, key in enumerate(["run_time", "cycles", "availability", "performance", "quality", "oee"]):
            titles = {"run_time": "Run time", "cycles": "Cycles", "availability": "Availability",
                      "performance": "Performance", "quality": "Quality", "oee": "OEE"}
            cell = ttk.Frame(grid)
            cell.grid(row=0, column=i, padx=10)
            ttk.Label(cell, text=titles[key], foreground=themes.colour("muted"), font=(ui_style.FONT, 9)).pack()
            lbl = ttk.Label(cell, text="--", font=(ui_style.FONT, 13))
            lbl.pack()
            self.session_labels[key] = lbl
        ttk.Button(session_frame, text="Reset session", command=self.app_reset_session).pack(anchor="w", padx=8, pady=(0, 8))

    def app_reset_session(self):
        self.app.reset_oee_session()
        self.refresh()

    def fill_from_live(self):
        metrics = self.app.get_flat_metrics()
        if not self.test_value_entries:
            self.load_test_fields()
        missing = []
        for name, entry in self.test_value_entries.items():
            if name in metrics:
                entry.delete(0, "end")
                entry.insert(0, str(metrics[name]))
            else:
                missing.append(name)
        if missing:
            messagebox.showinfo(
                "Some tags not found",
                f"No live value yet for: {', '.join(missing)}. Check the tag name matches "
                f"exactly, and that Start All is running on Connections.",
            )

    def refresh(self):
        rt = self.app.oee_runtime
        oee = self.app.compute_oee()
        self.session_labels["run_time"].configure(text=f"{rt['run_seconds']:.0f}s")
        self.session_labels["cycles"].configure(text=str(oee["cycles"]) if oee["cycles"] is not None else "--")
        self.session_labels["availability"].configure(
            text=f"{oee['availability']:.1f}%" if oee["availability"] is not None else "--"
        )
        self.session_labels["performance"].configure(
            text=f"{oee['performance']:.1f}%" if oee["performance"] is not None else "--"
        )
        self.session_labels["quality"].configure(
            text=f"{oee['quality']:.1f}%" if oee["quality"] is not None else "--"
        )
        self.session_labels["oee"].configure(text=f"{oee['oee']:.1f}%" if oee["oee"] is not None else "--")

    def _labeled_entry(self, parent, label, default):
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=8, pady=3)
        ttk.Label(row, text=label, width=30).pack(side="left")
        e = ttk.Entry(row, width=25)
        e.insert(0, default)
        e.pack(side="left")
        return e

    def fill_standard_formula(self):
        total = self.total_count_entry.get().strip() or "Total_Count"
        reject = self.reject_count_entry.get().strip() or "Reject_Count"
        formula = f"(({total} - {reject}) / {total})"
        self.formula_text.delete("1.0", "end")
        self.formula_text.insert("1.0", formula)
        messagebox.showinfo(
            "Formula filled",
            "This is the Quality factor as a starting point. Availability and Performance "
            "depend on run-time tracking over a shift, which needs live polling (Step 3) "
            "rather than a single instant value.",
        )

    def load_test_fields(self):
        expr = self.formula_text.get("1.0", "end").strip()
        tag_names = extract_tag_names(expr)
        for child in self.test_fields_container.winfo_children():
            child.destroy()
        self.test_value_entries.clear()

        if not tag_names:
            ttk.Label(self.test_fields_container, text="No tag names found in the formula.", foreground=themes.colour("muted")).pack()
            return

        for name in tag_names:
            row = ttk.Frame(self.test_fields_container)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=name, width=25).pack(side="left")
            e = ttk.Entry(row, width=15)
            e.insert(0, "0")
            e.pack(side="left")
            self.test_value_entries[name] = e

    def test_formula(self):
        expr = self.formula_text.get("1.0", "end").strip()
        if not expr:
            messagebox.showerror("Empty formula", "Type a formula first")
            return
        if not self.test_value_entries:
            self.load_test_fields()
            if not self.test_value_entries:
                return

        values = {}
        for name, entry in self.test_value_entries.items():
            try:
                values[name] = float(entry.get().strip())
            except ValueError:
                messagebox.showerror("Invalid value", f"'{name}' needs a number")
                return

        try:
            result = safe_eval(expr, values)
        except FormulaError as e:
            messagebox.showerror("Formula error", str(e))
            self.result_label.configure(text="")
            return

        display = result * 100 if self.as_percent.get() else result
        unit = "%" if self.as_percent.get() else ""
        self.result_label.configure(text=f"Result: {display:.2f}{unit}")

        self.app.oee_config["last_result"] = display
        self.app.oee_config["as_percent"] = self.as_percent.get()
        self.app.refresh_dashboard()

    def save_config(self):
        self.app.oee_config.update({
            "run_status_tag": self.run_status_entry.get().strip(),
            "total_count_tag": self.total_count_entry.get().strip(),
            "reject_count_tag": self.reject_count_entry.get().strip(),
            "planned_time_min": self.planned_time_entry.get().strip(),
            "ideal_cycle_s": self.ideal_cycle_entry.get().strip(),
            "formula": self.formula_text.get("1.0", "end").strip(),
            "as_percent": self.as_percent.get(),
        })
        messagebox.showinfo("Saved", "OEE configuration saved for this session.")


# --- Connections & Tags --------------------------------------------------------

class ConnectionsScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self._build()

    def _build(self):
        ttk.Label(self, text="Connections", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 4))

        def group(parent, title, buttons):
            box = ttk.LabelFrame(parent, text=title, padding=(8, 4))
            box.pack(side="left", padx=(0, 10))
            out = []
            for text, command in buttons:
                out.append(ttk.Button(box, text=text, command=command))
                out[-1].pack(side="left", padx=2)
            return box, out

        top = ttk.Frame(self)
        top.pack(fill="x", padx=20, pady=4)
        _, (add, _find) = group(top, "New", [("Add Connection", self.open_add_connection), ("Find a PLC", self.open_find_plc)])
        add.configure(style="Accent.TButton")
        group(top, "Settings file", [("Save Multi-PLC Config", self.save_full_config), ("Load Multi-PLC Config", self.load_full_config)])
        mid = ttk.Frame(self)
        mid.pack(fill="x", padx=20, pady=4)
        self.selected_box, self.selected_buttons = group(mid, "Selected connection", [
            ("Read a Value", self.open_quick_read), ("Scan for Live Tags", self.open_scan_dialog), ("Manage Tags", self.open_tag_manager),
            ("Import tags from file...", self.open_import_dialog), ("Edit", self.open_edit_connection), ("Remove", self.remove_connection)])

        ctrl = ttk.Frame(self)                          # the bottom rows are packed before the table, so a low window shrinks the table and not them
        ctrl.pack(side="bottom", fill="x", padx=20, pady=(4, 12))
        self.start_btn = ttk.Button(ctrl, text="Start All", command=self.start_all)
        self.start_btn.pack(side="left", padx=(0, 4))
        self.stop_btn = ttk.Button(ctrl, text="Stop All", command=self.stop_all, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        ttk.Label(ctrl, text="Reads the tags of every connection.", foreground=themes.colour("muted")).pack(side="left", padx=8)
        self.detail = ttk.Label(self, text="", justify="left", wraplength=900)
        self.detail.pack(side="bottom", fill="x", padx=20, pady=(0, 4))
        self.detail.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(300, e.width - 10)))

        self.conn_tree = ttk.Treeview(self, columns=("name", "protocol", "address", "tags", "every", "status"), show="headings", height=6)
        for colour, hex_colour in HEALTH_COLOURS.items():
            self.conn_tree.tag_configure(colour, foreground=hex_colour)
        for col, label, w, grow in [("name", "Name", 120, False), ("protocol", "PLC", 190, True), ("address", "Address", 210, True),
                                    ("tags", "Tags", 45, False), ("every", "Every", 50, False), ("status", "Status", 230, True)]:
            self.conn_tree.heading(col, text=label, anchor="w")
            self.conn_tree.column(col, width=w, minwidth=40, anchor="w", stretch=grow)
        self.conn_tree.pack(fill="both", expand=True, padx=20, pady=8)
        self.conn_tree.bind("<<TreeviewSelect>>", self.show_selected)
        self.conn_tree.bind("<Double-1>", lambda e: self.open_edit_connection() if self.conn_tree.identify_row(e.y) else None)
        self.show_selected()

    def refresh(self):
        if not hasattr(self, "_empty_hint"):
            self._empty_hint = help_ui.make_empty_hint(self.conn_tree, "No connections yet.\nPress Add Connection, choose the PLC type and type its IP address.\nAddress not known? Press Find a PLC.")
        help_ui.toggle_hint(self._empty_hint, not self.app.connections)
        tree = self.conn_tree
        for name in tree.get_children():
            if name not in self.app.connections:
                tree.delete(name)
        for i, (name, conn) in enumerate(self.app.connections.items()):
            plc = plc_catalog.get(conn.plc_type).label if getattr(conn, "plc_type", None) else PROTOCOL_LABELS[conn.protocol]
            colour, text = self._health(conn)
            values = (name, plc, connection_dialog.address_text(conn.protocol, conn.interface), len(conn.tags), f"{conn.poll_interval_s:g} s", "\u25cf " + text)
            if tree.exists(name):                       # changed in place: the table does not flicker or lose its place while it is reading
                tree.item(name, values=values, tags=(colour,))
                tree.move(name, "", i)
            else:
                tree.insert("", i, iid=name, values=values, tags=(colour,))
        if len(self.app.connections) == 1 and not tree.selection():
            tree.selection_set(next(iter(self.app.connections)))
        self.show_selected()

    @staticmethod
    def _health(conn):
        if not getattr(conn, "enabled", True):
            return "grey", "Off: not part of Start All"
        return connection_health(conn.status, getattr(conn, "health", None), len(conn.tags))

    def show_selected(self, _event=None):
        """The buttons that need a connection are grey until one is chosen, and the whole status of that one is written out under the table."""
        names = [n for n in self.conn_tree.selection() if n in self.app.connections]
        for b in self.selected_buttons:
            b.configure(state="normal" if names else "disabled")
        self.selected_box.configure(text=f"Selected: {names[0][:40]}" if len(names) == 1 else f"Selected: {len(names)} connections" if names else "Selected connection")
        if not names:
            self.detail.configure(text="Click a connection to work with it." if self.app.connections else "", foreground=themes.colour("muted"))
            return
        conn = self.app.connections[names[0]]
        colour, text = self._health(conn)
        if colour == "grey" and getattr(conn, "enabled", True):
            text = ("Next: press Start All to read its tags." if conn.tags else
                    "Next: Read a Value to prove the link, then add tags with Scan for Live Tags, Manage Tags or Import tags from file.")
        self.detail.configure(text=f"{names[0]}: {text}", foreground=themes.colour({"green": "ok", "amber": "warn", "red": "fail"}.get(colour, "muted")))

    def _conn_selection(self):
        """The selected connection row; with none selected, the first connection is picked (and shown selected) so the user is never asked to
        click a row first. An empty tuple only when there is no connection at all."""
        sel = self.conn_tree.selection()
        if not sel and self.app.connections:
            first = next(iter(self.app.connections))
            self.conn_tree.selection_set(first)
            sel = (first,)
        return sel

    def open_add_connection(self):
        self._connection_dialog(existing=None)

    def open_find_plc(self):
        """Network tools > Devices: the scanner that finds a PLC."""
        self.app.show_screen("network")
        screen = self.app.screens["network"]
        screen.tabs.select(screen.scanner)
        screen.scanner.load_adapters()
        return screen.scanner

    def add_found_connection(self, ip, suggestion):
        """Create the connection a Find my PLC suggestion describes. Returns its name."""
        base = "plc_" + ip.split(".")[-1]
        name, n = base, 2
        while name in self.app.connections:
            name, n = f"{base}_{n}", n + 1
        self.app.connections[name] = Connection(name, suggestion["protocol"], dict(suggestion["interface"]), suggestion["key"])
        self.refresh()
        self.app.refresh_dashboard()
        return name

    def open_edit_connection(self):
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return
        self._connection_dialog(existing=self.app.connections[sel[0]])

    def _connection_dialog(self, existing):
        return connection_dialog.ConnectionDialog(self, sys.modules[__name__], existing)

    def remove_connection(self):
        sel = self.conn_tree.selection()
        if not sel:
            messagebox.showinfo("Remove connection", "Click the connection you want to remove first.")
            return
        tags = sum(len(self.app.connections[n].tags) for n in sel if n in self.app.connections)
        if not messagebox.askyesno("Remove connection", f"Remove {', '.join(sel)} and its {tags} tag(s)?\nThis only removes it from ProtoProbe; the PLC is not touched."):
            return
        for name in sel:
            self.app.connections.pop(name, None)
        self.refresh()
        self.app.refresh_dashboard()

    def _s7_guided_dialog(self, parent, conn, on_saved, quick=False, existing=None):
        """Add one Siemens tag the way the gateway's own dialog does it: pick the register type, enter the address, see the address spelled out,
        choose the data type, press Test read to see the value right away."""
        win = tk.Toplevel(parent)
        win.title(f"Read a value -- {conn.name}" if quick else "Edit Siemens tag" if existing else "Add Siemens tag")
        win.geometry("1140x700" if quick else "640x640")
        if not quick:
            win.grab_set()
        box = ttk.Frame(win)                         # the form; in quick mode the watch list sits to its right
        if quick:
            box.pack(side="left", fill="y")
            side = ttk.Frame(win)
            side.pack(side="left", fill="both", expand=True, padx=(0, 10), pady=10)
        else:
            box.pack(fill="both", expand=True)

        ttk.Label(box, text="Tag name (used if you add it as a tag)" if quick else "Tag name").pack(anchor="w", padx=10, pady=(10, 0))
        name_var = tk.StringVar(value=f"Tag{len(conn.tags) + 1}")
        ttk.Entry(box, textvariable=name_var, width=40).pack(anchor="w", padx=10)

        ttk.Label(box, text="1. Choose the register type", font=(ui_style.FONT, 10, "bold")).pack(anchor="w", padx=10, pady=(12, 2))
        grid = ttk.Frame(box)
        grid.pack(anchor="w", padx=10)
        choice = tk.StringVar(value="M|bit")
        titles = {"bit": "Bit (1 bit)", "byte": "Byte (8 bit)", "word": "Word (16 bit)", "dword": "DWord (32 bit)"}
        for c, width in enumerate(s7_address.WIDTHS, start=1):
            ttk.Label(grid, text=titles[width]).grid(row=0, column=c, padx=4, pady=2)
        labels = {"I": ("I", "IB", "IW", "ID"), "Q": ("Q", "QB", "QW", "QD"), "M": ("M", "MB", "MW", "MD"),
                  "DB": ("DBn.DBX", "DBn.DBB", "DBn.DBW", "DBn.DBD")}
        rows = {"I": "I (Input)", "Q": "Q (Output)", "M": "M (Bit memory)", "DB": "DB (Data block)"}
        for r, area in enumerate(s7_address.AREAS, start=1):
            ttk.Label(grid, text=rows[area], width=16).grid(row=r, column=0, sticky="w")
            for c, width in enumerate(s7_address.WIDTHS, start=1):
                ttk.Radiobutton(grid, text=labels[area][c - 1], style="Toolbutton", width=9, variable=choice, value=f"{area}|{width}",
                                state="normal" if s7_address.readable(width) else "disabled").grid(row=r, column=c, padx=3, pady=2)
        ttk.Label(box, text="Grey byte values (IB, MB, DBB) cannot be read yet.", foreground=themes.colour("muted")).pack(
            anchor="w", padx=10)

        ttk.Label(box, text="2. Enter the address", font=(ui_style.FONT, 10, "bold")).pack(anchor="w", padx=10, pady=(12, 2))
        addr = ttk.Frame(box)
        addr.pack(anchor="w", padx=10)
        db_var, byte_var, bit_var = tk.StringVar(value="1"), tk.StringVar(value="0"), tk.StringVar(value="0")
        ttk.Label(addr, text="DB number").grid(row=0, column=0, padx=4)
        db_entry = ttk.Entry(addr, textvariable=db_var, width=8)
        db_entry.grid(row=1, column=0, padx=4)
        ttk.Label(addr, text="Byte offset").grid(row=0, column=1, padx=4)
        ttk.Entry(addr, textvariable=byte_var, width=8).grid(row=1, column=1, padx=4)
        ttk.Label(addr, text="Bit (0-7)").grid(row=0, column=2, padx=4)
        bit_entry = ttk.Entry(addr, textvariable=bit_var, width=8)
        bit_entry.grid(row=1, column=2, padx=4)

        preview = ttk.Label(box, text="", font=("Consolas", 12, "bold"))
        preview.pack(anchor="w", padx=10, pady=(10, 0))

        ttk.Label(box, text="3. Data type and scaling", font=(ui_style.FONT, 10, "bold")).pack(anchor="w", padx=10, pady=(12, 2))
        dt = ttk.Frame(box)
        dt.pack(anchor="w", padx=10)
        type_var, scale_var, offset_var, unit_var = tk.StringVar(), tk.StringVar(value="1"), tk.StringVar(value="0"), tk.StringVar()
        ttk.Label(dt, text="Data type").grid(row=0, column=0, sticky="w", padx=4)
        type_cb = ttk.Combobox(dt, textvariable=type_var, state="readonly", width=18)
        type_cb.grid(row=0, column=1, padx=4)
        for i, (text, var) in enumerate((("Scale", scale_var), ("Offset", offset_var), ("Unit", unit_var)), start=1):
            ttk.Label(dt, text=text).grid(row=i, column=0, sticky="w", padx=4, pady=2)
            ttk.Entry(dt, textvariable=var, width=20).grid(row=i, column=1, padx=4, pady=2)

        value_label = ttk.Label(box, text="", font=(ui_style.FONT, 22, "bold"))
        if quick:
            value_label.pack(anchor="w", padx=10, pady=(10, 0))
        result = ttk.Label(box, text="", wraplength=600, justify="left")
        result.pack(anchor="w", padx=10, pady=(4, 0))

        def current():
            area, width = choice.get().split("|")
            return area, width

        def build():
            area, width = current()
            return s7_address.build_tag(name_var.get(), area, width, db_var.get() or 0, byte_var.get() or 0, bit_var.get() or 0,
                                        type_var.get() or None, float(scale_var.get() or 1), float(offset_var.get() or 0), unit_var.get().strip())

        def update(*_):
            area, width = current()
            options = s7_address.data_types_for(width)
            type_cb.configure(values=options)
            if type_var.get() not in options:
                type_var.set(options[0] if options else "")
            db_entry.configure(state="normal" if area == "DB" else "disabled")
            bit_entry.configure(state="normal" if width == "bit" else "disabled")
            try:
                text = s7_address.address_text(area, width, db_var.get() or 0, byte_var.get() or 0, bit_var.get() or 0)
                preview.configure(text=f"{text}   ({s7_address.friendly_type(type_var.get())})", foreground=themes.colour("ok"))
            except ValueError as exc:
                preview.configure(text=str(exc), foreground=themes.colour("fail"))

        for var in (choice, db_var, byte_var, bit_var, type_var):
            var.trace_add("write", update)
        update()
        def fill_from(tag):
            """Put an existing tag's register, address, type and scaling into the form."""
            old_type = tag.get("data_type", "int16")
            old_width = "bit" if old_type == "bit" else "dword" if ("32" in old_type) else "word"
            name_var.set(tag["name"])
            db_var.set(str(tag.get("db_number") or 1))
            byte_var.set(str(tag.get("start_byte", 0)))
            bit_var.set(str(tag.get("bit_offset", 0)))
            choice.set(f"{tag.get('area', 'M')}|{old_width}")
            if old_type not in s7_address.data_types_for(old_width):
                type_cb.configure(values=s7_address.data_types_for(old_width) + [old_type])
            type_var.set(old_type)
            scale_var.set(str(tag.get("multiplier", 1.0)))
            offset_var.set(str(tag.get("offset", 0.0)))
            unit_var.set(str(tag.get("unit", "")))
            update()

        if existing:                                  # editing: start from what the tag is now
            fill_from(existing)

        test_queue = queue.Queue()
        keep_var = tk.BooleanVar(value=False)
        busy = {"reading": False}

        def test_read(*_):
            if busy["reading"] or not win.winfo_exists():
                return
            try:
                tag = build()
            except ValueError as exc:
                result.configure(text=str(exc), foreground=themes.colour("fail"))
                return
            busy["reading"] = True
            result.configure(text="Reading...", foreground=themes.colour("muted"))

            def worker():
                test_queue.put(read_tag_once(conn, tag))

            threading.Thread(target=worker, daemon=True).start()

            def check():
                if not win.winfo_exists():
                    return
                try:
                    value, error = test_queue.get_nowait()
                except queue.Empty:
                    win.after(100, check)
                    return
                busy["reading"] = False
                stamp = time.strftime("%H:%M:%S")
                if error is None:
                    value_label.configure(text=str(show_value(value)), foreground=themes.colour("ok"))
                    result.configure(text=f"\u25cf Read OK  ({stamp})", foreground=themes.colour("ok"))
                else:
                    hint = explain_s7_error(error)
                    value_label.configure(text="--", foreground=themes.colour("fail"))
                    result.configure(text=f"\u25cf Read failed ({stamp}): {error}" + (f"\n{hint}" if hint else ""), foreground=themes.colour("fail"))
                if keep_var.get():
                    win.after(1000, test_read)

            win.after(100, check)

        def keep_toggled(*_):
            if keep_var.get():
                test_read()

        def save():
            try:
                tag = build()
            except ValueError as exc:
                messagebox.showerror("Cannot add", str(exc))
                return
            if existing:
                if any(t["name"] == tag["name"] and t is not existing for t in conn.tags):
                    messagebox.showerror("Duplicate", f"Tag '{tag['name']}' already exists")
                    return
                conn.latest_values.pop(existing["name"], None)
                existing.clear()
                existing.update(tag)                  # the same dict: everything that holds this tag sees the change
                on_saved()
                win.destroy()
                return
            if any(t["name"] == tag["name"] for t in conn.tags):
                messagebox.showerror("Duplicate", f"Tag '{tag['name']}' already exists")
                return
            conn.tags.append(tag)
            on_saved()
            win.destroy()

        if quick:
            ttk.Label(side, text="Values to watch (several at once)", font=(ui_style.FONT, 10, "bold")).pack(anchor="w", pady=(10, 4))
            cols = ("name", "address", "value", "quality")
            watch = ttk.Treeview(side, columns=cols, show="headings", height=14, selectmode="extended")
            for col, text, width in (("name", "Name", 140), ("address", "Address", 100), ("value", "Value", 190), ("quality", "Quality", 60)):
                watch.heading(col, text=text)
                watch.column(col, width=width, anchor="w" if col == "name" else "center")
            for colour, hex_colour in HEALTH_COLOURS.items():
                watch.tag_configure(colour, foreground=hex_colour)
            watch.pack(fill="both", expand=True)
            watch_status = ttk.Label(side, text="Press 'Add to list' to put the address on the left into the list.", foreground=themes.colour("muted"),
                                     wraplength=420, justify="left")
            watch_status.pack(anchor="w", pady=(6, 0))
            watched = []                             # tag dicts, in the order of the list
            list_keep = tk.BooleanVar(value=False)
            list_busy = {"reading": False}
            list_results = queue.Queue()

            def add_to_list():
                try:
                    tag = build()
                except ValueError as exc:
                    watch_status.configure(text=str(exc), foreground=themes.colour("fail"))
                    return
                area, width = current()
                address = s7_address.address_text(area, width, db_var.get() or 0, byte_var.get() or 0, bit_var.get() or 0)
                if any(t["name"] == tag["name"] for t in watched):
                    tag["name"] = f"{tag['name']}_{address}"
                if any(t["name"] == tag["name"] for t in watched):
                    watch_status.configure(text=f"'{tag['name']}' is already in the list.", foreground=themes.colour("fail"))
                    return
                tag["_address"] = address
                watched.append(tag)
                watch.insert("", "end", iid=tag["name"], tags=("grey",), values=(tag["name"], address, "", "--"))
                watch_status.configure(text=f"{len(watched)} value(s) in the list.", foreground=themes.colour("muted"))
                name_var.set(f"Tag{len(conn.tags) + len(watched) + 1}")

            def load_selected(*_):
                sel = watch.selection()
                if sel:
                    fill_from(next(t for t in watched if t["name"] == sel[0]))
                    watch_status.configure(text="Loaded into the form: change it, then press 'Update selected'.", foreground=themes.colour("muted"))

            def update_selected():
                sel = watch.selection()
                if not sel:
                    watch_status.configure(text="Select a row in the list first (double-click loads it into the form).", foreground=themes.colour("fail"))
                    return
                try:
                    tag = build()
                except ValueError as exc:
                    watch_status.configure(text=str(exc), foreground=themes.colour("fail"))
                    return
                area, width = current()
                index = next(i for i, t in enumerate(watched) if t["name"] == sel[0])
                if any(t["name"] == tag["name"] for i, t in enumerate(watched) if i != index):
                    watch_status.configure(text=f"'{tag['name']}' is already in the list.", foreground=themes.colour("fail"))
                    return
                tag["_address"] = s7_address.address_text(area, width, db_var.get() or 0, byte_var.get() or 0, bit_var.get() or 0)
                watched[index] = tag
                watch.delete(sel[0])
                watch.insert("", index, iid=tag["name"], tags=("grey",), values=(tag["name"], tag["_address"], "", "--"))
                watch.selection_set(tag["name"])
                watch_status.configure(text=f"Updated: {tag['name']} is now {tag['_address']}.", foreground=themes.colour("muted"))

            watch.bind("<Double-1>", load_selected)
            watch.bind("<Return>", load_selected)          # the same from the keyboard
            watch.load_selected = load_selected            # so a test can call it: Windows does not deliver a generated key event to a window without focus

            def remove_from_list():
                for iid in watch.selection():
                    watched[:] = [t for t in watched if t["name"] != iid]
                    watch.delete(iid)

            def read_list(*_):
                if list_busy["reading"] or not win.winfo_exists() or not watched:
                    return
                list_busy["reading"] = True
                tags = [{k: v for k, v in t.items() if k != "_address"} for t in watched]
                threading.Thread(target=lambda: list_results.put(read_tags_once(conn, tags)), daemon=True).start()

                def check():
                    if not win.winfo_exists():
                        return
                    try:
                        results = list_results.get_nowait()
                    except queue.Empty:
                        win.after(100, check)
                        return
                    list_busy["reading"] = False
                    good = 0
                    for tag in watched:
                        if tag["name"] not in watch.get_children():
                            continue
                        value, error = results.get(tag["name"], (None, "no value"))
                        if error is None:
                            good += 1
                        watch.item(tag["name"], tags=(("green" if error is None else "red"),),
                                   values=(tag["name"], tag["_address"], show_value(value) if error is None else str(error).replace("Read operation failed: ", ""),
                                   "Good" if error is None else "Bad"))
                    watch_status.configure(text=f"\u25cf {good} of {len(watched)} read OK  ({time.strftime('%H:%M:%S')})",
                                           foreground=themes.colour("ok") if good == len(watched) else themes.colour("warn") if good else themes.colour("fail"))
                    if list_keep.get():
                        win.after(1000, read_list)

                win.after(100, check)

            def save_list():
                added = 0
                for tag in watched:
                    if any(t["name"] == tag["name"] for t in conn.tags):
                        continue
                    conn.tags.append({k: v for k, v in tag.items() if k != "_address"})
                    added += 1
                if added:
                    on_saved()
                watch_status.configure(text=f"{added} tag(s) added to the connection.", foreground=themes.colour("muted"))

            row = ttk.Frame(side)
            row.pack(fill="x", pady=(8, 0))
            ttk.Button(row, text="Add to list", command=add_to_list).pack(side="left")
            ttk.Button(row, text="Update selected", command=update_selected).pack(side="left", padx=(6, 0))
            ttk.Button(row, text="Remove selected", command=remove_from_list).pack(side="left", padx=6)
            ttk.Button(row, text="Read list now", command=read_list).pack(side="left")
            row2 = ttk.Frame(side)
            row2.pack(fill="x", pady=(6, 0))
            ttk.Checkbutton(row2, text="Keep reading the list (every second)", variable=list_keep,
                            command=lambda: read_list() if list_keep.get() else None).pack(side="left")
            ttk.Button(row2, text="Add all as tags", command=save_list).pack(side="right")

        buttons = ttk.Frame(box)
        buttons.pack(anchor="e", padx=10, pady=14, fill="x")
        ttk.Button(buttons, text="Read now" if quick else "Test read", command=test_read).pack(side="left")
        if quick:
            ttk.Checkbutton(buttons, text="Keep reading (every second)", variable=keep_var, command=keep_toggled).pack(side="left", padx=12)
            ttk.Button(buttons, text="Close", command=win.destroy).pack(side="right", padx=4)
            ttk.Button(buttons, text="Add as tag", command=save).pack(side="right", padx=4)
        else:
            ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right", padx=4)
            ttk.Button(buttons, text="Save" if existing else "OK", command=save).pack(side="right", padx=4)
        return win

    def open_tag_manager(self):
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return
        conn = self.app.connections[sel[0]]

        win = tk.Toplevel(self)
        win.title(f"Tags -- {conn.name}")
        win.geometry("600x500")
        win.grab_set()

        tree = ttk.Treeview(win, columns=("name", "fields"), show="headings", height=14)
        tree.heading("name", text="Name")
        tree.heading("fields", text="Address / Fields")
        tree.column("name", width=180)
        tree.column("fields", width=380)
        tree.pack(fill="both", expand=True, padx=8, pady=8)

        def refresh_tags():
            tree.delete(*tree.get_children())
            for t in conn.tags:
                data_type = t.get("data_type", "")
                fields_str = f"{format_address(conn.protocol, t)}  ({data_type})" if data_type else format_address(conn.protocol, t)
                tree.insert("", "end", iid=t["name"], values=(t["name"], fields_str))
        refresh_tags()

        def tag_dialog(existing_tag):
            twin = tk.Toplevel(win)
            twin.title("Edit Tag" if existing_tag else "Add Tag")
            twin.geometry("440x440")
            twin.grab_set()

            ttk.Label(twin, text="Name").pack(anchor="w", padx=8, pady=(8, 0))
            name_e = ttk.Entry(twin, width=32)
            name_e.insert(0, existing_tag["name"] if existing_tag else "")
            name_e.pack(anchor="w", padx=8)

            field_entries = {}
            for label, default in TAG_FIELDS[conn.protocol]:
                row = ttk.Frame(twin)
                row.pack(fill="x", padx=8, pady=3)
                ttk.Label(row, text=label, width=14).pack(side="left")
                if label in FIELD_OPTIONS:
                    e = ttk.Combobox(row, values=FIELD_OPTIONS[label]["options"], width=18, state="readonly")
                    e.set(str(existing_tag.get(label, default)) if existing_tag else default)
                else:
                    e = ttk.Entry(row, width=22)
                    e.insert(0, str(existing_tag.get(label, default)) if existing_tag else default)
                e.pack(side="left")
                field_entries[label] = e

            hints = {label for label, _ in TAG_FIELDS[conn.protocol] if label in FIELD_OPTIONS}
            if hints:
                hint_frame = ttk.Frame(twin)
                hint_frame.pack(fill="x", padx=8, pady=(8, 0))
                for label in hints:
                    ttk.Label(hint_frame, text=FIELD_OPTIONS[label]["hint"], wraplength=400,
                              foreground=themes.colour("muted"), font=(ui_style.FONT, 8), justify="left").pack(anchor="w", pady=1)

            if conn.protocol == "opcua":
                ttk.Button(
                    twin, text="Browse Server for Tags...",
                    command=lambda: self._open_opcua_browser(conn, field_entries.get("node_id"))
                ).pack(pady=(10, 0))

            if conn.protocol == "bacnet_ip":
                ttk.Button(
                    twin, text="Browse Device for Tags...",
                    command=lambda: self._open_bacnet_browser(
                        conn, name_e, field_entries.get("object_type"), field_entries.get("object_instance")
                    )
                ).pack(pady=(10, 0))

            def save_tag():
                name = name_e.get().strip()
                if not name:
                    messagebox.showerror("Invalid", "Name required")
                    return
                if existing_tag and existing_tag in conn.tags:
                    conn.tags.remove(existing_tag)
                elif not existing_tag and any(t["name"] == name for t in conn.tags):
                    messagebox.showerror("Duplicate", f"Tag '{name}' already exists")
                    return

                new_tag = {"name": name}
                for k, e in field_entries.items():
                    raw = e.get().strip()
                    new_tag[k] = raw if k in FIELD_OPTIONS else coerce(raw)

                conn.tags.append(new_tag)
                refresh_tags()
                self.refresh()
                self.app.refresh_dashboard()
                twin.destroy()

            ttk.Button(twin, text="Save", command=save_tag).pack(pady=10)

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=8, pady=4)
        def add_tag():
            if conn.protocol == "s7comm":
                def saved():
                    refresh_tags()
                    self.refresh()
                    self.app.refresh_dashboard()
                self._s7_guided_dialog(win, conn, saved)
            else:
                tag_dialog(None)

        ttk.Button(btn_row, text="Add Tag", command=add_tag).pack(side="left", padx=2)
        if conn.protocol == "s7comm":
            ttk.Button(btn_row, text="Add Tag (fields)", command=lambda: tag_dialog(None)).pack(side="left", padx=2)

        def edit_selected():
            sel2 = tree.selection()
            if not sel2:
                messagebox.showinfo("Select a tag", "Click a tag's row above first")
                return
            existing_tag = next(t for t in conn.tags if t["name"] == sel2[0])
            tag_dialog(existing_tag)

        ttk.Button(btn_row, text="Edit Selected", command=edit_selected).pack(side="left", padx=2)

        def remove_selected():
            sel2 = tree.selection()
            for name in sel2:
                conn.tags = [t for t in conn.tags if t["name"] != name]
            refresh_tags()
            self.refresh()
            self.app.refresh_dashboard()

        ttk.Button(btn_row, text="Remove Selected", command=remove_selected).pack(side="left", padx=2)

        def import_csv():
            path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv")])
            if not path:
                return
            expected_cols = ["name"] + [label for label, _ in TAG_FIELDS[conn.protocol]]
            added, skipped = 0, 0
            with open(path, newline="") as f:
                reader = csv.DictReader(f)
                missing = [c for c in expected_cols if c not in (reader.fieldnames or [])]
                if missing:
                    messagebox.showerror(
                        "CSV columns don't match",
                        f"This protocol needs columns: {', '.join(expected_cols)}\nMissing: {', '.join(missing)}"
                    )
                    return
                for row in reader:
                    name = row["name"].strip()
                    if not name or any(t["name"] == name for t in conn.tags):
                        skipped += 1
                        continue
                    new_tag = {"name": name}
                    for label, _ in TAG_FIELDS[conn.protocol]:
                        val = row[label].strip()
                        new_tag[label] = val if label in FIELD_OPTIONS else coerce(val)
                    conn.tags.append(new_tag)
                    added += 1
            refresh_tags()
            self.refresh()
            self.app.refresh_dashboard()
            messagebox.showinfo("Import complete", f"Added {added} tag(s), skipped {skipped} (blank/duplicate).")

        ttk.Button(btn_row, text="Import from CSV...", command=import_csv).pack(side="left", padx=2)
        ttk.Label(
            win, text=f"CSV columns required: name, {', '.join(l for l, _ in TAG_FIELDS[conn.protocol])}",
            foreground=themes.colour("muted"), wraplength=560,
        ).pack(anchor="w", padx=8, pady=(0, 6))

        tree.bind("<Double-1>", lambda e: edit_selected())

    def open_import_dialog(self, path=None):
        """Find tag candidates in an Excel/CSV list or a text PDF and add the ticked ones to the selected connection (reads text only)."""
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return None
        conn = self.app.connections[sel[0]]
        if path is None:
            path = filedialog.askopenfilename(title="Tag list, export or PDF", filetypes=[
                ("Tag lists", "*.xlsx *.xlsm *.csv *.txt *.tsv *.pdf"), ("All files", "*.*")])
            if not path:
                return None
        res = tag_import.load(path, hint=conn.protocol)
        win = tk.Toplevel(self)
        win.title(f"Import tags -- {conn.name}")
        win.geometry("1000x560")
        ttk.Label(win, wraplength=960, foreground=themes.colour("muted"), justify="left",
                  text="Each row is a guess: confirm it on the machine. For scans, use Project files.").pack(anchor="w", padx=12, pady=(10, 4))
        msg = ttk.Label(win, text=res["error"] or f"{len(res['candidates'])} candidate(s) in {os.path.basename(path)}",
                        foreground=themes.colour("fail") if res["error"] else themes.colour("muted"))
        msg.pack(anchor="w", padx=12)
        if not res["error"]:
            ttk.Label(win, wraplength=960, justify="left", text=tag_import.explain(conn.protocol, res["candidates"], self.app.connections)
                      ).pack(anchor="w", padx=12, pady=(2, 0))
        cols = ("name", "address", "type", "role", "fits", "comment", "note")
        tree = ttk.Treeview(win, columns=cols, show="headings", selectmode="extended")
        for col, label, w in (("name", "Name", 150), ("address", "Address", 100), ("type", "Type", 60), ("role", "Suggested use", 190),
                              ("fits", "Fits this connection", 110), ("comment", "Comment", 220), ("note", "Note", 180)):
            tree.heading(col, text=label)
            tree.column(col, width=w, anchor="w")
        tree.pack(fill="both", expand=True, padx=12, pady=6)
        cands = tag_import.sort_best_first(res["candidates"])
        for i, c in enumerate(cands):
            ok = tag_import.fits(conn.protocol, c)
            tree.insert("", "end", iid=str(i), values=(c["name"], c["address"] or "(no address)", c["type"], c["why"].split(":")[0] if c["why"] else "",
                                                       "yes" if ok else "no", c["comment"], c["why_not"] or c["source"]))
        win.import_tree, win.import_cands, win.import_conn = tree, cands, conn

        def add(output):
            chosen = [cands[int(i)] for i in tree.selection()]
            if not chosen:
                messagebox.showinfo("Select rows", "Select one or more rows first.", parent=win)
                return
            added, already, misfit = tag_import.add_to_connection(conn, chosen, output=output)
            docs = self.app.__dict__.setdefault("evidence_docs", {})           # names and comments of the imported list: the Evidence screen uses them (redacted)
            for c in chosen:
                if tag_import.fits(conn.protocol, c) and (c["name"] or c["comment"]):
                    docs[c["address"]] = {"name": c["name"], "comment": c["comment"]}
            self.refresh()
            self.app.refresh_dashboard()
            if "live_values" in self.app.screens:
                self.app.screens["live_values"].refresh()
            messagebox.showinfo("Added", f"Added {added} tag(s); {already} already existed; {misfit} did not fit this connection.\n"
                                         "Check data types before relying on them.", parent=win)
        win.import_add = add
        row = ttk.Frame(win)
        row.pack(fill="x", padx=12, pady=(0, 10))
        ttk.Button(row, text="Add selected", command=lambda: add(False)).pack(side="left")
        ttk.Button(row, text="Add + include in output JSON", command=lambda: add(True)).pack(side="left", padx=6)
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right")
        return win

    def open_capture(self):
        """A small Wireshark: pick the network adapter from a list (Wi-Fi, Ethernet ...), then record either only the packets to and from the selected
        connection's PLC, or every IPv4 packet that adapter hands to this PC. Decodes MC / S7 / Modbus and the common ports, says why a read failed
        (PLC mode) or who talked to whom (all mode), saves a .pcap for Wireshark. Passive: it sends nothing itself. Needs administrator on Windows."""
        import capture
        sel = self._conn_selection()
        conn = self.app.connections[sel[0]] if sel else (next(iter(self.app.connections.values()), None))
        ip = (conn.interface.get("ip") or conn.interface.get("device_ip")) if conn else None
        adapters = netcheck.named_adapters(hidden_kwargs=hidden_subprocess_kwargs())
        win = tk.Toplevel(self)
        win.title("Capture traffic" + (f" -- {conn.name} ({ip})" if ip else ""))
        win.geometry(f"980x{min(900, win.winfo_screenheight() - 80)}")          # 720 was too short: the Start/Stop toolbar at the
        win.minsize(820, 600)                                                   # bottom got pushed off-screen on a normal laptop display
        ttk.Label(win, text="Pick the adapter, Start, do the read, Stop. Needs Run as administrator. " + capture.COVERAGE_NOTE, wraplength=940, foreground=themes.colour("muted")).pack(anchor="w", padx=8, pady=(8, 2))
        lst = ttk.Treeview(win, columns=("name", "kind", "ip"), show="headings", height=5, selectmode="browse")
        for c, t, w in (("name", "Adapter", 360), ("kind", "Type", 90), ("ip", "IP address", 140)):
            lst.heading(c, text=t)
            lst.column(c, width=w)
        lst.pack(fill="x", padx=8, pady=4)
        lst.tag_configure("wifi", foreground=themes.colour("accent"))
        for i, a in enumerate(adapters):
            lst.insert("", "end", iid=str(i), values=(a["name"], a["kind"], a["ip"]), tags=(("wifi",) if a["kind"] == "Wi-Fi" else ()))
        if not adapters:
            ttk.Label(win, text="This PC's adapters could not be read. The adapter that routes to the PLC is used.", foreground=themes.colour("warn")).pack(anchor="w", padx=8)
        mode = tk.StringVar(value="plc" if ip else "all")
        mrow = ttk.Frame(win)
        mrow.pack(fill="x", padx=8)
        ttk.Radiobutton(mrow, text=f"Only traffic with the PLC {ip}" if ip else "Only traffic with the PLC (no connection with an IP yet)", variable=mode, value="plc",
                        state="normal" if ip else "disabled").pack(side="left")
        ttk.Radiobutton(mrow, text="Everything this adapter delivers to this PC (IPv4)", variable=mode, value="all").pack(side="left", padx=14)
        erow = ttk.Frame(win)
        erow.pack(fill="x", padx=8)
        engine = tk.StringVar(value="own")
        ttk.Label(erow, text="Capture with:").pack(side="left")
        ttk.Radiobutton(erow, text="ProtoProbe (administrator; MC, S7, Modbus)", variable=engine, value="own").pack(side="left", padx=6)
        ttk.Radiobutton(erow, text="Wireshark's engine (all protocols; needs Wireshark)", variable=engine, value="tshark").pack(side="left", padx=6)
        if ip:                                                    # choose the adapter that is on the PLC's network, like Wireshark's busy interface
            for i, a in enumerate(adapters):
                if netcheck.same_network(a["ip"], ip, a["mask"]):
                    lst.selection_set(str(i))
                    break
        if not lst.selection() and adapters:
            pref = next((i for i, a in enumerate(adapters) if a["kind"] in ("Wi-Fi", "Ethernet")), 0)
            lst.selection_set(str(pref))
        frow = ttk.Frame(win)
        frow.pack(fill="x", padx=8)
        ttk.Label(frow, text="Show only (for example S7, port 502, error):").pack(side="left")
        filt = tk.StringVar()
        ttk.Entry(frow, textvariable=filt, width=28).pack(side="left", padx=6)
        packets_box = tk.Text(win, wrap="none", font=("Consolas", 9), height=14)
        packets_box.pack(fill="both", expand=True, padx=8, pady=6)
        counter = ttk.Label(win, text="", foreground=themes.colour("muted"))
        counter.pack(anchor="w", padx=8)
        ttk.Label(win, text="What the packets say (click a packet line above to see its bytes)").pack(anchor="w", padx=8)
        analysis_box = tk.Text(win, wrap="word", font=(ui_style.FONT, 10), height=9)
        analysis_box.pack(fill="x", padx=8, pady=(0, 6))
        state = {"cap": None, "lines": [], "t0": None, "mode": "all", "shown": []}
        incoming = queue.Queue()

        def show_line(pkt, text):
            if len(state["lines"]) <= 5000 and capture.matches_filter(pkt, filt.get()):          # a busy adapter must not freeze the window
                packets_box.insert("end", text + "\n")
                state["shown"].append(len(state["lines"]) - 1)
                packets_box.see("end")

        def redraw(*_):
            cap = state["cap"] or state.get("done")
            packets_box.delete("1.0", "end")
            state["shown"] = []
            if cap:
                for i, pkt in enumerate(cap.packets[:5000]):
                    if capture.matches_filter(pkt, filt.get()):
                        packets_box.insert("end", capture.line(pkt, cap.local_ip, state["t0"]) + "\n")
                        state["shown"].append(i)

        filt.trace_add("write", redraw)

        def show_bytes(_event=None):
            cap = state["cap"] or state.get("done")
            row = int(packets_box.index("insert").split(".")[0]) - 1
            if cap and 0 <= row < len(state["shown"]):
                pkt = cap.packets[state["shown"][row]]
                name, text = capture.annotate(pkt)
                analysis_box.delete("1.0", "end")
                fields = capture.protocol_fields(pkt)
                detail = ("\n".join(fields) + "\n\n") if fields else ""
                analysis_box.insert("end", f"Packet {state['shown'][row] + 1}: {pkt['src']} -> {pkt['dst']}  {name}: {text}\n\n{detail}{capture.hexdump(pkt['raw'])}")

        packets_box.bind("<ButtonRelease-1>", show_bytes)

        def drain():
            try:
                while True:
                    pkt = incoming.get_nowait()
                    text = capture.line(pkt, state["cap"].local_ip, state["t0"])
                    state["lines"].append(text)
                    show_line(pkt, text)
            except queue.Empty:
                pass
            if state["cap"] is not None and win.winfo_exists():
                counter.configure(text=f"{len(state['cap'].packets)} packet(s) captured" + (" (only the first 5000 are shown, all are kept for the .pcap)" if len(state["lines"]) > 5000 else ""))
                win.after(200, drain)

        def start_tshark():
            """Wireshark's own engine in the background (tshark); its lines are shown here, and on Stop the saved .pcap gets ProtoProbe's verdict."""
            tshark = tshark_tools.find_tshark()
            if not tshark:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", wireshark_tools.DOWNLOAD_HINT)
                return
            chosen = lst.selection()
            adapter = adapters[int(chosen[0])]["name"] if chosen and adapters else ""
            number = wireshark_tools.resolve_interface(adapter, wireshark_tools.list_interfaces(tshark, hidden_kwargs=hidden_subprocess_kwargs()))
            if not number:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", f"Wireshark does not list an adapter called '{adapter}'. Run `tshark -D` and compare, or use ProtoProbe's own capture.")
                return
            import tempfile
            path = os.path.join(tempfile.mkdtemp(prefix="protoprobe-"), "capture.pcap")
            only_plc = bool(mode.get() == "plc" and ip)
            try:
                live = tshark_live.LiveCapture(tshark, number, path, ip if only_plc else "", hidden_kwargs=hidden_subprocess_kwargs())
            except ValueError as exc:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", str(exc))
                return
            error = live.start()
            if error:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", error)
                return
            state.update(live=live, live_path=path, live_n=0, mode="plc" if only_plc else "all", done=None, shown=[], lines=[])
            packets_box.delete("1.0", "end")
            analysis_box.delete("1.0", "end")
            analysis_box.insert("end", "Wireshark's engine (tshark) is capturing on " + adapter + " ... press Stop when you are done. The lines are Wireshark's own decoding.")
            drain_live()

        def drain_live():
            live = state.get("live")
            if live is None or not win.winfo_exists():
                return
            try:
                for _ in range(300):                                       # a burst must not freeze the window: the rest waits for the next round
                    text = tshark_live.format_line(live.lines.get_nowait())
                    state["live_n"] += 1
                    if state["live_n"] <= 5000 and all(w in text.lower() for w in filt.get().lower().split()):
                        packets_box.insert("end", text + "\n")
                        packets_box.see("end")
            except queue.Empty:
                pass
            counter.configure(text=f"{state['live_n']} packet(s) seen by Wireshark's engine")
            failure = live.failure()
            if failure:
                state["live"] = None
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", failure)
                return
            win.after(100, drain_live)

        def stop_tshark():
            live = state.get("live")
            if live is None:
                return
            state["live"] = None
            live.stop()
            analysis_box.delete("1.0", "end")
            if os.path.exists(state["live_path"]) and os.path.getsize(state["live_path"]) > 24:
                open_file(state["live_path"])                                  # ProtoProbe's own verdict over what Wireshark's engine saved
            else:
                analysis_box.insert("end", "Nothing was captured. " + live.stderr_text())

        def start():
            if engine.get() == "tshark":
                if state.get("live") is None:
                    start_tshark()
                return
            if state["cap"] is not None:
                return
            chosen = lst.selection()
            local = adapters[int(chosen[0])]["ip"] if chosen and adapters else None
            only_plc = mode.get() == "plc" and ip
            cap = capture.Capture(ip if only_plc else None, on_packet=incoming.put, local_ip=local, any_host=not only_plc)
            error = cap.start()
            if error:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", error)
                return
            state.update(cap=cap, lines=[], t0=cap.t0, mode="plc" if only_plc else "all", done=None, shown=[])
            packets_box.delete("1.0", "end")
            analysis_box.delete("1.0", "end")
            analysis_box.insert("end", f"Capturing on {cap.local_ip} ... press Stop when you are done.")
            drain()

        def stop():
            if state.get("live") is not None:
                stop_tshark()
                return
            cap = state["cap"]
            if cap is None:
                return
            cap.stop()
            time.sleep(0.3)
            state["cap"] = None
            while not incoming.empty():                      # packets that arrived after the last refresh
                pkt = incoming.get_nowait()
                text = capture.line(pkt, cap.local_ip, state["t0"])
                state["lines"].append(text)
                show_line(pkt, text)
            analysis_box.delete("1.0", "end")
            lines = capture.analyze(cap.packets, cap.local_ip, ip) if state["mode"] == "plc" else capture.conversations(cap.packets, cap.local_ip) + [""] + capture.tcp_health(cap.packets)
            analysis_box.insert("end", "\n".join(lines))
            if state["mode"] == "plc":
                conn_report.record("INFO", "capture verdict", ip, "", None, "\n".join(lines))
            counter.configure(text=f"{len(cap.packets)} packet(s) captured")
            state["done"] = cap
            self.app.last_capture = (cap.packets, cap.local_ip, ip if state["mode"] == "plc" else None)

        def test_read():
            if not conn or conn.protocol != "mc_protocol_3e":
                messagebox.showinfo("Capture traffic", "Do the read in ProtoProbe now (Read a Value, or a scan), while the capture runs.", parent=win)
                return
            tag = {"name": "t", "device_code": "D", "device_number": 0, "data_type": "int16"}
            threading.Thread(target=lambda: read_tag_once(conn, tag), daemon=True).start()

        def save_pcap():
            cap = state.get("done") or state["cap"]
            if not cap or not cap.packets:
                messagebox.showinfo("Capture traffic", "Nothing captured yet.", parent=win)
                return
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".pcap", initialfile="capture.pcap")
            if path:
                capture.write_pcap(path, cap.packets)

        def copy_text():
            win.clipboard_clear()
            win.clipboard_append("\n".join(state["lines"]) + "\n\n" + analysis_box.get("1.0", "end"))

        def open_file(path=None):
            """Analyse a capture made elsewhere (Wireshark pcap / pcapng): same lines, filter, bytes and verdict as a live capture."""
            if state["cap"] is not None:
                stop()
            path = path or filedialog.askopenfilename(parent=win, filetypes=[("Captures", "*.pcap *.pcapng *.cap"), ("All files", "*.*")])
            if not path:
                return None
            packets, skipped, error = capture.load_capture(path)
            if error:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", error)
                return None
            local = capture.guess_local_ip(packets, ip) if ip else None
            if ip and not local:
                analysis_box.delete("1.0", "end")
                analysis_box.insert("end", f"The file has {len(packets)} IPv4 packet(s) but none to or from {ip}. Check the connection's IP, or use 'Everything' mode.")
                mode.set("all")
            cap = capture.Capture(ip, local_ip=local, any_host=not (ip and local))
            cap.packets, cap.local_ip = packets, local or (packets[0]["src"] if packets else "")
            t0 = packets[0]["ts"] if packets else 0
            state.update(cap=None, done=cap, t0=t0, lines=[capture.line(p, cap.local_ip, t0) for p in packets], mode="plc" if (ip and local) else "all", shown=[])
            redraw()
            lines = capture.analyze(packets, cap.local_ip, ip) if state["mode"] == "plc" else capture.conversations(packets, cap.local_ip) + [""] + capture.tcp_health(packets)
            note = f"File: {os.path.basename(path)}: {len(packets)} IPv4 packet(s)" + (f", {skipped} other frame(s) not shown (ARP, IPv6 ...)" if skipped else "")
            analysis_box.delete("1.0", "end")
            analysis_box.insert("end", note + "\n\n" + "\n".join(lines))
            counter.configure(text=note)
            self.app.last_capture = (packets, cap.local_ip, ip if state["mode"] == "plc" else None)
            return cap
        win.capture_open = open_file

        def open_in_wireshark():
            """Open the real Wireshark on the selected adapter, already capturing, filtered to this PLC when 'only the PLC' is chosen. Closes nothing here."""
            chosen = lst.selection()
            adapter = adapters[int(chosen[0])]["name"] if chosen and adapters else ""
            started, text = wireshark_tools.launch(adapter, ip if (mode.get() == "plc" and ip) else "", hidden_kwargs=hidden_subprocess_kwargs())
            (messagebox.showinfo if started else messagebox.showwarning)("Capture in Wireshark", text, parent=win)

        def wireshark_analysis():
            """Run Wireshark's own tshark (if installed) over what was captured or opened, and show its Expert Information and conversations."""
            cap = state.get("done") or state["cap"]
            if not cap or not cap.packets:
                messagebox.showinfo("Capture traffic", "Capture something first (or open a capture file).", parent=win)
                return
            import tempfile
            tmp = os.path.join(tempfile.mkdtemp(prefix="protoprobe-"), "capture.pcap")
            capture.write_pcap(tmp, list(cap.packets))
            analysis_box.delete("1.0", "end")
            analysis_box.insert("end", "Asking Wireshark (tshark) to read the capture... this can take a few seconds.")
            hidden = hidden_subprocess_kwargs()

            def work():
                text, error = tshark_tools.analyse(tmp, decode_as=decode_var.get(), hidden_kwargs=hidden)
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                done.put((text, error))
            done = queue.Queue()
            threading.Thread(target=work, daemon=True).start()

            def poll():
                try:
                    text, error = done.get_nowait()
                except queue.Empty:
                    if win.winfo_exists():
                        win.after(200, poll)
                    return
                if win.winfo_exists():
                    analysis_box.delete("1.0", "end")
                    analysis_box.insert("end", error or ("Wireshark's own analysis (tshark):\n\n" + text))
            poll()
        win.capture_wireshark = wireshark_analysis
        win.capture_in_wireshark = open_in_wireshark

        row = ttk.Frame(win)
        row.pack(fill="x", padx=8, pady=(0, 4))
        ttk.Label(row, text="Decode As (optional), for example tcp.port==5006,mbtcp:").pack(side="left")
        decode_var = tk.StringVar()
        ttk.Entry(row, textvariable=decode_var, width=24).pack(side="left", padx=6)
        row = ttk.Frame(win)
        row.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row, text="Start", command=start).pack(side="left", padx=2)
        ttk.Button(row, text="Analyse with Wireshark (tshark)", command=wireshark_analysis).pack(side="left", padx=2)
        ttk.Button(row, text="Capture in Wireshark", command=open_in_wireshark).pack(side="left", padx=2)
        ttk.Button(row, text="Stop", command=stop).pack(side="left", padx=2)
        ttk.Button(row, text="Send a test read", command=test_read).pack(side="left", padx=2)
        ttk.Button(row, text="Save .pcap (for Wireshark)", command=save_pcap).pack(side="left", padx=2)
        ttk.Button(row, text="Open a capture file...", command=open_file).pack(side="left", padx=2)
        ttk.Button(row, text="Connection states", command=self.open_netstat).pack(side="left", padx=2)
        ttk.Button(row, text="Copy text", command=copy_text).pack(side="left", padx=2)
        ttk.Button(row, text="Close", command=lambda: (stop(), win.destroy())).pack(side="right", padx=2)
        win.protocol("WM_DELETE_WINDOW", lambda: (stop(), win.destroy()))
        win.capture_state = state
        win.capture_start = start
        win.capture_stop = stop
        win.capture_engine = engine
        return win

    def open_netstat(self):
        """The connection-state view: this PC's TCP connections (state, program), filterable to the selected PLC, with a plain-words verdict for it. Read-only."""
        sel = self._conn_selection()
        conn = self.app.connections[sel[0]] if sel else (next(iter(self.app.connections.values()), None))
        ip = (conn.interface.get("ip") or conn.interface.get("device_ip")) if conn else ""
        win = tk.Toplevel(self)
        win.title("Connection states" + (f" -- {conn.name} ({ip})" if ip else ""))
        win.geometry("900x560")
        ttk.Label(win, text="ESTABLISHED: healthy.   SYN_SENT that stays: the PLC does not answer.", wraplength=860,
                  foreground=themes.colour("muted")).pack(anchor="w", padx=8, pady=(8, 2))
        top = ttk.Frame(win)
        top.pack(fill="x", padx=8)
        only = tk.BooleanVar(value=bool(ip))
        ttk.Checkbutton(top, text=f"Only this PLC ({ip})" if ip else "Only this PLC (no connection with an IP yet)", variable=only, state="normal" if ip else "disabled").pack(side="left")
        ttk.Label(top, text="Show only (words):").pack(side="left", padx=(14, 4))
        words = tk.StringVar()
        ttk.Entry(top, textvariable=words, width=22).pack(side="left")
        auto = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Refresh every 2 s", variable=auto).pack(side="left", padx=14)
        tree = ttk.Treeview(win, columns=("local", "remote", "state", "process", "pid"), show="headings", height=6)       # grows with the window; the buttons below stay visible
        for c, t, w in (("local", "This PC", 200), ("remote", "Other side", 200), ("state", "State", 120), ("process", "Program", 200), ("pid", "PID", 60)):
            tree.heading(c, text=t)
            tree.column(c, width=w)
        tree.pack(fill="both", expand=True, padx=8, pady=6)
        verdict = tk.Text(win, wrap="word", height=6, font=(ui_style.FONT, 10))
        verdict.pack(fill="x", padx=8, pady=(0, 4))
        status = ttk.Label(win, text="", foreground=themes.colour("muted"))
        status.pack(anchor="w", padx=8)
        state = {"rows": [], "busy": False, "who": ""}
        hidden = hidden_subprocess_kwargs()
        results, answers = queue.Queue(), queue.Queue()

        def show():
            tree.delete(*tree.get_children())
            shown = [r for r in state["rows"] if netstat_tools.matches(r, words.get(), ip if (only.get() and ip) else "")]
            for r in shown:
                tree.insert("", "end", values=(r["local"], r["remote"], r["state"], r["process"], r["pid"]))
            status.configure(text=f"Showing {len(shown)} of {len(state['rows'])} TCP connection(s)")
            verdict.delete("1.0", "end")
            if state["who"]:
                verdict.insert("end", state["who"])                       # the answer stays when the list refreshes
            elif ip:
                verdict.insert("end", netstat_tools.plc_verdict(state["rows"], ip))

        def who_uses(_e=None):
            typed = port.get().strip()
            if not typed.isdigit() or not 0 < int(typed) < 65536:
                state["who"] = "Type a port number from 1 to 65535, for example 1883."
                return show()
            btn_who.configure(state="disabled")
            threading.Thread(target=lambda: answers.put(netstat_tools.port_users(int(typed), hidden_kwargs=hidden)), daemon=True).start()

        def refresh():
            if state["busy"]:
                return
            state["busy"] = True

            def work():
                results.put(netstat_tools.read_connections(hidden_kwargs=hidden))
            threading.Thread(target=work, daemon=True).start()

        def poll():
            if not win.winfo_exists():
                return
            try:
                rows, error = results.get_nowait()
                state.update(rows=rows, busy=False)
                show()
                if error:
                    verdict.delete("1.0", "end")
                    verdict.insert("end", error)
            except queue.Empty:
                pass
            try:
                state["who"] = answers.get_nowait()
                btn_who.configure(state="normal")
                show()
            except queue.Empty:
                pass
            win.after(200, poll)

        def tick():
            if win.winfo_exists():
                if auto.get():
                    refresh()
                win.after(2000, tick)

        def select_state(_e=None):
            chosen = tree.selection()
            if chosen:
                st = tree.item(chosen[0], "values")[2]
                verdict.delete("1.0", "end")
                verdict.insert("end", f"{st}: {netstat_tools.explain(st) or 'no description'}")

        words.trace_add("write", lambda *_: show())
        only.trace_add("write", lambda *_: show())
        tree.bind("<<TreeviewSelect>>", select_state)
        row = ttk.Frame(win)
        row.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row, text="Refresh now", command=refresh).pack(side="left", padx=2)
        ttk.Label(row, text="Port of this PC").pack(side="left", padx=(20, 4))
        port = ttk.Entry(row, width=7)
        port.pack(side="left")
        port.bind("<Return>", who_uses)
        btn_who = ttk.Button(row, text="Who uses this port", command=who_uses)
        btn_who.pack(side="left", padx=6)
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right", padx=2)
        win.port_entry, win.btn_who, win.verdict = port, btn_who, verdict
        win.netstat_refresh, win.netstat_state, win.netstat_tree = refresh, state, tree
        poll()
        tick()
        refresh()
        return win

    def open_doctor(self):
        """Why does this connection not read? Runs doctor.run for the selected Mitsubishi connection and shows the report (copy / save)."""
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return
        conn = self.app.connections[sel[0]]
        ip = conn.interface.get("ip")
        if conn.protocol != "mc_protocol_3e" or not ip:
            messagebox.showinfo("Connection doctor", doctor_not_for(conn.protocol, ip))
            return
        import doctor
        win = tk.Toplevel(self)
        win.title(f"Connection doctor -- {conn.name}")
        win.geometry("760x560")
        box = tk.Text(win, wrap="word", font=("Consolas", 10))
        box.pack(fill="both", expand=True, padx=8, pady=8)
        box.insert("end", "Running the checks (about 10 seconds). Nothing is written to the PLC or changed on this PC...\n")
        row = ttk.Frame(win)
        row.pack(fill="x", padx=8, pady=(0, 8))
        text_holder = {"text": ""}

        def show(text):
            text_holder["text"] = text
            box.delete("1.0", "end")
            box.insert("end", text)

        def worker():
            try:
                result = doctor.run(ip, conn.interface.get("port") if isinstance(conn.interface.get("port"), int) else None,
                                    conn.interface.get("transport", "tcp"))
                text = doctor.report(result, ip)
                conn_report.record("INFO", "connection doctor", conn.name, conn.protocol, conn.interface, text)
            except Exception as exc:              # never leave the window on "Running..."
                text = f"The doctor could not finish: {explain_exception(exc)}"
            win.after(0, lambda: show(text))

        def copy():
            win.clipboard_clear()
            win.clipboard_append(text_holder["text"])

        def save():
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".txt", initialfile="connection-doctor.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text_holder["text"])

        ttk.Button(row, text="Copy report", command=copy).pack(side="left", padx=2)
        ttk.Button(row, text="Save report...", command=save).pack(side="left", padx=2)
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right", padx=2)
        threading.Thread(target=worker, daemon=True).start()

    def open_quick_read(self, parent=None):
        """Read ONE value of the selected connection, the way the gateway's own interface lets you: pick the register type, enter the address,
        see the value (and keep it updating) without making a tag first."""
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return
        conn = self.app.connections[sel[0]]
        if conn.protocol == "s7comm":
            def saved():
                self.refresh()
                self.app.refresh_dashboard()
                messagebox.showinfo("Tag added", "Added to this connection's tags. It will show on Live values once polling is started.")
            return self._s7_guided_dialog(parent or self, conn, saved, quick=True)
        return self._generic_quick_read(conn, parent)

    def _generic_quick_read(self, conn, parent=None):
        """The same one-value reader for the other protocols: the tag fields of the protocol, then Read now."""
        win = tk.Toplevel(parent or self)
        win.title(f"Read a value -- {conn.name}")
        win.geometry("520x420")
        entries = {}
        for label, default in TAG_FIELDS.get(conn.protocol, []):
            row = ttk.Frame(win)
            row.pack(fill="x", padx=10, pady=3)
            ttk.Label(row, text=label, width=16).pack(side="left")
            if label in FIELD_OPTIONS:
                e = ttk.Combobox(row, values=FIELD_OPTIONS[label]["options"], width=20, state="readonly")
                e.set(default)
            else:
                e = ttk.Entry(row, width=24)
                e.insert(0, str(default))
            e.pack(side="left")
            entries[label] = e
        value_label = ttk.Label(win, text="", font=(ui_style.FONT, 22, "bold"))
        value_label.pack(anchor="w", padx=10, pady=(12, 0))
        result = ttk.Label(win, text="", wraplength=490, justify="left")
        result.pack(anchor="w", padx=10)
        keep_var = tk.BooleanVar(value=False)
        results = queue.Queue()
        busy = {"reading": False}

        def read_now(*_):
            if busy["reading"] or not win.winfo_exists():
                return
            tag = {"name": "quick"}
            for k, e in entries.items():
                raw = e.get().strip()
                tag[k] = raw if k in FIELD_OPTIONS else coerce(raw)
            busy["reading"] = True
            result.configure(text="Reading...", foreground=themes.colour("muted"))
            threading.Thread(target=lambda: results.put(read_tag_once(conn, tag)), daemon=True).start()

            def check():
                if not win.winfo_exists():
                    return
                try:
                    value, error = results.get_nowait()
                except queue.Empty:
                    win.after(100, check)
                    return
                busy["reading"] = False
                stamp = time.strftime("%H:%M:%S")
                if error is None:
                    value_label.configure(text=str(show_value(value)), foreground=themes.colour("ok"))
                    result.configure(text=f"\u25cf Read OK  ({stamp})", foreground=themes.colour("ok"))
                else:
                    value_label.configure(text="--", foreground=themes.colour("fail"))
                    result.configure(text=f"\u25cf Read failed ({stamp}): {error}", foreground=themes.colour("fail"))
                if keep_var.get():
                    win.after(1000, read_now)

            win.after(100, check)

        row = ttk.Frame(win)
        row.pack(fill="x", padx=10, pady=14)
        ttk.Button(row, text="Read now", command=read_now).pack(side="left")
        ttk.Checkbutton(row, text="Keep reading (every second)", variable=keep_var,
                        command=lambda: read_now() if keep_var.get() else None).pack(side="left", padx=12)
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right")
        return win

    def open_scan_dialog(self):
        sel = self._conn_selection()
        if not sel:
            messagebox.showinfo("No connection yet", "Add a connection first: press Add Connection, choose the PLC type and type its IP address.")
            return
        conn = self.app.connections[sel[0]]

        if conn.protocol not in ("modbus_tcp", "modbus_rtu", "s7comm", "mc_protocol_3e"):
            messagebox.showinfo(
                "Not needed for this protocol",
                "OPC UA and BACnet already expose real tag names over the wire -- use "
                "'Browse Server for Tags' (OPC UA) or CSV import (BACnet) in Manage Tags "
                "instead of scanning a raw address range.",
            )
            return

        win = tk.Toplevel(self)
        win.title(f"Scan for live tags -- {conn.name}")
        win.geometry("640x850")
        win.grab_set()

        ttk.Label(
            win,
            text="See Scan results. Reads as int16: fix the type after adding a tag.",
            wraplength=600, foreground=themes.colour("muted"), justify="left",
        ).pack(anchor="w", padx=10, pady=(10, 10))

        ttk.Button(win, text="Read one value instead...", command=lambda: self.open_quick_read(win)).pack(anchor="w", padx=10, pady=(0, 4))

        opt_row = ttk.Frame(win)
        opt_row.pack(fill="x", padx=10, pady=4)
        ttk.Label(opt_row, text="Snapshots").pack(side="left")
        snapshots_entry = ttk.Entry(opt_row, width=6)
        snapshots_entry.insert(0, "3")
        snapshots_entry.pack(side="left", padx=(2, 12))
        ttk.Label(opt_row, text="Delay between (s)").pack(side="left")
        delay_entry = ttk.Entry(opt_row, width=6)
        delay_entry.insert(0, "2")
        delay_entry.pack(side="left", padx=(2, 12))

        presets = plc_catalog.scan_presets(getattr(conn, "plc_type", None) or plc_catalog.default_type(conn.protocol))
        if presets:
            preset_row = ttk.Frame(win)
            preset_row.pack(fill="x", padx=10, pady=(4, 0))
            ttk.Label(preset_row, text="Preset").pack(side="left")
            preset_cb = ttk.Combobox(preset_row, values=["(none)"] + [p.label for p in presets], state="readonly", width=56)
            preset_cb.set("(none)")
            preset_cb.pack(side="left", padx=6)
            preset_note = ttk.Label(win, text="", foreground=themes.colour("muted"), wraplength=600, justify="left")
            preset_note.pack(anchor="w", padx=10)

        # ---- Section 1: single area/range (a quick, targeted check) ----
        single_frame = ttk.LabelFrame(win, text="Scan a single area/range")
        single_frame.pack(fill="x", padx=10, pady=6)

        range_frame = ttk.Frame(single_frame)
        range_frame.pack(fill="x", padx=8, pady=6)
        range_entries = {}

        if conn.protocol == "mc_protocol_3e":
            fields = [("device_code", "D"), ("start", "0"), ("end", "100")]
        elif conn.protocol == "s7comm":
            fields = [("area", "DB"), ("db_number", "1"), ("start", "0"), ("end", "100")]
        else:
            fields = [("register_type", "holding"), ("start", "0"), ("end", "100")]

        for label, default in fields:
            row = ttk.Frame(range_frame)
            row.pack(side="left", padx=8)
            ttk.Label(row, text=label).pack()
            if label == "device_code":
                e = ttk.Combobox(row, values=["D", "M", "R", "W", "X", "Y", "TN", "TS", "CN", "CS"], width=6, state="readonly")
                e.set(default)
            elif label == "register_type":
                e = ttk.Combobox(row, values=["holding", "input"], width=10, state="readonly")
                e.set(default)
            elif label == "area":
                e = ttk.Combobox(row, values=["DB", "I", "Q", "M"], width=6, state="readonly")
                e.set(default)
            else:
                e = ttk.Entry(row, width=10)
                e.insert(0, default)
            e.pack()
            range_entries[label] = e

        single_status = ttk.Label(single_frame, text="", foreground=themes.colour("muted"))

        if conn.protocol == "s7comm":
            ttk.Label(
                single_frame, text="I, Q, M rows show bits. DB number is only for area DB.",
                wraplength=600, foreground=themes.colour("muted"), justify="left",
            ).pack(anchor="w", padx=8, pady=(0, 4))

            discover_frame = ttk.Frame(single_frame)
            discover_frame.pack(fill="x", padx=8, pady=(0, 4))
            ttk.Label(discover_frame, text="Don't know which DB numbers exist? Probe up to DB").pack(side="left")
            max_db_entry = ttk.Entry(discover_frame, width=6)
            max_db_entry.insert(0, "50")
            max_db_entry.pack(side="left", padx=4)
            discover_btn = ttk.Button(discover_frame, text="Discover DBs")
            discover_btn.pack(side="left", padx=8)
            # On its own full-width line: the messages (an error and its hint) are long and were cut off at the window edge when they
            # shared the row with the button.
            discover_status = ttk.Label(single_frame, text="", foreground=themes.colour("muted"), wraplength=590, justify="left")
            discover_status.pack(anchor="w", padx=8, pady=(0, 2))

            discovered_list = tk.Listbox(single_frame, height=3, font=("Consolas", 9))
            discovered_list.pack(fill="x", padx=8, pady=(0, 4))

            def use_discovered_db():
                sel3 = discovered_list.curselection()
                if not sel3:
                    return
                db_num = discovered_list.get(sel3[0]).split()[0].replace("DB", "")
                range_entries["db_number"].delete(0, "end")
                range_entries["db_number"].insert(0, db_num)

            discovered_list.bind("<Double-1>", lambda e: use_discovered_db())
            ttk.Label(single_frame, text="Double-click a discovered DB above to use it.", foreground=themes.colour("muted")).pack(
                anchor="w", padx=8, pady=(0, 6)
            )

            discover_out_queue = queue.Queue()

            def start_discover():
                try:
                    max_db = int(max_db_entry.get().strip())
                except ValueError:
                    messagebox.showerror("Invalid input", "Max DB must be a number")
                    return
                discover_btn.configure(state="disabled")
                discover_status.configure(text="Probing...")
                discovered_list.delete(0, "end")

                def worker():
                    run_db_discovery(conn, max_db, discover_out_queue)

                threading.Thread(target=worker, daemon=True).start()
                pump_discover()

            def pump_discover():
                try:
                    while True:
                        kind, data = discover_out_queue.get_nowait()
                        if kind == "status":
                            discover_status.configure(text=data)
                        elif kind in ("db_discovery_error", "db_discovery_done"):
                            if kind == "db_discovery_done":
                                for db in data[0]:
                                    discovered_list.insert("end", f"DB{db}")
                            text, colour = discovery_status(kind, data)
                            discover_btn.configure(state="normal")
                            discover_status.configure(text=text, foreground=colour)
                            return
                except queue.Empty:
                    pass
                win.after(150, pump_discover)

            discover_btn.configure(command=start_discover)

        def start_single_scan():
            try:
                snapshots_n = int(snapshots_entry.get().strip())
                delay_s = float(delay_entry.get().strip())
                params = {k: e.get().strip() for k, e in range_entries.items()}
                if params.get("device_code") in ("X", "Y"):
                    numbers = params["xy_numbers"] = conn.interface.get("xy_numbers")
                    try:
                        for k in ("start", "end"):
                            params[k] = mc_driver.device_number(params["device_code"], params[k], numbers)
                    except ValueError as exc:
                        messagebox.showerror("X / Y numbers", str(exc), parent=win)
                        return
                params = {k: v if isinstance(range_entries.get(k), ttk.Combobox) or k == "xy_numbers" else int(v) for k, v in params.items()}
            except ValueError:
                messagebox.showerror("Invalid input", "Check the range/snapshot fields are valid numbers")
                return

            tags = build_range_tags(conn.protocol, params)
            step = 2 if conn.protocol == "s7comm" else 1
            address_count = max(0, (params["end"] - params["start"]) // step + 1)
            total_reads = address_count * snapshots_n
            est_seconds = total_reads * 0.05 + (snapshots_n - 1) * delay_s

            if address_count > 300:
                proceed = messagebox.askyesno(
                    "Large scan",
                    f"This will read {address_count} addresses x {snapshots_n} snapshots. "
                    f"Rough estimate: {est_seconds/60:.1f} minutes.\n\nContinue?",
                )
                if not proceed:
                    return

            job_label = f"{params.get('device_code', params.get('area', params.get('register_type', '')))} " \
                        f"({params['start']}-{params['end']})"

            self.app.start_background_scan(
                run_range_scan, (conn, conn.protocol, tags, snapshots_n, delay_s, job_label, self.app.scan_out_queue),
            )
            single_status.configure(
                text="Started -- check the 'Scan results' tab. You can close this window now.",
                foreground="green",
            )

        ttk.Button(single_frame, text="Start scan (background)", command=start_single_scan).pack(
            anchor="w", padx=8, pady=6
        )
        single_status.pack(anchor="w", padx=8, pady=(0, 8))

        # ---- Section 2: scan the whole PLC's common areas at once ----
        full_frame = ttk.LabelFrame(win, text="Scan the whole PLC (all common areas, one background job)")
        full_frame.pack(fill="x", padx=10, pady=6)

        full_status = ttk.Label(full_frame, text="", foreground=themes.colour("muted"))
        checkbox_vars = {}

        if conn.protocol == "mc_protocol_3e":
            ttk.Label(full_frame, text="Device codes to include:").pack(anchor="w", padx=8, pady=(6, 0))
            code_row = ttk.Frame(full_frame)
            code_row.pack(fill="x", padx=8)
            for code, default_on in [("D", True), ("M", True), ("R", True), ("W", True)]:
                v = tk.BooleanVar(value=default_on)
                ttk.Checkbutton(code_row, text=code, variable=v).pack(side="left", padx=6)
                checkbox_vars[code] = v
            max_row = ttk.Frame(full_frame)
            max_row.pack(fill="x", padx=8, pady=6)
            ttk.Label(max_row, text="Max address (0 to this, per selected code)").pack(side="left")
            max_addr_entry = ttk.Entry(max_row, width=8)
            max_addr_entry.insert(0, "8000")
            max_addr_entry.pack(side="left", padx=6)

        elif conn.protocol == "s7comm":
            ttk.Label(full_frame, text="Areas to include:").pack(anchor="w", padx=8, pady=(6, 0))
            code_row = ttk.Frame(full_frame)
            code_row.pack(fill="x", padx=8)
            for area, default_on in [("DB", True), ("I", True), ("Q", True), ("M", True)]:
                v = tk.BooleanVar(value=default_on)
                ttk.Checkbutton(code_row, text=area, variable=v).pack(side="left", padx=6)
                checkbox_vars[area] = v
            ttk.Label(
                full_frame, text="Finds the DBs first. An optimized DB cannot be read.",
                wraplength=600, foreground=themes.colour("muted"), justify="left",
            ).pack(anchor="w", padx=8, pady=(2, 0))
            max_row = ttk.Frame(full_frame)
            max_row.pack(fill="x", padx=8, pady=6)
            ttk.Label(max_row, text="Max byte per area/DB").pack(side="left")
            max_addr_entry = ttk.Entry(max_row, width=8)
            max_addr_entry.insert(0, "2000")
            max_addr_entry.pack(side="left", padx=6)

        else:  # modbus
            ttk.Label(full_frame, text="Register types to include:").pack(anchor="w", padx=8, pady=(6, 0))
            code_row = ttk.Frame(full_frame)
            code_row.pack(fill="x", padx=8)
            for rtype, default_on in [("holding", True), ("input", True)]:
                v = tk.BooleanVar(value=default_on)
                ttk.Checkbutton(code_row, text=rtype, variable=v).pack(side="left", padx=6)
                checkbox_vars[rtype] = v
            max_row = ttk.Frame(full_frame)
            max_row.pack(fill="x", padx=8, pady=6)
            ttk.Label(max_row, text="Max address per register type").pack(side="left")
            max_addr_entry = ttk.Entry(max_row, width=8)
            max_addr_entry.insert(0, "2000")
            max_addr_entry.pack(side="left", padx=6)

        if presets:
            def apply_preset(*_):
                chosen = next((p for p in presets if p.label == preset_cb.get()), None)
                if chosen is None:
                    preset_note.configure(text="")
                    return
                for key, value in chosen.single.items():
                    entry = range_entries.get(key)
                    if entry is None:
                        continue
                    if isinstance(entry, ttk.Combobox):
                        entry.set(str(value))
                    else:
                        entry.delete(0, "end")
                        entry.insert(0, str(value))
                if chosen.full:
                    for key, var in checkbox_vars.items():
                        var.set(key in chosen.full.get("include", ()))
                    if "max" in chosen.full:
                        max_addr_entry.delete(0, "end")
                        max_addr_entry.insert(0, str(chosen.full["max"]))
                preset_note.configure(text=chosen.note + ("  (fills the whole-PLC section below; press Start full PLC scan)" if chosen.full else
                                                          "  (fills the single-area fields; press Start scan)"))

            preset_cb.bind("<<ComboboxSelected>>", apply_preset)

        def start_full_scan():
            selected = [k for k, v in checkbox_vars.items() if v.get()]
            if not selected:
                messagebox.showinfo("Nothing selected", "Check at least one area/code/type first")
                return
            try:
                snapshots_n = int(snapshots_entry.get().strip())
                delay_s = float(delay_entry.get().strip())
                max_addr = int(max_addr_entry.get().strip())
            except ValueError:
                messagebox.showerror("Invalid input", "Check snapshots/delay/max address are numbers")
                return

            if conn.protocol == "mc_protocol_3e":
                options = {"device_codes": selected, "max_address": max_addr}
            elif conn.protocol == "s7comm":
                options = {"areas": selected, "max_address": max_addr, "max_db_probe": 50}
            else:
                options = {"register_types": selected, "max_address": max_addr}

            proceed = messagebox.askyesno(
                "Full PLC scan",
                f"This scans {len(selected)} area(s)/type(s) up to address/byte {max_addr} each, "
                f"x {snapshots_n} snapshots. This can take several minutes depending on how much "
                f"you selected -- it runs in the background, so you can close this window and "
                f"keep working. Check the 'Scan results' tab for progress and results.\n\nStart?",
            )
            if not proceed:
                return

            self.app.start_background_scan(
                run_full_plc_scan_job,
                (conn, conn.protocol, options, snapshots_n, delay_s, self.app.scan_out_queue),
            )
            full_status.configure(
                text="Started -- check the 'Scan results' tab. You can close this window now.",
                foreground="green",
            )

        ttk.Button(full_frame, text="Start full PLC scan (background)", command=start_full_scan).pack(
            anchor="w", padx=8, pady=6
        )
        full_status.pack(anchor="w", padx=8, pady=(0, 8))

        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(4, 10))

    def _open_opcua_browser(self, conn, node_id_entry):
        win = tk.Toplevel(self)
        win.title(f"Browse OPC UA -- {conn.interface.get('endpoint', '')}")
        win.geometry("480x420")
        win.grab_set()

        path_label = ttk.Label(win, text="Objects (root)", foreground=themes.colour("muted"))
        path_label.pack(anchor="w", padx=8, pady=(8, 0))

        listbox = tk.Listbox(win, font=("Consolas", 10))
        listbox.pack(fill="both", expand=True, padx=8, pady=8)

        state = {"current_node_id": "i=85", "path": ["Objects"], "children": []}

        def fetch_children(node_id):
            async def _fetch():
                from asyncua import Client
                async with Client(url=conn.interface["endpoint"]) as client:
                    node = client.get_node(node_id)
                    children = await node.get_children()
                    results = []
                    for child in children:
                        try:
                            name = (await child.read_browse_name()).Name
                        except Exception:
                            name = "?"
                        results.append((name, child.nodeid.to_string()))
                    return results
            return asyncio.run(_fetch())

        def refresh_list():
            listbox.delete(0, "end")
            try:
                state["children"] = fetch_children(state["current_node_id"])
            except Exception as e:
                messagebox.showerror("Browse failed", str(e))
                return
            for name, node_id in state["children"]:
                listbox.insert("end", f"{name}   [{node_id}]")
            path_label.configure(text=" / ".join(state["path"]))

        def drill_in(_event=None):
            sel = listbox.curselection()
            if not sel:
                return
            name, node_id = state["children"][sel[0]]
            state["current_node_id"] = node_id
            state["path"].append(name)
            refresh_list()

        def go_up():
            if len(state["path"]) <= 1:
                return
            state["path"].pop()
            state["current_node_id"] = "i=85"
            refresh_list()

        def select_node():
            sel = listbox.curselection()
            if not sel:
                messagebox.showinfo("Select a node", "Click a node in the list first")
                return
            name, node_id = state["children"][sel[0]]
            if node_id_entry is not None:
                node_id_entry.delete(0, "end")
                node_id_entry.insert(0, node_id)
            win.destroy()

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=8, pady=4)
        ttk.Button(btn_row, text="Up", command=go_up).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Open Selected Folder", command=drill_in).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Use Selected Node ID", command=select_node).pack(side="left", padx=2)

        listbox.bind("<Double-1>", drill_in)
        refresh_list()

    def _open_bacnet_browser(self, conn, name_entry, object_type_entry, object_instance_entry):
        win = tk.Toplevel(self)
        win.title(f"Browse BACnet -- {conn.interface.get('device_ip', '')}")
        win.geometry("560x460")
        win.grab_set()

        ttk.Label(
            win,
            text="Reads the device's own object list. Not tried on a real device yet.",
            wraplength=520, foreground=themes.colour("muted"), justify="left",
        ).pack(anchor="w", padx=8, pady=(8, 4))

        status_label = ttk.Label(win, text="", foreground=themes.colour("muted"))
        status_label.pack(anchor="w", padx=8)

        listbox = tk.Listbox(win, font=("Consolas", 10))
        listbox.pack(fill="both", expand=True, padx=8, pady=8)

        state = {"objects": []}

        def fetch_objects():
            async def _fetch():
                from drivers.bacnet_driver import make_app, read_point
                from bacpypes3.pdu import Address
                from bacpypes3.primitivedata import ObjectIdentifier

                iface = conn.interface
                app = make_app(iface["local_ip"], iface.get("device_instance", 599999), "protoprobe-browse")
                try:
                    dest = Address(f"{iface['device_ip']}:{iface.get('device_port', 47808)}")
                    dev_oid = ObjectIdentifier(("device", int(iface["remote_device_instance"])))

                    length = int(await read_point(app, dest, dev_oid, "objectList", 0))
                    results = []
                    for i in range(1, length + 1):
                        try:
                            oid = await read_point(app, dest, dev_oid, "objectList", i)
                            obj_type, obj_inst = oid[0], int(oid[1])
                            obj_type_str = obj_type if isinstance(obj_type, str) else str(obj_type)
                            try:
                                name = await read_point(app, dest, ObjectIdentifier((obj_type_str, obj_inst)), "objectName")
                            except Exception:
                                name = "?"
                            results.append((str(name), obj_type_str, obj_inst))
                        except Exception:
                            continue
                    return results
                finally:
                    app.close()

            return asyncio.run(_fetch())

        def refresh_list():
            listbox.delete(0, "end")
            status_label.configure(text="Reading device object list...")
            self.update_idletasks()
            try:
                state["objects"] = fetch_objects()
            except Exception as e:
                messagebox.showerror(
                    "Browse failed", f"{e}\n\nCheck remote_device_instance and device_ip are "
                                     f"correct in the connection's interface settings."
                )
                status_label.configure(text="Failed")
                return
            for name, obj_type, obj_inst in state["objects"]:
                listbox.insert("end", f"{name}   [{obj_type}:{obj_inst}]")
            status_label.configure(text=f"{len(state['objects'])} object(s) found")

        def select_object():
            sel = listbox.curselection()
            if not sel:
                messagebox.showinfo("Select an object", "Click an object in the list first")
                return
            name, obj_type, obj_inst = state["objects"][sel[0]]
            if name_entry is not None:
                name_entry.delete(0, "end")
                name_entry.insert(0, name if name != "?" else f"{obj_type}_{obj_inst}")
            if object_type_entry is not None:
                object_type_entry.set(obj_type) if hasattr(object_type_entry, "set") else None
            if object_instance_entry is not None:
                object_instance_entry.delete(0, "end")
                object_instance_entry.insert(0, str(obj_inst))
            win.destroy()

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=8, pady=4)
        ttk.Button(btn_row, text="Refresh", command=refresh_list).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Use Selected Object", command=select_object).pack(side="left", padx=2)

        listbox.bind("<Double-1>", lambda e: select_object())
        refresh_list()

    def start_all(self):
        if not self.app.connections:
            messagebox.showinfo("No connections", "Add at least one PLC connection first")
            return
        any_started = False
        for conn in self.app.connections.values():
            if not conn.tags or not getattr(conn, "enabled", True):
                continue
            thread = PollerThread(conn, getattr(conn, "poll_interval_s", 2.0), self.app.out_queue)
            conn.thread = thread
            thread.start()
            any_started = True

        if not any_started:
            messagebox.showinfo("No tags", "None of your connections have tags yet -- use Manage Tags first")
            return

        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.app.merge_timer_running = True
        self.app.start_merge_tick()

    def stop_all(self):
        for conn in self.app.connections.values():
            if conn.thread:
                conn.thread.stop()
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.app.merge_timer_running = False

    def save_full_config(self):
        polling_groups = []
        for conn in self.app.connections.values():
            tags = []
            for t in conn.tags:
                entry = {"name": t["name"], "mqtt_key": t["name"], "multiplier": 1.0,
                         "offset": 0.0, "deadband": 0}
                entry.update({k: v for k, v in t.items() if k != "name"})
                tags.append(entry)
            group = {
                "group_id": conn.name, "protocol": conn.protocol, "enabled": True,
                "interface": conn.interface, "poll_interval_s": 5,
            }
            if conn.protocol in ("modbus_tcp", "modbus_rtu"):
                group["devices"] = [{"unit_id": conn.interface.get("unit_id", 1), "tags": tags}]
            else:
                group["tags"] = tags
            polling_groups.append(group)

        config = {"device": {"deviceId": "AG221-Edge-01"}, "polling_groups": polling_groups}
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON files", "*.json")],
                                             initialfile="multi_plc_config.json")
        if path:
            with open(path, "w") as f:
                json.dump(config, f, indent=2)
            messagebox.showinfo("Saved", f"Config saved to:\n{path}")

    def load_full_config(self):
        path = filedialog.askopenfilename(filetypes=[("JSON files", "*.json")])
        if not path:
            return
        with open(path) as f:
            config = json.load(f)

        self.app.connections.clear()
        for group in config.get("polling_groups", []):
            conn = Connection(group["group_id"], group["protocol"], group.get("interface", {}))
            if "devices" in group:
                conn.tags = [
                    {k: v for k, v in t.items() if k not in ("mqtt_key", "multiplier", "offset", "deadband")}
                    for d in group["devices"] for t in d["tags"]
                ]
            else:
                conn.tags = [
                    {k: v for k, v in t.items() if k not in ("mqtt_key", "multiplier", "offset", "deadband")}
                    for t in group.get("tags", [])
                ]
            self.app.connections[conn.name] = conn

        self.refresh()
        self.app.refresh_dashboard()
        messagebox.showinfo("Loaded", f"Loaded {len(self.app.connections)} connection(s) from:\n{path}")


# --- Live Values ------------------------------------------------------------

def show_columns(tree, columns, wide):
    """Show only these columns. Tk does not fill the freed space by itself, so the `wide` column takes it."""
    if tuple(tree["displaycolumns"]) == tuple(columns):
        return
    tree["displaycolumns"] = columns
    spare = tree.winfo_width() - 4 - sum(tree.column(c, "width") for c in columns)
    if tree.winfo_width() > 1:                      # 1 = not on screen yet
        tree.column(wide, width=max(40, tree.column(wide, "width") + spare))


class LiveValuesScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        head = ttk.Frame(self)
        head.pack(fill="x", padx=20, pady=(20, 8))
        ttk.Label(head, text="Live values", font=(ui_style.FONT, 16)).pack(side="left")
        self.btn_stop = ttk.Button(head, text="Stop", command=lambda: self._run("stop_all"))
        self.btn_stop.pack(side="right")
        self.btn_start = ttk.Button(head, text="Start", style="Accent.TButton", command=lambda: self._run("start_all"))
        self.btn_start.pack(side="right", padx=6)

        # One line per connection: a coloured dot and what the poller reports (green = connected and every tag reads).
        self.health_frame = ttk.Frame(self)
        self.health_frame.pack(fill="x", padx=20, pady=(0, 6))

        # Which tags hold the number I can see on the HMI? Inline (no pop-up): type it, press Find, change the value on the machine, press Find again.
        self.compare = value_compare.Tracker()
        self._cmp_result = {}
        cmp_row = ttk.Frame(self)
        cmp_row.pack(fill="x", padx=20, pady=(0, 4))
        ttk.Label(cmp_row, text="Value on the HMI / machine:").pack(side="left")
        self.cmp_value = tk.StringVar()
        cmp_entry = ttk.Entry(cmp_row, textvariable=self.cmp_value, width=10)
        cmp_entry.pack(side="left", padx=(6, 10))
        cmp_entry.bind("<Return>", lambda e: self.find_value())
        ttk.Label(cmp_row, text="+/-").pack(side="left")
        self.cmp_tol = tk.StringVar(value="0.5")
        ttk.Entry(cmp_row, textvariable=self.cmp_tol, width=6).pack(side="left", padx=(4, 10))
        ttk.Button(cmp_row, text="Find tags with this value", command=self.find_value).pack(side="left")
        ttk.Button(cmp_row, text="Start over", command=self.reset_compare).pack(side="left", padx=6)
        self.cmp_note = ttk.Label(self, text="Several match? Change the value on the machine and press Find again.",
                                  foreground=themes.colour("muted"), justify="left")
        self.cmp_note.pack(fill="x", padx=20)
        self.cmp_note.bind("<Configure>", lambda e: self.cmp_note.configure(wraplength=max(300, e.width - 10)))

        self._build_output_panel()                       # packed from the bottom first, so a low window shrinks the table and not the buttons
        columns = ("output", "connection", "tag", "address", "data_type", "value", "match", "quality", "updated", "error")
        self.live_tree = ttk.Treeview(self, columns=columns, show="headings", height=6)
        for col, label, w, grow in [
                ("output", "Name in JSON", 110, True), ("connection", "Connection", 95, True), ("tag", "Tag", 120, True), ("address", "Address", 110, True),
                ("data_type", "Type", 70, False), ("value", "Value", 90, True), ("match", "Matches", 130, True), ("quality", "Quality", 60, False),
                ("updated", "Last read", 75, False), ("error", "Error", 120, True)]:
            self.live_tree.heading(col, text=label, anchor="w")
            self.live_tree.column(col, width=w, minwidth=40, anchor="w", stretch=grow)
        for colour, hex_colour in HEALTH_COLOURS.items():
            self.live_tree.tag_configure(colour, foreground=hex_colour)
        self.live_tree.tag_configure("hit", foreground=themes.colour("accent"))
        self.live_tree.pack(fill="both", expand=True, padx=20, pady=8)
        self.live_tree.bind("<Double-1>", lambda e: self.edit_selected_tag())

        self.live_tree.bind("<<TreeviewSelect>>", self.show_selected)
        self.show_selected()

    def _build_output_panel(self):
        """The bottom of the screen: the chosen row in words, the buttons for it, and the copy-and-paste output JSON (folded away until wanted)."""
        self.json_box = ttk.Frame(self)
        ids = ttk.Frame(self.json_box)
        ids.pack(fill="x", pady=(0, 4))
        self.out_ids = {}
        for key in output_json.KEYS:
            ttk.Label(ids, text=key).pack(side="left")
            var = tk.StringVar()
            var.trace_add("write", lambda *_: self.render_output())
            ttk.Entry(ids, textvariable=var, width=17).pack(side="left", padx=(4, 10))
            self.out_ids[key] = var
        ttk.Button(ids, text="Fill from wizard", command=self.fill_ids).pack(side="left")
        mode = ttk.Frame(self.json_box)
        mode.pack(fill="x", pady=(0, 4))
        self.out_mode = tk.StringVar(value="values")
        ttk.Radiobutton(mode, text="Show live values", variable=self.out_mode, value="values", command=self.render_output).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(mode, text="Show names only (template)", variable=self.out_mode, value="names", command=self.render_output).pack(side="left")
        ttk.Button(mode, text="Copy JSON", command=self.copy_output).pack(side="right")
        self.out_text = tk.Text(self.json_box, height=8, font=("Consolas", 9))
        self.app.dark_aware_texts.append(self.out_text)
        self.out_text.pack(fill="x")
        self.out_warn = ttk.Label(self.json_box, text="", foreground=themes.colour("warn"), wraplength=900, justify="left")
        self.out_warn.pack(anchor="w")

        self.out_bar = ttk.Frame(self)
        self.out_bar.pack(side="bottom", fill="x", padx=20, pady=(4, 12))
        self.btn_include = ttk.Button(self.out_bar, text="Include in output JSON", command=self.include_selected)
        self.btn_include.pack(side="left")
        self.btn_exclude = ttk.Button(self.out_bar, text="Remove from JSON", command=self.remove_selected)
        self.btn_exclude.pack(side="left", padx=6)
        self.btn_edit = ttk.Button(self.out_bar, text="Edit tag", command=self.edit_selected_tag)
        self.btn_edit.pack(side="left")
        self.btn_json = ttk.Button(self.out_bar, text="Show output JSON", command=self.toggle_json)
        self.btn_json.pack(side="right")
        self.detail = ttk.Label(self, text="", justify="left")
        self.detail.pack(side="bottom", fill="x", padx=20)
        self.detail.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(300, e.width - 10)))

    def _run(self, action):
        getattr(self.app.screens["connections"], action)()
        self.refresh()

    def toggle_json(self, show=None):
        show = not self.json_box.winfo_manager() if show is None else show
        if show:
            self.json_box.pack(side="bottom", fill="x", padx=20, pady=(0, 4), before=self.detail)
        else:
            self.json_box.pack_forget()
        self.btn_json.configure(text="Hide output JSON" if show else "Show output JSON")

    def show_selected(self, _event=None):
        chosen = self._selected_tags()
        self.btn_include.configure(state="normal" if chosen else "disabled")
        self.btn_exclude.configure(state="normal" if any(t.get("output") for _c, t in chosen) else "disabled")
        self.btn_edit.configure(state="normal" if len(chosen) == 1 else "disabled")
        text, role = "Click a row for its details. Double-click it to change how it is read; nothing is written to the PLC.", "muted"
        if len(chosen) == 1:
            conn, tag = chosen[0]
            error = (getattr(conn, "health", None) or {}).get("bad", {}).get(tag["name"])
            scale = f"raw x {tag.get('multiplier', 1.0):g} + {tag.get('offset', 0.0):g}" + (f", unit {tag['unit']}" if tag.get("unit") else "")
            text = f"{tag['name']}: {error}" if error else f"{tag['name']} at {format_address(conn.protocol, tag)}, {tag.get('data_type', '')}, {scale}"
            role = "fail" if error else "muted"
        elif chosen:
            text = f"{len(chosen)} tags selected."
        self.detail.configure(text=text, foreground=themes.colour(role))

    def find_value(self):
        try:
            target = float(self.cmp_value.get().strip().replace(",", "."))
            tol = abs(float(self.cmp_tol.get().strip().replace(",", ".")))
        except ValueError:
            messagebox.showinfo("Type a number", "Type the number you see on the HMI or the machine (for example 42.5), and a small tolerance (for example 0.5).")
            return
        items = {}
        for conn in self.app.connections.values():
            health = getattr(conn, "health", None) or {}
            bad = health.get("bad", {})
            for tag in conn.tags:
                if tag["name"] in conn.latest_values and tag["name"] not in bad:
                    items[f"{conn.name}::{tag['name']}"] = conn.latest_values[tag["name"]]
        if not items:
            messagebox.showinfo("No live values", "No tag has a value yet. Add tags, press Start All and wait for values first.")
            return
        self._cmp_result = self.compare.check(items, target, tol)
        n = len(self._cmp_result)
        seen = len(self.compare.targets)
        self.cmp_note.configure(text=(f"{n} tag(s) match {target:g} now (this is check {seen}). Change the value on the machine and press Find again: the tags that keep matching are the likely ones."
                                      if n else f"No tag matches {target:g} +/- {tol:g} (also tried x10, /10, x100, /100). Check the number, or the tag may not be added yet (Scan for Live Tags)."),
                                foreground=themes.colour("ok" if n else "warn"))
        self.refresh()

    def reset_compare(self):
        self.compare.reset()
        self._cmp_result = {}
        self.cmp_note.configure(text="Start again: type the value you see and press Find.", foreground=themes.colour("muted"))
        self.refresh()

    def _selected_tags(self):
        found = []
        for iid in self.live_tree.selection():
            if "::" not in iid:
                continue
            conn_name, tag_name = iid.split("::", 1)
            conn = self.app.connections.get(conn_name)
            tag = next((t for t in conn.tags if t["name"] == tag_name), None) if conn else None
            if tag:
                found.append((conn, tag))
        return found

    def include_selected(self, name=None):
        """Tick the selected tags. One tag asks for its name in the JSON (default: the tag name); several keep their tag names."""
        chosen = self._selected_tags()
        if not chosen:
            messagebox.showinfo("Select a row", "Select one or more rows first.")
            return
        if len(chosen) == 1:
            conn, tag = chosen[0]
            if name is None:
                name = simpledialog.askstring("Name in the output JSON", "Name to show in \"data\" (for example: machine status):",
                                              initialvalue=tag.get("output") or tag["name"], parent=self)
            if not name or not name.strip():
                return
            tag["output"] = name.strip()
        else:
            for conn, tag in chosen:
                tag["output"] = tag.get("output") or tag["name"]
        self.toggle_json(True)
        self.refresh()

    def remove_selected(self):
        for conn, tag in self._selected_tags():
            tag.pop("output", None)
        self.refresh()

    def fill_ids(self):
        screen = self.app.screens.get("commission")
        answers = screen.collect_answers() if screen else {}
        for key in output_json.KEYS:
            if answers.get(key):
                self.out_ids[key].set(answers[key])

    def render_output(self):
        if not hasattr(self, "out_text"):
            return
        fallback = self.app.screens["output"].commission_ids() if "output" in self.app.screens else {}
        ids = {k: (v.get().strip() or fallback.get(k, "")) for k, v in self.out_ids.items()}
        payload, warnings = output_json.build_output(ids, self.app.connections, self.out_mode.get())
        self.out_text.delete("1.0", "end")
        self.out_text.insert("1.0", output_json.to_text(payload))
        used = bool(payload["data"])                    # nobody asked for JSON yet: nothing to warn about
        self.out_warn.configure(text="\n".join(warnings) if used else "Select rows above and press Include in output JSON.")

    def copy_output(self):
        self.clipboard_clear()
        self.clipboard_append(self.out_text.get("1.0", "end").strip())

    def edit_selected_tag(self):
        selected = self.live_tree.selection()
        if not selected or "::" not in selected[0]:
            return None
        conn_name, tag_name = selected[0].split("::", 1)
        conn = self.app.connections.get(conn_name)
        tag = next((t for t in conn.tags if t["name"] == tag_name), None) if conn else None
        if not tag:
            return None
        if conn.protocol == "s7comm":
            def saved():
                self.app.restart_poller(conn)
                self.refresh()
                if "connections" in self.app.screens:
                    self.app.screens["connections"].refresh()
            return self.app.screens["connections"]._s7_guided_dialog(self, conn, saved, existing=tag)
        return self.edit_tag_dialog(conn, tag)

    def edit_tag_dialog(self, conn, tag):
        """Change how a tag is READ (data type, scale, offset, unit) while it is being polled. Nothing is ever written to the PLC."""
        win = tk.Toplevel(self)
        win.title(f"Edit tag -- {tag['name']}")
        win.geometry("420x300")
        ttk.Label(win, text=f"{conn.name}:  {tag['name']}   ({format_address(conn.protocol, tag)})", font=(ui_style.FONT, 10, "bold")).pack(
            anchor="w", padx=10, pady=(10, 8))
        options = ["bit"] if tag.get("data_type") == "bit" else [o for o in FIELD_OPTIONS["data_type"]["options"] if o != "bit"]
        vars_ = {"data_type": tk.StringVar(value=str(tag.get("data_type", options[0]))),
                 "multiplier": tk.StringVar(value=str(tag.get("multiplier", 1.0))),
                 "offset": tk.StringVar(value=str(tag.get("offset", 0.0))),
                 "unit": tk.StringVar(value=str(tag.get("unit", "")))}
        for row, (key, label) in enumerate((("data_type", "Data type"), ("multiplier", "Scale (x)"), ("offset", "Offset (+)"), ("unit", "Unit"))):
            frame = ttk.Frame(win)
            frame.pack(fill="x", padx=10, pady=3)
            ttk.Label(frame, text=label, width=12).pack(side="left")
            if key == "data_type":
                ttk.Combobox(frame, textvariable=vars_[key], values=options, state="readonly", width=18).pack(side="left")
            else:
                ttk.Entry(frame, textvariable=vars_[key], width=20).pack(side="left")
        ttk.Label(win, text="Shown value = raw x scale + offset. 32-bit types read 4 bytes.",
                  foreground=themes.colour("muted"), wraplength=390, justify="left").pack(anchor="w", padx=10, pady=(8, 0))

        def save():
            try:
                tag["multiplier"] = float(vars_["multiplier"].get() or 1)
                tag["offset"] = float(vars_["offset"].get() or 0)
            except ValueError:
                messagebox.showerror("Not a number", "Scale and offset must be numbers")
                return
            tag["data_type"] = vars_["data_type"].get()
            if vars_["unit"].get().strip():
                tag["unit"] = vars_["unit"].get().strip()
            else:
                tag.pop("unit", None)
            conn.latest_values.pop(tag["name"], None)
            self.app.restart_poller(conn)
            self.refresh()
            win.destroy()

        row = ttk.Frame(win)
        row.pack(fill="x", padx=10, pady=14)
        ttk.Button(row, text="Save", command=save).pack(side="right", padx=4)
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="right", padx=4)
        return win

    def refresh(self):
        if not hasattr(self, "_empty_hint"):
            self._empty_hint = help_ui.make_empty_hint(self.live_tree, "No tags yet.\nAdd tags on Connections (Manage Tags or Scan for Live Tags), then press Start All.")
        help_ui.toggle_hint(self._empty_hint, not any(c.tags for c in self.app.connections.values()))
        running = self.app.merge_timer_running
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        hidden = {"match": not self._cmp_result, "error": bool(self._cmp_result), "output": not any(t.get("output") for c in self.app.connections.values() for t in c.tags)}
        columns = tuple(c for c in self.live_tree["columns"] if not hidden.get(c))
        show_columns(self.live_tree, columns, "match" if self._cmp_result else "error")
        kept = self.live_tree.selection()            # a refresh must not drop the rows the user just selected
        existing = set(self.live_tree.get_children())
        wanted = []
        labels = []
        for conn in self.app.connections.values():
            colour, text = connection_health(conn.status, getattr(conn, "health", None), len(conn.tags))
            health = getattr(conn, "health", None) or {}
            extra = f"   polls {health['polls']}, failed reads {health['errors']}" if health.get("polls") else ""
            labels.append((f"\u25cf {conn.name}: {text}{extra}", HEALTH_COLOURS[colour]))
            wanted += [f"{conn.name}::{t['name']}" for t in conn.tags]
        if labels != getattr(self, "_health_labels", None):          # redraw the status lines only when their text changed
            for child in self.health_frame.winfo_children():
                child.destroy()
            for text, colour_hex in labels:
                ttk.Label(self.health_frame, text=text, foreground=colour_hex).pack(anchor="w")
            self._health_labels = labels
        in_place = set(wanted) == existing and len(wanted) == len(existing)          # same rows: change their cells, do not rebuild the table
        if not in_place:
            self.live_tree.delete(*self.live_tree.get_children())
        for conn in self.app.connections.values():
            health = getattr(conn, "health", None) or {}
            bad = health.get("bad", {})
            for tag_fields in conn.tags:                     # every tag, also the ones that have no value yet or cannot be read
                tag_name = tag_fields["name"]
                has_value = tag_name in conn.latest_values and tag_name not in bad
                quality = "Good" if has_value else ("Bad" if (tag_name in bad or health.get("polls")) else "--")
                hit = self._cmp_result.get(f"{conn.name}::{tag_name}")
                hit_text = f"{hit[0]}  (seen {hit[1]}x with different values)" if hit and hit[1] > 1 else (hit[0] if hit else "")
                row_iid = f"{conn.name}::{tag_name}"
                row_tags = ("hit",) if hit else (("green" if has_value else "red" if quality == "Bad" else "grey"),)
                row_values = (
                    ("\u2713 " + tag_fields["output"]) if tag_fields.get("output") else "",
                    conn.name, tag_name, format_address(conn.protocol, tag_fields), tag_fields.get("data_type", ""),
                    show_value(conn.latest_values.get(tag_name, "")) if has_value else "", hit_text, quality,
                    conn.last_updated.get(tag_name, ""), bad.get(tag_name, ""))
                if in_place:
                    if tuple(self.live_tree.item(row_iid, "values")) != tuple(str(v) for v in row_values) or tuple(self.live_tree.item(row_iid, "tags")) != row_tags:
                        self.live_tree.item(row_iid, values=row_values, tags=row_tags)
                else:
                    self.live_tree.insert("", "end", iid=row_iid, tags=row_tags, values=row_values)
        still = [i for i in kept if self.live_tree.exists(i)]
        if still:
            self.live_tree.selection_set(still)
        self.show_selected()
        self.render_output()


# --- Output (JSON template + MQTT) -------------------------------------------

class OutputScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self._build()

    def _build(self):
        canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0, background=themes.colour("bg"))
        scroll_frame = ttk.Frame(canvas)
        vsb = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(inner, width=e.width), canvas.configure(background=themes.colour("bg"))))
        scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        scrollwheel.attach(canvas)

        root = scroll_frame
        ttk.Label(root, text="Publish from this laptop", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 12))

        tmpl_frame = ttk.LabelFrame(root, text="Message (JSON)")
        tmpl_frame.pack(fill="x", padx=20, pady=6)

        row1 = ttk.Frame(tmpl_frame)
        row1.pack(fill="x", padx=4, pady=2)
        ttk.Label(row1, text="deviceId").pack(side="left")
        self.device_id_entry = ttk.Entry(row1, width=20)
        self.device_id_entry.insert(0, "AG221-Edge-01")
        self.device_id_entry.pack(side="left", padx=4)

        ttk.Label(row1, text="Send every (s)").pack(side="left", padx=(12, 0))
        self.merge_interval_entry = ttk.Entry(row1, width=8)
        self.merge_interval_entry.insert(0, "5")
        self.merge_interval_entry.pack(side="left", padx=4)

        self.group_by_conn = tk.BooleanVar(value=False)
        ttk.Checkbutton(row1, text="Group by connection", variable=self.group_by_conn).pack(side="left", padx=12)

        ttk.Label(
            tmpl_frame,
            text="Filled in when sending: every __NAME__ below. __METRICS__ = the ticked tags.",
            wraplength=1000, foreground=themes.colour("muted"), justify="left",
        ).pack(anchor="w", padx=4, pady=(4, 0))

        self.template_text = tk.Text(tmpl_frame, height=8, font=("Consolas", 9))
        self.app.dark_aware_texts.append(self.template_text)
        self.template_text.insert("1.0", DEFAULT_TEMPLATE)
        self.template_text.pack(fill="x", padx=4, pady=4)

        btns = ttk.Frame(tmpl_frame)
        btns.pack(anchor="w", padx=4, pady=(0, 6))
        ttk.Button(btns, text="Preview", command=self.preview_json_now).pack(side="left")
        ttk.Button(btns, text="Standard layout", command=self.use_commissioning_layout).pack(side="left", padx=6)

        est_frame = ttk.LabelFrame(root, text="Mobile data estimate")
        est_frame.pack(fill="x", padx=20, pady=6)
        erow = ttk.Frame(est_frame)
        erow.pack(fill="x", padx=4, pady=2)
        self.est_vpn = tk.BooleanVar(value=True)
        ttk.Checkbutton(erow, text="Include the VPN", variable=self.est_vpn).pack(side="left", padx=(0, 12))
        self.est_reconnects = self._labeled_entry(erow, "Reconnects a day", "0")
        self.est_reconnects.configure(width=5)
        self.est_margin = self._labeled_entry(erow, "Margin %", "10")
        self.est_margin.configure(width=5)
        self.est_days = self._labeled_entry(erow, "Days", "30")
        self.est_days.configure(width=5)
        ttk.Label(est_frame, text="An estimate, plus or minus 20%.", foreground=themes.colour("muted"), wraplength=1000, justify="left").pack(anchor="w", padx=4)
        ebtns = ttk.Frame(est_frame)
        ebtns.pack(anchor="w", padx=4, pady=4)
        ttk.Button(ebtns, text="Estimate", command=self.estimate_data_use).pack(side="left")
        ttk.Button(ebtns, text="Copy MB", command=lambda: self.copy_estimate("mb")).pack(side="left", padx=6)
        ttk.Button(ebtns, text="Copy report", command=lambda: self.copy_estimate("report")).pack(side="left")
        self.last_estimate = None
        self.est_text = tk.Text(est_frame, height=8, font=("Consolas", 9))
        self.app.dark_aware_texts.append(self.est_text)
        self.est_text.pack(fill="x", padx=4, pady=4)

        mqtt_frame = ttk.LabelFrame(root, text="MQTT")
        mqtt_frame.pack(fill="x", padx=20, pady=6)

        mrow1 = ttk.Frame(mqtt_frame)
        mrow1.pack(fill="x", padx=4, pady=2)
        self.mqtt_host = self._labeled_entry(mrow1, "Broker", "")
        self.mqtt_port = self._labeled_entry(mrow1, "Port", "8883")
        self.mqtt_topic = self._labeled_entry(mrow1, "Topic", "iiot/AG221-Edge-01/telemetry")

        mrow2 = ttk.Frame(mqtt_frame)
        mrow2.pack(fill="x", padx=4, pady=2)
        self.mqtt_username = self._labeled_entry(mrow2, "User (optional)", "")
        self.mqtt_password = self._labeled_entry(mrow2, "Password (optional)", "", show="*")
        self.mqtt_use_tls = tk.BooleanVar(value=True)
        ttk.Checkbutton(mrow2, text="Use TLS", variable=self.mqtt_use_tls).pack(side="left", padx=12)

        mrow3 = ttk.Frame(mqtt_frame)
        mrow3.pack(fill="x", padx=4, pady=2)
        ttk.Label(mrow3, text="Client ID (empty = random)").pack(side="left")
        self.mqtt_client_id = ttk.Entry(mrow3, width=22)
        self.mqtt_client_id.pack(side="left", padx=(4, 12))
        ttk.Label(mrow3, text="QoS").pack(side="left")
        self.mqtt_qos = ttk.Combobox(mrow3, state="readonly", width=18, values=[l for _, l in QOS_CHOICES])
        self.mqtt_qos.current(1)
        self.mqtt_qos.pack(side="left", padx=(4, 12))
        self.mqtt_retain = tk.BooleanVar(value=False)
        ttk.Checkbutton(mrow3, text="Retain", variable=self.mqtt_retain).pack(side="left", padx=6)
        self.mqtt_clean = tk.BooleanVar(value=True)
        ttk.Checkbutton(mrow3, text="Clean session", variable=self.mqtt_clean).pack(side="left", padx=6)

        mrow4 = ttk.Frame(mqtt_frame)
        mrow4.pack(fill="x", padx=4, pady=2)
        self.mqtt_keepalive = self._labeled_entry(mrow4, "Keep-alive (s)", "30")
        self.mqtt_keepalive.configure(width=6)
        ttk.Label(mrow4, text="MQTT version").pack(side="left")
        self.mqtt_version = ttk.Combobox(mrow4, state="readonly", width=12, values=[l for _, l in MQTT_VERSIONS])
        self.mqtt_version.current(0)
        self.mqtt_version.pack(side="left", padx=(4, 12))
        ttk.Label(mrow4, text="TLS version").pack(side="left")
        self.mqtt_tls = ttk.Combobox(mrow4, state="readonly", width=34, values=[l for _, l in TLS_CHOICES])
        self.mqtt_tls.current(0)
        self.mqtt_tls.pack(side="left", padx=(4, 12))
        self.mqtt_verify = tk.BooleanVar(value=True)
        ttk.Checkbutton(mqtt_frame, text="Check the broker's certificate", variable=self.mqtt_verify).pack(anchor="w", padx=8)

        ttk.Label(mqtt_frame, text="Switch the check off only for a test broker.", foreground=themes.colour("muted"), wraplength=1000, justify="left").pack(anchor="w", padx=4)
        ttk.Label(mqtt_frame, text="CA certificate").pack(anchor="w", padx=4)
        self.mqtt_ca_cert = self._file_picker_row(mqtt_frame)
        ttk.Label(mqtt_frame, text="Client certificate").pack(anchor="w", padx=4)
        self.mqtt_client_cert = self._file_picker_row(mqtt_frame)
        ttk.Label(mqtt_frame, text="Client private key").pack(anchor="w", padx=4)
        self.mqtt_client_key = self._file_picker_row(mqtt_frame)

        mctrl = ttk.Frame(mqtt_frame)
        mctrl.pack(fill="x", padx=4, pady=6)
        self.mqtt_connect_btn = ttk.Button(mctrl, text="Connect", command=self.mqtt_connect)
        self.mqtt_connect_btn.pack(side="left", padx=4)
        self.mqtt_disconnect_btn = ttk.Button(mctrl, text="Disconnect", command=self.mqtt_disconnect, state="disabled")
        self.mqtt_disconnect_btn.pack(side="left", padx=4)
        self.mqtt_publish_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(mctrl, text="Publish", variable=self.mqtt_publish_var).pack(side="left", padx=12)
        self.mqtt_status_label = ttk.Label(mctrl, text="Status: not connected", foreground=themes.colour("muted"), wraplength=480, justify="right")
        self.mqtt_status_label.pack(side="right", padx=4)

        log_frame = ttk.LabelFrame(root, text="Sent messages")
        log_frame.pack(fill="both", expand=True, padx=20, pady=6)
        log_split = ttk.Frame(log_frame)
        log_split.pack(fill="both", expand=True)

        self.log_tree = ttk.Treeview(log_split, columns=("time", "metrics", "published"), show="headings", height=8)
        self.log_tree.heading("time", text="Time")
        self.log_tree.heading("metrics", text="Metric Count")
        self.log_tree.heading("published", text="Published?")
        self.log_tree.column("time", width=120)
        self.log_tree.column("metrics", width=90)
        self.log_tree.column("published", width=80)
        self.log_tree.pack(side="left", fill="both", expand=False)
        self.log_tree.bind("<<TreeviewSelect>>", self._show_log_detail)

        self.log_detail = tk.Text(log_split, font=("Consolas", 9))
        self.app.dark_aware_texts.append(self.log_detail)
        self.log_detail.pack(side="left", fill="both", expand=True, padx=(6, 0))

    def _labeled_entry(self, parent, label, default, show=None):
        ttk.Label(parent, text=label).pack(side="left")
        e = ttk.Entry(parent, width=20, show=show)
        e.insert(0, default)
        e.pack(side="left", padx=(2, 12))
        return e

    def _file_picker_row(self, parent):
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=4, pady=2)
        entry = ttk.Entry(row, width=60)
        entry.pack(side="left", padx=(0, 4))

        def browse():
            path = filedialog.askopenfilename(filetypes=[("Certificate/Key files", "*.pem *.crt *.key"), ("All files", "*.*")])
            if path:
                entry.delete(0, "end")
                entry.insert(0, path)

        ttk.Button(row, text="Browse...", command=browse).pack(side="left")
        return entry

    def commission_ids(self):
        """deployment_id / gateway_id / machine_id as answered on the Commissioning screen (read live, nothing to save first)."""
        screen = self.app.screens.get("commission")
        answers = screen.collect_answers() if screen else {}
        return {k: answers.get(k, "") for k in output_json.KEYS}

    def use_commissioning_layout(self):
        self.template_text.delete("1.0", "end")
        self.template_text.insert("1.0", DEFAULT_TEMPLATE)
        self.preview_json_now()

    def _current_metrics(self):
        if output_json.ticked(self.app.connections):       # tags ticked on Live values / Scan results: only those, under their chosen names
            return output_json.build_output({}, self.app.connections, "values")[0]["data"]
        if self.group_by_conn.get():
            return {name: c.latest_values for name, c in self.app.connections.items() if c.latest_values}
        metrics = {}
        for c in self.app.connections.values():
            metrics.update(c.latest_values)
        return metrics

    def build_payload(self):
        try:
            template = json.loads(self.template_text.get("1.0", "end"))
        except json.JSONDecodeError as e:
            return None, f"Template is not valid JSON: {e}"
        ids = self.commission_ids()
        sentinel_values = {
            "__DEVICE_ID__": self.device_id_entry.get().strip() or "AG221-Edge-01",
            "__DEPLOYMENT_ID__": ids["deployment_id"],
            "__GATEWAY_ID__": ids["gateway_id"],
            "__MACHINE_ID__": ids["machine_id"],
            "__TIMESTAMP__": int(time.time()),
            "__METRICS__": self._current_metrics(),
        }
        return substitute_template(template, sentinel_values), None

    def estimate_data_use(self):
        """Fills the Data estimate box from the JSON this screen would send and the MQTT settings below it. Nothing is sent."""
        self.last_estimate = None
        self.est_text.delete("1.0", "end")
        payload, error = self.build_payload()
        if error:
            self.est_text.insert("1.0", error)
            return
        try:
            interval = float(self.merge_interval_entry.get().strip() or 5)
            keepalive = int(self.mqtt_keepalive.get().strip() or 30)
            reconnects = float(self.est_reconnects.get().strip() or 0)
            margin = float(self.est_margin.get().strip() or 0)
            days = int(self.est_days.get().strip() or 30)
        except ValueError:
            self.est_text.insert("1.0", "Check the numbers: interval, keep-alive, reconnects, margin and days must be numbers.")
            return
        qos = int(QOS_CHOICES[self.mqtt_qos.current()][0]) if self.mqtt_qos.current() >= 0 else 1
        tls_version = TLS_CHOICES[self.mqtt_tls.current()][0] if self.mqtt_tls.current() >= 0 else "auto"
        filled = data_estimate.fill_missing(payload)
        notes = []
        if filled != payload:
            notes.append("Some values have no reading yet: a typical number is used for them. Start All on Connections for a more exact size.")
        if not self._current_metrics():
            notes.append("The JSON holds no values: tick tags (Live values > Include in output JSON) or start reading, or the size is too small.")
        try:
            est = data_estimate.estimate(len(json.dumps(filled).encode("utf-8")), self.mqtt_topic.get().strip() or "iiot/telemetry",
                                         interval, qos=qos, keepalive_s=keepalive, tls=self.mqtt_use_tls.get(), tls_version=tls_version, vpn=self.est_vpn.get(),
                                         reconnects_per_day=reconnects, margin_pct=margin, days_in_month=days)
        except ValueError as e:
            self.est_text.insert("1.0", f"Cannot estimate: {e}")
            return
        self.last_estimate = est
        text = data_estimate.report(est)
        self.est_text.insert("1.0", ("\n".join(notes) + "\n\n" if notes else "") + text)

    def copy_estimate(self, what):
        if not self.last_estimate:
            self.estimate_data_use()
        if not self.last_estimate:
            return
        self.clipboard_clear()
        self.clipboard_append(str(data_estimate.month_mb(self.last_estimate)) if what == "mb" else data_estimate.report(self.last_estimate))

    def preview_json_now(self):
        payload, error = self.build_payload()
        self.log_detail.delete("1.0", "end")
        if error:
            self.log_detail.insert("1.0", error)
            return
        self.log_detail.insert("1.0", json.dumps(payload, indent=2))
        missing = [k for k, v in self.commission_ids().items() if not v.strip()]
        if missing and any(f"__{k.upper()}__" in self.template_text.get("1.0", "end") for k in missing):
            self.log_detail.insert("end", "\n\n(Empty because not answered on the Commissioning screen: " + ", ".join(missing) + ".)")
        if "__DEPLOYMENT_ID__" not in self.template_text.get("1.0", "end") and "__MACHINE_ID__" not in self.template_text.get("1.0", "end"):
            self.log_detail.insert("end", "\n\n(This template has no commissioning IDs: press 'Use the commissioning layout'.)")
        if not self._current_metrics():
            self.log_detail.insert("end", "\n\n(No live values yet -- Start All on Connections, wait a couple of cycles.)")

    def mqtt_connect(self):
        host = self.mqtt_host.get().strip()
        if not host:
            messagebox.showerror("Missing host", "Enter a broker host first")
            return
        try:
            port = int(self.mqtt_port.get().strip())
        except ValueError:
            messagebox.showerror("Invalid port", "Port must be a number")
            return

        self.mqtt_status_label.configure(text="Status: connecting...", foreground="orange")
        self.update_idletasks()

        try:
            keepalive = int(self.mqtt_keepalive.get().strip())
        except ValueError:
            messagebox.showerror("Invalid keep-alive", "Keep-alive must be a whole number of seconds")
            return
        pick = lambda box, choices: choices[box.current()][0] if box.current() >= 0 else choices[0][0]
        ok = self.app.mqtt.connect(
            host=host, port=port, client_id=self.mqtt_client_id.get().strip(),
            username=self.mqtt_username.get().strip(), password=self.mqtt_password.get(),
            use_tls=self.mqtt_use_tls.get(),
            ca_cert=self.mqtt_ca_cert.get().strip() or None,
            client_cert=self.mqtt_client_cert.get().strip() or None,
            client_key=self.mqtt_client_key.get().strip() or None,
            tls_version=pick(self.mqtt_tls, TLS_CHOICES), verify=self.mqtt_verify.get(),
            qos=pick(self.mqtt_qos, QOS_CHOICES), retain=self.mqtt_retain.get(), keepalive=keepalive,
            clean_session=self.mqtt_clean.get(), mqtt_version=pick(self.mqtt_version, MQTT_VERSIONS),
        )
        if ok:
            self.mqtt_status_label.configure(text="Status: connected", foreground="green")
            self.mqtt_connect_btn.configure(state="disabled")
            self.mqtt_disconnect_btn.configure(state="normal")
        else:
            self.mqtt_status_label.configure(text="Status: connect failed" + (f" -- {self.app.mqtt.last_error}" if self.app.mqtt.last_error else ""),
                                             foreground="red")

    def mqtt_disconnect(self):
        self.app.mqtt.disconnect()
        self.mqtt_status_label.configure(text="Status: not connected", foreground=themes.colour("muted"))
        self.mqtt_connect_btn.configure(state="normal")
        self.mqtt_disconnect_btn.configure(state="disabled")

    def _show_log_detail(self, _event):
        sel = self.log_tree.selection()
        if not sel:
            return
        idx = self.log_tree.index(sel[0])
        ts, payload = self.app.send_log[idx]
        self.log_detail.delete("1.0", "end")
        self.log_detail.insert("1.0", json.dumps(payload, indent=2))

    def log_send(self, ts, payload, published):
        self.app.send_log.append((ts, payload))
        self.log_tree.insert("", "end", values=(
            ts, self._count_metrics(self._current_metrics()),
            "yes" if published else ("--" if not self.mqtt_publish_var.get() else "FAILED")
        ))
        self.log_tree.yview_moveto(1)

    @staticmethod
    def _count_metrics(metrics):
        total = 0
        for v in metrics.values():
            total += len(v) if isinstance(v, dict) else 1
        return total


# --- Network Tools ------------------------------------------------------------

KNOWN_PORTS = {
    502: "Modbus TCP",
    102: "S7comm (Siemens)",
    4840: "OPC UA",
    47808: "BACnet/IP",
    21: "FTP", 22: "SSH", 23: "Telnet", 80: "HTTP", 443: "HTTPS", 3389: "RDP",
}
MC_PROTOCOL_RANGE = range(5000, 5021)  # commonly used, but user-configurable -- see note in UI


def parse_port_spec(spec: str) -> list:
    ports = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-")
            ports.update(range(int(start.strip()), int(end.strip()) + 1))
        else:
            ports.add(int(part))
    return sorted(ports)


def label_port(port: int) -> str:
    if port in KNOWN_PORTS:
        return KNOWN_PORTS[port]
    if port in MC_PROTOCOL_RANGE:
        return "Possible MC Protocol / SLMP (config-dependent port)"
    return "--"


# --- Scan Results (persistent -- survives closing the scan dialog) ---------

class ScanResultsScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.filter_vars = {}       # type_label -> BooleanVar, persists across refreshes
        self._last_distinct_types = None
        self._build()

    def _build(self):
        header = ttk.Frame(self)
        header.pack(fill="x", padx=20, pady=(20, 4))
        ttk.Label(header, text="Scan results", font=(ui_style.FONT, 16)).pack(side="left")
        self.btn_stop = ttk.Button(header, text="Stop scan", command=self.stop_scan)
        self.btn_stop.pack(side="right")
        self.btn_start = ttk.Button(header, text="Start scan...", style="Accent.TButton", command=self.start_scan)
        self.btn_start.pack(side="right", padx=6)
        self.scan_conn = ttk.Combobox(header, state="readonly", width=18)
        self.scan_conn.pack(side="right")
        self.progress_bar = ttk.Progressbar(header, length=110, maximum=1.0, mode="determinate")
        self.progress_bar.pack(side="right", padx=10)
        self.status_label = ttk.Label(self, text="", foreground=themes.colour("muted"), justify="left")
        self.status_label.pack(fill="x", padx=20)
        # the reason a scan read nothing (or only part), on its own wrapped line
        self.problem_label = ttk.Label(self, text="", foreground=themes.colour("warn"), justify="left")
        self.problem_label.pack(fill="x", padx=20)
        for label in (self.status_label, self.problem_label):
            label.bind("<Configure>", lambda e, w=label: w.configure(wraplength=max(300, e.width - 10)))

        # ONE box: words / an address, or the number seen on the HMI
        find = ttk.Frame(self)
        find.pack(fill="x", padx=20, pady=(4, 2))
        ttk.Label(find, text="Find").pack(side="left")
        self.addr_var = tk.StringVar()
        self.addr_var.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(find, textvariable=self.addr_var, width=22).pack(side="left", padx=6)
        self.find_as = ttk.Combobox(find, state="readonly", width=20, values=["as address or words", "as value on the HMI"])
        self.find_as.current(0)
        self.find_as.pack(side="left")
        self.find_as.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        self.tol_box = ttk.Frame(find)
        ttk.Label(self.tol_box, text="+/-").pack(side="left", padx=(6, 2))
        self.tolerance_var = tk.StringVar(value="0.5")
        self.tolerance_var.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(self.tol_box, textvariable=self.tolerance_var, width=6).pack(side="left")
        self.btn_clear_find = ttk.Button(find, text="Clear", command=lambda: self.addr_var.set(""))
        self.btn_clear_find.pack(side="left", padx=6)
        self.btn_add_address = ttk.Button(find, text="Add this address", command=self.add_typed_address)      # Siemens only: shown when there is one
        ttk.Label(find, text="Show").pack(side="left", padx=(10, 6))
        self.hint_filter = tk.StringVar(value="All results")
        hint_box = ttk.Combobox(find, textvariable=self.hint_filter, state="readonly", width=30,
                                values=["All results", "OEE candidates (run state, counts, settings)", "Predictive candidates (trends, usage counts)"])
        hint_box.pack(side="left")
        hint_box.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.find_note = ttk.Label(self, text="", foreground=themes.colour("muted"))
        self.find_note.pack(anchor="w", padx=20)
        self.search_target = None
        self.search_tolerance = 0.5

        self.filter_frame = ttk.Frame(self)
        self.filter_frame.pack(fill="x", padx=20, pady=(2, 2))

        columns = ("connection", "job", "type", "address", "changed", "raw", "latest", "float_guess", "hint", "match")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=6)
        for col, label, w, grow in [
                ("connection", "Connection", 90, False), ("job", "Scan", 90, False), ("type", "Type", 45, False), ("address", "Address", 90, False),
                ("changed", "Changed", 65, False), ("raw", "Raw", 105, False), ("latest", "int16", 55, False), ("float_guess", "float32 / bits on", 140, True),
                ("hint", "Suggested use (a guess)", 180, True), ("match", "Matches", 100, True)]:
            self.tree.heading(col, text=label, anchor="w", command=lambda c=col: self.sort_column(c))
            self.tree.column(col, width=w, minwidth=40, anchor="w", stretch=grow)
        self._sort_col = None
        self._sort_rev = False
        bar = ttk.Frame(self)                             # packed first from the bottom, so a short window never hides it
        bar.pack(side="bottom", fill="x", padx=20, pady=(0, 12))
        self.add_buttons = [ttk.Button(bar, text="Add selected to tag list", command=self.add_selected),
                            ttk.Button(bar, text="Add + include in output JSON", command=lambda: self.add_selected(output=True))]
        self.btn_export = ttk.Button(bar, text="Export suggestions...", command=self.export_suggestions)
        self.btn_clear = ttk.Button(bar, text="Clear all results", command=self.clear_results)
        for b in self.add_buttons + [self.btn_export]:
            b.pack(side="left", padx=(0, 6))
        self.btn_clear.pack(side="right")
        self.count_label = ttk.Label(self, text="", foreground=themes.colour("muted"))
        self.count_label.pack(side="bottom", anchor="w", padx=20, pady=(0, 4))
        self.row_detail = tk.Text(self, height=4, wrap="word", state="disabled")
        self.row_detail.pack(side="bottom", fill="x", padx=20, pady=(0, 4))
        self.tree.pack(fill="both", expand=True, padx=20, pady=(6, 4))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_row_detail())
        self._buttons()

    def start_scan(self):
        """The scan window of the chosen connection (the same one as Connections > Scan for Live Tags)."""
        connections = self.app.screens["connections"]
        name = self.scan_conn.get()
        if name in self.app.connections:
            connections.refresh()
            connections.conn_tree.selection_set(name)
        connections.open_scan_dialog()

    def _buttons(self):
        """Grey out what cannot be done now."""
        def set_(button, on):
            button.configure(state="normal" if on else "disabled")
        names = [n for n, c in self.app.connections.items() if c.protocol in ("modbus_tcp", "modbus_rtu", "s7comm", "mc_protocol_3e")]
        self.scan_conn.configure(values=names)
        if self.scan_conn.get() not in names:
            self.scan_conn.set(names[0] if names else "")
        running = self.app.scan_running
        set_(self.btn_start, names and not running)
        set_(self.btn_stop, running)
        for b in self.add_buttons:
            set_(b, self.tree.selection())
        set_(self.btn_export, getattr(self, "_shown_rows", []))
        set_(self.btn_clear, self.app.scan_results)
        set_(self.btn_clear_find, self.addr_var.get())
        siemens = any(c.protocol == "s7comm" for c in self.app.connections.values())
        if siemens and self.find_as.current() == 0:
            self.btn_add_address.pack(side="left", after=self.btn_clear_find)
        else:
            self.btn_add_address.pack_forget()
        set_(self.btn_add_address, self.addr_var.get().strip())

    def _read_find_box(self):
        """What the one search box asks for: sets search_target (a number) or returns the words to look for."""
        text, as_value = self.addr_var.get().strip(), self.find_as.current() == 1
        self.search_target = None
        if as_value:
            self.tol_box.pack(side="left", after=self.find_as)
            note = "Type the number you see on the HMI: it is tried as int16, uint16, int32, uint32 and float32."
            if text:
                try:
                    self.search_tolerance = abs(float(self.tolerance_var.get().replace(",", ".")))
                    self.search_target = float(text.replace(",", "."))
                except ValueError:
                    note = "Type a number, for example 42.5, and a tolerance, for example 0.5."
        else:
            self.tol_box.pack_forget()
            note = ("An address (I0.1, MW10, DB1.DBW60) or words that must all be in the row (yes counter)." if self.btn_add_address.winfo_manager()
                    else "An address, or words that must all be in the row, for example: yes counter")
        self.find_note.configure(text=note)
        return "" if as_value else text

    def sort_column(self, col):
        """Click a heading to sort by it (again to reverse); a refresh keeps the choice."""
        self._sort_rev = (not self._sort_rev) if self._sort_col == col else False
        self._sort_col = col
        self.refresh()

    def show_row_detail(self):
        sel = self.tree.selection()
        self._buttons()
        text = ""
        if sel:
            v = self.tree.item(sel[0], "values")
            self.count_label.configure(text=self.count_label.cget("text").rsplit("|", 1)[0] + f"|   {len(sel)} selected")
            text = (f"{v[0]}  {v[3]}  ({v[2]})\nChanged during the scan: {v[4]}.   Raw value: {v[5]}.   As int16: {v[6]}.\n"
                    f"Bits / float32 guess: {v[7]}\nSuggested use: {v[8]}\nA guess from how the value moved in a few snapshots: confirm it by running the machine.")
        self.row_detail.configure(state="normal")
        self.row_detail.delete("1.0", "end")
        self.row_detail.insert("1.0", text)
        self.row_detail.configure(state="disabled")

    def update_status(self):
        running = " (running)" if self.app.scan_running else ""
        self.status_label.configure(text=f"{self.app.scan_status_text}{running}")
        self.problem_label.configure(text=getattr(self.app, "scan_problem_text", ""))
        self.progress_bar["value"] = self.app.scan_progress if self.app.scan_running else 0.0
        self._buttons()

    def _rebuild_filters(self, distinct_types):
        for child in self.filter_frame.winfo_children():
            child.destroy()
        if not distinct_types:
            return
        ttk.Label(self.filter_frame, text="Filter by type:").pack(side="left", padx=(0, 8))
        for t in distinct_types:
            if t not in self.filter_vars:
                self.filter_vars[t] = tk.BooleanVar(value=True)
            ttk.Checkbutton(
                self.filter_frame, text=t, variable=self.filter_vars[t], command=self.refresh
            ).pack(side="left", padx=4)
        ttk.Button(self.filter_frame, text="All", command=self._select_all_filters).pack(side="left", padx=(12, 2))
        ttk.Button(self.filter_frame, text="None", command=self._select_no_filters).pack(side="left", padx=2)

    def _select_all_filters(self):
        for v in self.filter_vars.values():
            v.set(True)
        self.refresh()

    def _select_no_filters(self):
        for v in self.filter_vars.values():
            v.set(False)
        self.refresh()

    def _search_match_text(self, r):
        """Returns a description of which interpretation(s) matched the
        active search target, or None if nothing about this row matches."""
        if self.search_target is None:
            return ""
        target, tol = self.search_target, self.search_tolerance
        matches = []

        if r.get("latest") is not None and abs(r["latest"] - target) <= tol:
            matches.append(f"int16={r['latest']}")
        raw = r.get("raw_value")
        if raw is not None and abs(raw - target) <= tol:
            matches.append(f"uint16={raw}")
        for type_name, value in (r.get("candidates_32bit") or {}).items():
            if abs(value - target) <= tol:
                matches.append(f"{type_name}={value}")

        return ", ".join(matches) if matches else None

    def refresh(self):
        if not hasattr(self, "_empty_hint"):
            self._empty_hint = help_ui.make_empty_hint(self.tree, "No scan results yet.\nOn Connections press Scan for Live Tags. A scan that reads nothing shows no rows: try Read a Value first.")
        help_ui.toggle_hint(self._empty_hint, not self.app.scan_results)
        distinct_types = sorted({r.get("type_label", "?") for r in self.app.scan_results})
        if distinct_types != self._last_distinct_types:
            self._rebuild_filters(distinct_types)
            self._last_distinct_types = distinct_types

        active_types = {t for t, v in self.filter_vars.items() if v.get()}
        self._buttons()
        find = self._read_find_box()
        address = find.upper().replace(" ", "").replace("%", "")
        words = find.lower().split()

        # The table is rebuilt every time new scan results arrive. Remember what the user had selected (by name, not by position: the rows
        # move) and where the table was scrolled, and put both back, or "Add selected" finds nothing selected.
        keep_keys = {i.rsplit("::", 1)[0] for i in self.tree.selection()}
        keep_top = self.tree.yview()[0]
        reselect = []
        self.tree.delete(*self.tree.get_children())
        rows = sorted(self.app.scan_results, key=lambda r: not r["changed"])
        shown = 0
        self._shown_rows = []                       # what the table shows now: the Export button exports exactly this
        for i, r in enumerate(rows):
            type_label = r.get("type_label", "?")
            if self.filter_vars and type_label not in active_types:
                continue

            match_text = self._search_match_text(r)
            if self.search_target is not None and match_text is None:
                continue  # active search and this row doesn't match anything -- hide it
            hint = hint_for_result(r)
            wanted = {"O": "oee", "P": "predictive"}.get(self.hint_filter.get()[:1], "all")
            if not signal_hints.matches(hint, wanted):
                continue

            if words and address not in str(r["name"]).upper().replace(" ", ""):
                hay = " ".join([str(r["conn_name"]), str(r["job_label"]), type_label, str(r["name"]), "yes" if r["changed"] else "no", hint_text(hint)]).lower()
                if not all(w in hay for w in words):
                    continue
            self._shown_rows.append(r)
            iid = f"{r['conn_name']}::{r['job_label']}::{r['name']}::{i}"
            if iid.rsplit("::", 1)[0] in keep_keys:
                reselect.append(iid)
            float_guess = r.get("float32_guess")
            float_text = f"{float_guess} (with {r.get('float32_pair_with')})" if float_guess is not None else "--"
            if r.get("bit_area"):
                float_text = "bits " + bits_summary(r["tag"]["area"], r.get("bits_on", []), r.get("bits_changed", []))
            elif r["tag"].get("area") == "M" and (r.get("bits_on") or r.get("bits_changed")):
                float_text = f"{float_text}  |  bits " + bits_summary("M", r["bits_on"], r["bits_changed"])
            raw = r.get("raw_value")
            raw_text = f"{raw} (0x{raw:04X})" if raw is not None else "--"
            self.tree.insert("", "end", iid=iid, values=(
                r["conn_name"], r["job_label"], type_label, r["name"],
                "Yes" if r["changed"] else "No", raw_text, r["latest"], float_text,
                hint_text(hint), match_text or "",
            ))
            shown += 1

        columns = tuple(c for c in self.tree["columns"] if c != ("match" if self.search_target is None else "job"))
        show_columns(self.tree, columns, "hint")
        if self._sort_col:
            def key(i):
                v = str(self.tree.set(i, self._sort_col))
                try:
                    return (0, float(v.split()[0]), "")
                except (ValueError, IndexError):
                    return (1, 0.0, v.lower())
            for pos, i in enumerate(sorted(self.tree.get_children(), key=key, reverse=self._sort_rev)):
                self.tree.move(i, "", pos)
        if reselect:
            self.tree.selection_set(reselect)
        self.tree.yview_moveto(keep_top)
        total = len(self.app.scan_results)
        changed = sum(1 for r in self._shown_rows if r["changed"])
        self.count_label.configure(text=f"Showing {shown} of {total}   |   {changed} changed during the scan   |   {len(self.tree.selection())} selected")
        if self.search_target is not None:
            self.status_label.configure(
                text=f"{shown} address(es) match {self.search_target} +/- {self.search_tolerance}"
            )
            self._buttons()
        else:
            self.update_status()

    def add_typed_address(self, output=False):
        """Add the Siemens address typed in the finder as a tag, whether or not a scan found it (read only: it is only READ later)."""
        text = self.addr_var.get().strip()
        if not text:
            messagebox.showinfo("Type an address", "Type the address first, for example I0.1, M0.2 or DB1.DBW60.")
            return None
        try:
            area, width, db, byte, bit = s7_address.parse(text)
            name = s7_address.address_text(area, width, db, byte, bit)
            tag = s7_address.build_tag(name, area, width, db, byte, bit)
        except ValueError as exc:
            messagebox.showinfo("Cannot add this address", str(exc))
            return None
        sel = self.tree.selection()
        conn = self.app.connections.get(sel[0].split("::")[0]) if sel else None
        if conn is None or conn.protocol != "s7comm":
            conn = next((c for c in self.app.connections.values() if c.protocol == "s7comm"), None)
        if conn is None:
            messagebox.showinfo("No Siemens connection", "Add a Siemens S7 connection first (Connections > Add Connection, or Network tools > Devices).")
            return None
        if any(t["name"] == name for t in conn.tags):
            messagebox.showinfo("Already there", f"{name} is already a tag of {conn.name}.")
            return None
        conn.tags.append(tag)
        self.app.restart_poller(conn)
        self.app.refresh_dashboard()
        for key in ("connections", "live_values"):
            if key in self.app.screens:
                self.app.screens[key].refresh()
        messagebox.showinfo("Added", f"{name} added to {conn.name}. Its value shows on Live values once the connection is polling (press Start All).")
        return name

    def export_suggestions(self):
        """Write the suggested OEE / predictive candidates of the rows now shown to a CSV or JSON file (guesses: see the confidence column)."""
        rows = candidates.rows_from_results(
            getattr(self, "_shown_rows", []), lambda name: self.app.connections[name].protocol if name in self.app.connections else "",
            format_address, hint_for_result, signal_hints.classify_bits)
        if not rows:
            messagebox.showinfo("Nothing to export", "No row shown has a suggestion for OEE or predictive use yet.\n"
                                "Scan the machine while it runs (more snapshots give better suggestions), then try again.")
            return None
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="protoprobe-candidates.csv",
                                            filetypes=[("CSV (Excel)", "*.csv"), ("JSON", "*.json")])
        if not path:
            return None
        text = candidates.to_json(rows, APP_VERSION) if path.lower().endswith(".json") else candidates.to_csv(rows)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        messagebox.showinfo("Exported", f"{len(rows)} suggestion(s) written to:\n{path}\n\nThey are guesses from the scan: confirm each on the machine.")
        return path

    def add_selected(self, output=False, output_name=None):
        """Add the selected rows as tags. output=True also ticks them for the output JSON (Live values): one tag asks for the name."""
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select rows", "Select one or more results to add first")
            return

        rows = sorted(self.app.scan_results, key=lambda r: not r["changed"])
        by_iid = {}
        for i, r in enumerate(rows):
            iid = f"{r['conn_name']}::{r['job_label']}::{r['name']}::{i}"
            by_iid[iid] = r

        added, skipped, missing_conn = 0, 0, 0
        touched = []                                   # tags added now or already there: they get the output name
        for iid in sel:
            r = by_iid.get(iid)
            if not r:
                continue
            conn = self.app.connections.get(r["conn_name"])
            if not conn:
                missing_conn += 1
                continue
            if r.get("bit_area"):
                # I/Q rows are bits: add one bit tag per changed bit (or per bit that is on).
                pick = r["bits_changed"] or r["bits_on"]
                new_tags = []
                for byte, bit in pick:
                    nm = f"{r['tag']['area']}{byte}.{bit}"
                    new_tags.append({"name": nm, "area": r["tag"]["area"], "db_number": r["tag"].get("db_number", 1),
                                     "start_byte": byte, "bit_offset": bit, "data_type": "bit",
                                     "multiplier": 1.0, "offset": 0.0, "mqtt_key": nm})
                if not new_tags:
                    skipped += 1
                for tag in new_tags:
                    old = next((t for t in conn.tags if t["name"] == tag["name"]), None)
                    if old is not None:
                        skipped += 1
                        touched.append(old)
                    else:
                        conn.tags.append(tag)
                        added += 1
                        touched.append(tag)
                continue
            tag = dict(r["tag"])
            old = next((t for t in conn.tags if t["name"] == tag["name"]), None)
            if old is not None:
                skipped += 1
                touched.append(old)
                continue
            conn.tags.append(tag)
            added += 1
            touched.append(tag)

        if output and touched:
            if len(touched) == 1 and output_name is None:
                output_name = simpledialog.askstring("Name in the output JSON", "Name to show in \"data\" (for example: machine status):",
                                                     initialvalue=touched[0].get("output") or touched[0]["name"], parent=self)
            for tag in touched:
                name = (output_name or "").strip() if len(touched) == 1 else ""
                tag["output"] = name or tag.get("output") or tag["name"]
            if "live_values" in self.app.screens:
                self.app.screens["live_values"].refresh()

        self.app.refresh_dashboard()
        if "connections" in self.app.screens:
            self.app.screens["connections"].refresh()
        messagebox.showinfo(
            "Added", f"Added {added} tag(s), skipped {skipped} (already existed), "
                     f"{missing_conn} referenced a connection that no longer exists.\n"
                     f"Check data types in Manage Tags -- the scan assumes int16 for words (I/Q rows are added as single bit tags)."
        )

    def clear_results(self):
        if not self.app.scan_results:
            return
        if messagebox.askyesno("Clear results", "Remove all scan results from this list?"):
            self.app.scan_results.clear()
            self.refresh()

    def stop_scan(self):
        if not self.app.scan_running:
            messagebox.showinfo("No scan running", "There's no scan currently in progress")
            return
        self.app.stop_background_scan()


class NetworkToolsScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self._port_queue = queue.Queue()
        self._port_scanning = False
        self._build()

    def _build(self):
        ttk.Label(self, text="Network tools", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(12, 0))
        ttk.Label(
            self, text="Find the devices, then look at one device's ports.",
            foreground=themes.colour("muted"), wraplength=900,
        ).pack(anchor="w", padx=20, pady=(0, 6))
        bar = ttk.LabelFrame(self, text="Troubleshoot a PLC connection")
        bar.pack(fill="x", padx=20, pady=(0, 8))
        ttk.Label(bar, text="Connection").pack(side="left", padx=(10, 4), pady=6)
        self.connection_box = ttk.Combobox(bar, state="readonly", width=26, postcommand=self.load_connections)
        self.connection_box.pack(side="left", padx=(0, 12), pady=6)
        for text, tool in (("Connection doctor", "open_doctor"), ("Capture traffic", "open_capture"), ("Connection states", "open_netstat")):
            ttk.Button(bar, text=text, command=lambda t=tool: self.open_tool(t)).pack(side="left", padx=2, pady=6)
        self.bind("<Map>", lambda _e: self.load_connections())
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self.scanner = self._build_scanner()
        self.tabs.add(self.scanner, text="Devices")

        port_frame = ttk.Frame(self.tabs)
        self.tabs.add(port_frame, text="Ports of one device")
        self.port_tab = port_frame

        prow = ttk.Frame(port_frame)
        prow.pack(fill="x", padx=8, pady=6)
        ttk.Label(prow, text="Target IP").pack(side="left")
        self.port_ip_entry = ttk.Entry(prow, width=16)
        self.port_ip_entry.pack(side="left", padx=(4, 12))
        ttk.Label(prow, text="Ports").pack(side="left")
        self.ports_entry = ttk.Entry(prow, width=40)
        self.ports_entry.insert(0, "502,102,4840,47808,5000-5020")
        self.ports_entry.pack(side="left", padx=(4, 12))
        self.port_scan_btn = ttk.Button(prow, text="Scan ports", command=self.start_port_scan)
        self.port_scan_btn.pack(side="left", padx=4)

        self.port_tree = ttk.Treeview(port_frame, columns=("port", "status", "likely"), show="headings", height=8)
        self.port_tree.heading("port", text="Port")
        self.port_tree.heading("status", text="Status")
        self.port_tree.heading("likely", text="Likely protocol")
        self.port_tree.column("port", width=100, anchor="center")
        self.port_tree.column("status", width=100, anchor="center")
        self.port_tree.column("likely", width=320, anchor="w")
        self.port_tree.pack(fill="both", expand=True, padx=8, pady=8)

    def load_connections(self):
        """The saved connections; the one selected on the Connections screen is offered first."""
        names = list(self.app.connections)
        self.connection_box.configure(values=names)
        if self.connection_box.get() not in names:
            selected = self.app.screens["connections"]._conn_selection()
            self.connection_box.set(selected[0] if selected else names[0] if names else "")

    def open_tool(self, tool):
        """Run a troubleshooting tool on the chosen connection."""
        self.load_connections()
        screen = self.app.screens["connections"]
        name = self.connection_box.get()
        if name and screen.conn_tree.exists(name):
            screen.conn_tree.selection_set(name)
        return getattr(screen, tool)()

    def start_ip_scan(self):
        if self._ip_scanning:
            return
        try:
            base = self.ip_base_entry.get().strip()
            start = int(self.ip_start_entry.get().strip())
            end = int(self.ip_end_entry.get().strip())
        except ValueError:
            messagebox.showerror("Invalid input", "Start/End must be numbers")
            return
        if not (0 <= start <= 255 and 0 <= end <= 255 and start <= end):
            messagebox.showerror("Invalid range", "Start/End must be 0-255, Start <= End")
            return

        self.ip_tree.delete(*self.ip_tree.get_children())
        self._ip_scanning = True
        self._ip_done = 0
        self._ip_found = 0
        self._arp_extra = 0
        self.ip_scan_btn.configure(state="disabled")
        total = end - start + 1
        self.ip_progress_label.configure(text=f"Scanning 0/{total}...")

        thread = threading.Thread(target=self._run_ip_scan, args=(base, start, end), daemon=True)
        thread.start()
        self._pump_ip_queue(total)

    def _run_ip_scan(self, base, start, end):
        import concurrent.futures

        def ping_host(host_num):
            ip = f"{base}.{host_num}"
            return ip, ping_once(ip)

        pinged = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
            futures = [pool.submit(ping_host, n) for n in range(start, end + 1)]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                pinged[result[0]] = result[1]
                self._ip_queue.put(result)
        # The pings filled this PC's ARP table: read it (hidden, read-only) and hand it over with the ping results.
        self._ip_queue.put({"arp": arpscan.read_arp_table(hidden_kwargs=hidden_subprocess_kwargs()), "pinged": pinged, "prefix": f"{base}."})
        self._ip_queue.put(None)  # sentinel: scan complete

    def _pump_ip_queue(self, total):
        try:
            while True:
                item = self._ip_queue.get_nowait()
                if item is None:
                    self._ip_scanning = False
                    self.ip_scan_btn.configure(state="normal")
                    extra = getattr(self, "_arp_extra", 0)
                    self.ip_progress_label.configure(text=f"Done -- {total} addresses checked, {self._ip_found} answered ping" + (f", {extra} more found by ARP" if extra else ""))
                    return
                if isinstance(item, dict):
                    self._show_arp(item)
                    continue
                ip, reachable = item
                self._ip_done += 1
                if reachable:
                    self._ip_found += 1
                    self.ip_tree.insert("", "end", values=(ip, "Answers ping", "", "", ""))
        except queue.Empty:
            pass
        if self._ip_scanning:
            self.ip_progress_label.configure(text=f"Scanning {self._ip_done}/{total}... {self._ip_found} reachable so far")
            self.after(150, lambda: self._pump_ip_queue(total))

    def _oui(self):
        """The IEEE vendor list, loaded once from the first oui.csv found (next to the workspace, then next to the program); {} when there is none."""
        if not hasattr(self, "_oui_table"):
            self._oui_table = {}
            for path in arpscan.default_oui_paths(os.path.dirname(workspace.default_path())):
                if os.path.exists(path):
                    self._oui_table = arpscan.load_oui(path)
                    break
        return self._oui_table

    def _show_arp(self, item):
        """Replace the ping-only rows with the joined table: ping answers + ARP table + vendor."""
        oui = self._oui()
        rows = arpscan.merge(item["pinged"], item["arp"], oui, item["prefix"])
        self.ip_tree.delete(*self.ip_tree.get_children())
        for r in rows:
            self.ip_tree.insert("", "end", values=(r["ip"], r["status"], r["mac"], r["vendor"], r["hint"]))
        self._arp_extra = sum(1 for r in rows if r["status"].startswith("ARP only"))
        if not arpscan.oui_is_full(oui):
            self.ip_note.configure(text="Only a few vendor names are built in. Network tools > Devices > Get vendor names downloads the full IEEE list (or put "
                                   f"oui.csv in {os.path.dirname(workspace.default_path())} ).")

    def show_ports(self, ip):
        self.port_ip_entry.delete(0, "end")
        self.port_ip_entry.insert(0, ip)
        self.tabs.select(self.port_tab)
        self.start_port_scan()

    def _build_scanner(self):
        import socket as socket_mod
        hidden = hidden_subprocess_kwargs()

        def tcp_open(ip, port):
            sock = socket_mod.socket(socket_mod.AF_INET, socket_mod.SOCK_STREAM)
            sock.settimeout(0.5)
            try:
                return sock.connect_ex((ip, port)) == 0
            except OSError:
                return False
            finally:
                sock.close()

        ws_dir = os.path.dirname(workspace.default_path())

        def load_vendors():
            for path in arpscan.default_oui_paths(ws_dir):
                if os.path.exists(path):
                    return arpscan.load_oui(path)
            return {}

        def resolve(ip):
            try:
                return socket_mod.gethostbyaddr(ip)[0]
            except OSError:
                return ""

        def web_title(ip, port):
            """The <title> of a device's start page (one GET, no redirects followed, first 8 KB). '' when there is none."""
            import http.client
            import re as _re
            import ssl as _ssl
            try:
                conn = (http.client.HTTPSConnection(ip, port, timeout=2, context=_ssl._create_unverified_context()) if port in (443, 8443)
                        else http.client.HTTPConnection(ip, port, timeout=2))
                conn.request("GET", "/", headers={"User-Agent": "ProtoProbe", "Connection": "close"})
                body = conn.getresponse().read(8192).decode("utf-8", "replace")
                conn.close()
            except Exception:
                return ""
            m = _re.search(r"<title[^>]*>(.*?)</title>", body, _re.I | _re.S)
            return " ".join(m.group(1).split())[:80] if m else ""

        def scan_fn(targets, progress, stop, pause, options):
            return find_plc.scan("", 0, 0, ping_once, tcp_open, lambda: arpscan.read_arp_table(hidden_kwargs=hidden), load_vendors(), progress=progress,
                                 stop=stop, resolve=resolve, options=options, web_title=web_title, targets=targets, pause=pause)

        def get_vendors():
            return arpscan.download_oui(os.path.join(ws_dir, "oui.csv"))
        return find_plc_ui.ScannerPanel(self.tabs, self.app, lambda: netcheck.named_adapters(hidden_kwargs=hidden), scan_fn,
                                        lambda ip, s: self.app.screens["connections"].add_found_connection(ip, s), vendor_fn=get_vendors, ports_fn=self.show_ports)

    def start_port_scan(self):
        if self._port_scanning:
            return
        ip = self.port_ip_entry.get().strip()
        if not ip:
            messagebox.showerror("Missing IP", "Enter a target IP first")
            return
        try:
            ports = parse_port_spec(self.ports_entry.get().strip())
        except ValueError:
            messagebox.showerror("Invalid ports", "Use comma-separated ports or ranges, e.g. 502,4840,5000-5020")
            return
        if not ports:
            messagebox.showerror("No ports", "Enter at least one port")
            return

        self.port_tree.delete(*self.port_tree.get_children())
        self._port_scanning = True
        self.port_scan_btn.configure(state="disabled")

        thread = threading.Thread(target=self._run_port_scan, args=(ip, ports), daemon=True)
        thread.start()
        self._pump_port_queue()

    def _run_port_scan(self, ip, ports):
        import socket as socket_mod
        import concurrent.futures

        def check_port(port):
            sock = socket_mod.socket(socket_mod.AF_INET, socket_mod.SOCK_STREAM)
            sock.settimeout(0.6)
            try:
                result = sock.connect_ex((ip, port))
                open_ = (result == 0)
            except Exception:
                open_ = False
            finally:
                sock.close()
            return port, open_

        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
            futures = [pool.submit(check_port, p) for p in ports]
            for future in concurrent.futures.as_completed(futures):
                self._port_queue.put(future.result())
        self._port_queue.put(None)

    def _pump_port_queue(self):
        try:
            while True:
                item = self._port_queue.get_nowait()
                if item is None:
                    self._port_scanning = False
                    self.port_scan_btn.configure(state="normal")
                    return
                port, open_ = item
                if open_:
                    self.port_tree.insert("", "end", values=(port, "Open", label_port(port)))
        except queue.Empty:
            pass
        if self._port_scanning:
            self.after(150, self._pump_port_queue)


# --- placeholder screens -----------------------------------------------------

class PlaceholderScreen(ttk.Frame):
    def __init__(self, parent, title, note):
        super().__init__(parent)
        ttk.Label(self, text=title, font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 4))
        ttk.Label(self, text=note, foreground=themes.colour("muted"), wraplength=760, justify="left").pack(
            anchor="w", padx=20, pady=(0, 12)
        )


# --- Settings ------------------------------------------------------------------

class EvidenceScreen(ttk.Frame):
    """The evidence file for the dashboard's AI review (Commissioning page > AI review): the questionnaire answers and the candidate tags from the scan, with
    every name, address, IP, e-mail and ID taken out (evidence.py). A person reads the exact text, ticks that it is clean, and only then can it be saved.
    The map from the aliases (T001...) back to real addresses is shown here and stays on this computer."""
    RAW_POINTS = 60

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.payload = None
        self.alias_map = {}
        ttk.Label(self, text="Evidence for the AI review", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 2))
        ttk.Label(self, foreground=themes.colour("muted"), wraplength=1000, justify="left",
                  text="Makes the file for the dashboard's AI review, without names, IPs, e-mails and IDs. Read it before you save it.").pack(anchor="w", padx=20)
        top = ttk.Frame(self)
        top.pack(fill="x", padx=20, pady=8)
        self.missing_label = ttk.Label(top, text="", foreground=themes.colour("warn"), wraplength=640, justify="left")
        self.missing_label.pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="Open Commissioning questions", command=lambda: self.app.show_screen("commission")).pack(side="right")
        names = ttk.Frame(self)
        names.pack(fill="x", padx=20)
        ttk.Label(names, text="Also remove these words (comma between them):").pack(side="left")
        self.extra_names = ttk.Entry(names, width=44)
        self.extra_names.pack(side="left", padx=6)
        self.include_raw = tk.BooleanVar(value=True)
        ttk.Checkbutton(self, text=f"Include a short raw excerpt of each tag (up to {self.RAW_POINTS} numbers, no names) so the dashboard can check what is claimed about it",
                        variable=self.include_raw).pack(anchor="w", padx=20, pady=(6, 0))
        cols = ("alias", "address", "type", "role", "use", "snapshots")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=6)
        for col, label, w in (("alias", "Alias (sent)", 90), ("address", "Address (stays here)", 160), ("type", "Type", 70), ("role", "Role guess", 110),
                              ("use", "OEE / predictive guess", 300), ("snapshots", "Snapshots", 80)):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=w, anchor="w", stretch=False)
        self.tree.pack(fill="x", padx=20, pady=6)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=20)
        ttk.Button(bar, text="Build / refresh preview", command=self.refresh).pack(side="left")
        self.approved = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="I read the preview: nothing in it identifies the client, the site or the machine", variable=self.approved,
                        command=self._sync_buttons).pack(side="left", padx=14)
        self.save_btn = ttk.Button(bar, text="Save evidence file...", command=self.save, state="disabled")
        self.save_btn.pack(side="right")
        self.copy_btn = ttk.Button(bar, text="Copy", command=self.copy, state="disabled")
        self.copy_btn.pack(side="right", padx=6)
        self.status = ttk.Label(self, text="", foreground=themes.colour("muted"), wraplength=1000, justify="left")
        self.status.pack(anchor="w", padx=20, pady=(4, 0))
        self.text = tk.Text(self, font=("Consolas", 9), height=18)
        self.app.dark_aware_texts.append(self.text)
        self.text.pack(fill="both", expand=True, padx=20, pady=(4, 12))

    # ---- what goes in --------------------------------------------------------------------
    def _answers(self):
        screen = self.app.screens.get("commission")
        return screen.collect_answers() if screen else {}

    def _hidden_names(self, answers):
        words = [answers.get(k, "") for k in ("client", "machine_name", "machine_id", "gateway_id", "deployment_id")]
        words += [w.strip() for w in self.extra_names.get().split(",")]
        for conn in self.app.connections.values():          # connection names often carry the site or machine name
            words.append(conn.name)
        # A client name like "Acme Mills" also appears as "Acme" alone: the single words of the client and connection names (4+ letters) go too.
        # The machine's own name is not split, so facts like "press" stay in the machine description.
        parts = re.findall(r"[A-Za-z0-9]+", " ".join([answers.get("client", "")] + [c.name for c in self.app.connections.values()]))
        words += [w for w in parts if len(w) >= 4 and not w.isdigit()]
        return [w for w in words if w and len(w.strip()) >= 2]

    def _rows(self):
        return candidates.rows_from_results(
            self.app.scan_results, lambda name: self.app.connections[name].protocol if name in self.app.connections else "",
            format_address, hint_for_result, signal_hints.classify_bits)

    def _docs(self):
        """Names and comments from an imported Excel / PDF list, by address (stored by the Import dialog)."""
        return {_norm_address(k): v for k, v in getattr(self.app, "evidence_docs", {}).items()}

    def refresh(self):
        answers = self._answers()
        rows = self._rows()
        docs = self._docs()
        by_row_docs = {r["address"]: docs.get(_norm_address(r["address"])) for r in rows}
        self.payload, self.alias_map = evidence.build(answers, rows, docs={k: v for k, v in by_row_docs.items() if v}, hide_names=self._hidden_names(answers),
                                                      app_version=APP_VERSION, raw_points=self.RAW_POINTS if self.include_raw.get() else 0)
        self.tree.delete(*self.tree.get_children())
        for row, tag in zip(rows, self.payload["tags"]):
            use = " / ".join(x for x in (row["oee_use"], row["predictive_use"]) if x)
            self.tree.insert("", "end", values=(tag["alias"], f"{row['connection']}: {row['address']}", row["data_type"], row["role"], use, row["snapshots"]))
        missing = evidence.missing_for_analysis(answers)
        self.missing_label.configure(text=("Still unanswered (the review will ask for them): " + "; ".join(m["question"] for m in missing[:4]) +
                                           (f" and {len(missing) - 4} more" if len(missing) > 4 else "")) if missing else "All the questions the review needs are answered.")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", evidence.preview(self.payload))
        self.approved.set(False)
        self._sync_buttons()
        if rows:
            self.status.configure(text=f"{len(rows)} candidate tag(s). Read the whole text below, then tick the box.", foreground=themes.colour("muted"))
        else:
            self.status.configure(text="No candidate tag yet: scan the machine while it runs (Scan results), then press the button again. The file would hold only the answers.",
                                  foreground=themes.colour("warn"))

    def _sync_buttons(self):
        ok = bool(self.payload) and self.approved.get()
        self.save_btn.configure(state="normal" if ok else "disabled")
        self.copy_btn.configure(state="normal" if ok else "disabled")

    # ---- what comes out ------------------------------------------------------------------
    def current_text(self):
        """What is saved: the preview exactly as shown (so what the person read is what leaves)."""
        return self.text.get("1.0", "end").strip() + "\n"

    def save(self, path=None):
        if not (self.payload and self.approved.get()):
            return None
        text = self.current_text()
        problems = evidence.leaks(text, self._hidden_names(self._answers()))
        if problems:
            messagebox.showerror("Not saved", "The text still has something that should be removed:\n- " + "\n- ".join(problems[:6]))
            return None
        try:
            json.loads(text)
        except ValueError as exc:
            messagebox.showerror("Not valid JSON", f"The text was edited and is no longer valid JSON:\n{exc}")
            return None
        path = path or filedialog.asksaveasfilename(defaultextension=".json", initialfile="protoprobe-evidence.json", filetypes=[("Evidence file", "*.json")])
        if not path:
            return None
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        self.status.configure(text=f"Saved: {path}. Upload it on the dashboard (Commissioning page > AI review). The map from T001... back to addresses is the table above: it stays on this computer.",
                              foreground="#27ae60")
        return path

    def copy(self):
        if self.payload and self.approved.get():
            self.clipboard_clear()
            self.clipboard_append(self.current_text())


def _norm_address(text):
    """One spelling for the same place: %MW22, MW22 and M22 are the same address; DB1.DBW4 and DB1.4 too (width letters dropped)."""
    t = str(text).replace("%", "").replace(" ", "").upper()
    m = re.match(r"^([IQM])[BWD]?(\d+)(\.\d)?$", t)
    if m:
        return m.group(1) + m.group(2) + (m.group(3) or "")
    m = re.match(r"^DB(\d+)\.DB[XBWD](\d+)(\.\d)?$", t)
    if m:
        return f"DB{m.group(1)}.{m.group(2)}" + (m.group(3) or "")
    return t


class SettingsScreen(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        ttk.Label(self, text="Settings", font=(ui_style.FONT, 16)).pack(anchor="w", padx=20, pady=(20, 4))

        theme_frame = ttk.LabelFrame(self, text="Appearance")
        theme_frame.pack(fill="x", padx=20, pady=6)
        ttk.Label(theme_frame, text="Colour scheme", foreground=themes.colour("muted")).pack(anchor="w", padx=8, pady=(8, 2))
        self._scheme_choices = themes.available(SV_TTK_AVAILABLE)
        self.scheme_var = tk.StringVar(value=dict(self._scheme_choices).get(self.app.palette_key, ""))
        self.scheme_box = ttk.Combobox(theme_frame, state="readonly", width=46, textvariable=self.scheme_var, values=[label for _, label in self._scheme_choices])
        self.scheme_box.pack(anchor="w", padx=8)
        self.scheme_box.bind("<<ComboboxSelected>>", lambda e: self._on_scheme_change())
        self.swatch_row = ttk.Frame(theme_frame)
        self.swatch_row.pack(anchor="w", padx=8, pady=(8, 2))
        self.swatches = {}
        for role, text in (("bg", "Background"), ("panel", "Panel"), ("fg", "Text"), ("accent", "Accent"), ("ok", "OK"), ("warn", "Check"), ("fail", "Fail")):
            cell = ttk.Frame(self.swatch_row)
            cell.pack(side="left", padx=(0, 10))
            chip = tk.Frame(cell, width=34, height=18, highlightthickness=1, highlightbackground=themes.colour("border"))
            chip.pack()
            ttk.Label(cell, text=text, font=(ui_style.FONT, 8), foreground=themes.colour("muted")).pack()
            self.swatches[role] = chip
        self.scheme_note = ttk.Label(theme_frame, text="", foreground=themes.colour("muted"), wraplength=700, justify="left")
        self.scheme_note.pack(anchor="w", padx=8, pady=(2, 8))
        ttk.Button(theme_frame, text="Back to the default scheme", command=lambda: self._choose_scheme(themes.DEFAULT_KEY)).pack(anchor="w", padx=8, pady=(0, 8))
        self.apply_palette()
        if not SV_TTK_AVAILABLE:
            ttk.Label(theme_frame, text="The Modern (Windows 11 style) schemes need the sv-ttk package: pip install sv-ttk, then restart.",
                      foreground=themes.colour("muted"), wraplength=700, justify="left").pack(anchor="w", padx=8, pady=(0, 8))

        look = ttk.LabelFrame(self, text="Window and text")
        look.pack(fill="x", padx=20, pady=6)
        ttk.Label(look, text="Window transparency (100% = solid)", foreground=themes.colour("muted")).pack(anchor="w", padx=8, pady=(8, 2))
        row = ttk.Frame(look)
        row.pack(anchor="w", padx=8)
        self.opacity_var = tk.IntVar(value=int(round(getattr(self.app, "opacity", 1.0) * 100)))
        self.opacity_label = ttk.Label(row, text="", width=6)
        ttk.Scale(row, from_=int(appearance.MIN_OPACITY * 100), to=100, orient="horizontal", length=260, variable=self.opacity_var,
                  command=lambda v: self._on_opacity(float(v))).pack(side="left")
        self.opacity_label.pack(side="left", padx=8)
        self._on_opacity(self.opacity_var.get(), persist=False)
        ttk.Label(look, text="Typeface", foreground=themes.colour("muted")).pack(anchor="w", padx=8, pady=(10, 2))
        self.font_var = tk.StringVar(value=ui_style.FONT)
        self.font_box = ttk.Combobox(look, state="readonly", width=30, textvariable=self.font_var, values=appearance.installed_fonts(self) or [ui_style.FONT])
        self.font_box.pack(anchor="w", padx=8)
        self.font_box.bind("<<ComboboxSelected>>", lambda e: self.app.set_font(self.font_var.get()))
        ttk.Label(look, text="Some headings change after a restart.", foreground=themes.colour("muted"), wraplength=700, justify="left").pack(anchor="w", padx=8, pady=(6, 8))

        about_frame = ttk.LabelFrame(self, text="About")
        about_frame.pack(fill="x", padx=20, pady=6)
        ttk.Label(about_frame, text=f"{APP_NAME} v{APP_VERSION}", font=(ui_style.FONT, 11)).pack(
            anchor="w", padx=8, pady=(8, 0)
        )
        ttk.Label(about_frame, text=APP_TAGLINE, foreground=themes.colour("muted"), wraplength=700).pack(
            anchor="w", padx=8, pady=(0, 8)
        )

    def _on_opacity(self, value, persist=True):
        pct = int(round(value))
        self.opacity_label.configure(text=f"{pct}%")
        self.app.set_opacity(pct / 100.0, persist=persist)

    def apply_palette(self):
        """Refresh the swatches and the note to the scheme that is active now (called by the app after every change)."""
        p = themes.get()
        for role, chip in self.swatches.items():
            chip.configure(background=p[role], highlightbackground=p["border"])
        self.scheme_var.set(dict(self._scheme_choices).get(self.app.palette_key, ""))
        self.scheme_note.configure(text="Applies at once and is remembered. " + (
            "The high contrast scheme uses the strongest text and border contrast." if self.app.palette_key == "high_contrast" else
            "State is also written in words (OK, Check, Fail), never by colour alone."))

    def _on_scheme_change(self):
        labels = {label: key for key, label in self._scheme_choices}
        key = labels.get(self.scheme_var.get())
        if key:
            self._choose_scheme(key)

    def _choose_scheme(self, key):
        self.app.apply_palette(key, persist=True)


# --- App shell -----------------------------------------------------------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("1080x780")
        self.minsize(980, 620)
        self.palette_key = themes.DEFAULT_KEY
        self.opacity = 1.0
        themes.apply(self, self.palette_key, sv_ttk if SV_TTK_AVAILABLE else None)       # before any widget exists, so plain Tk widgets pick the colours up
        self.prefs_path = None                  # set by enable_workspace: a plain App() in a test never reads or writes a profile
        self.history = self.history_sender = self._history_lines = None       # the usage history (usage_log.py); also only with a workspace
        self.closing_for_update = False
        self._tour_window = None
        self._help_window = None
        self.current_screen = "dashboard"
        self.is_admin = capture.is_admin()
        root_log = logging.getLogger()
        if RING not in root_log.handlers:
            root_log.addHandler(RING)
        logging.getLogger("protoprobe").setLevel(logging.INFO)
        logging.getLogger("protoprobe").info("ProtoProbe %s started", APP_VERSION)

        self.oee_config = {}
        self.oee_runtime = {
            "run_seconds": 0.0,
            "last_check_ts": None,
            "first_total_count": None,
            "last_total_count": None,
            "first_reject_count": None,
            "last_reject_count": None,
            "last_run_status": None,
        }
        self.connections = {}
        self.connector, self.connector_flow = None, ""      # the AI button, made when first opened; the gateway flow its questions are about
        self.last_capture = None            # (packets, this PC's IP, the PLC's IP or None) of the last capture, for Report a problem
        self.out_queue = queue.Queue()
        self.send_log = []
        self.merge_timer_running = False
        self.mqtt = MQTTPublisher()
        self.screens = {}
        self.output_screen = None
        self._logo_images = {}
        self.dark_aware_texts = []
        self.current_theme = "dark"

        self.scan_results = []
        self.scan_out_queue = queue.Queue()
        self.scan_status_text = "Idle -- no scan running"
        self.scan_running = False
        self.scan_progress = 0.0            # 0..1 of the job being read (all its snapshots)
        self.scan_stop_event = threading.Event()
        self._scan_problem, self._scan_new_rows, self.scan_problem_text = None, 0, ""     # why a scan read nothing (see _scan_finished_text)

        self._set_window_icon()
        self._build_menu()
        self._build_shell()
        self.apply_palette(self.palette_key)
        self.show_screen("dashboard")
        self.after(150, self._poll_queue)
        self.after(200, self._scan_pump)
        self.after(1000, self._status_tick)
        self.bind("<F1>", lambda e: self.show_help(self.current_screen))
        self.bind("<Control-h>", lambda e: self.show_help())

    def start_background_scan(self, target_fn, args):
        """Launches a scan job (single-area or full-PLC) on a daemon
        thread. Safe to call while another scan is already running --
        results from both just interleave in scan_out_queue/scan_results,
        distinguished by connection name and job label."""
        self.scan_stop_event.clear()
        self.scan_running = True
        self.scan_status_text = "Starting..."
        self._scan_problem, self._scan_new_rows, self.scan_problem_text = None, 0, ""
        threading.Thread(target=target_fn, args=args + (self.scan_stop_event,), daemon=True).start()

    def stop_background_scan(self):
        self.scan_stop_event.set()
        self.scan_status_text = "Stopping..."

    def _scan_finished_text(self):
        """(status, details) when a scan job ends. A scan that read NOTHING must not just say Done: the owner's first field scan showed 'Done' and an
        empty table while every read had timed out."""
        problem = self._scan_problem
        if self._scan_new_rows == 0:
            details = ("No address could be read, so there is nothing to show. " + (f"What the scan reported: {problem} " if problem else "") +
                       "Next: Connections > Read a Value on one address to see the PLC's own reason, or Connection doctor / Capture traffic. "
                       "Press F1 for the troubleshooting list.")
            return "Done -- nothing could be read", details
        if problem:
            return "Done -- some reads failed", f"What the scan reported: {problem}"
        return "Done", ""

    def _scan_pump(self):
        try:
            while True:
                kind, data = self.scan_out_queue.get_nowait()
                if kind == "status":
                    self.scan_status_text = data
                    if "failed" in data or "skipped" in data:
                        self._scan_problem = data
                elif kind == "progress":
                    self.scan_progress = data
                elif kind == "results":
                    conn_name, job_label, results = data
                    self._scan_new_rows += len(results)
                    for r in results:
                        self.scan_results.append({
                            "conn_name": conn_name, "job_label": job_label,
                            "name": r["name"], "tag": r["tag"],
                            "changed": r["changed"], "latest": r["latest"],
                            "float32_guess": r.get("float32_guess"),
                            "float32_pair_with": r.get("float32_pair_with"),
                            "raw_value": r.get("raw_value"),
                            "type_label": r.get("type_label", "?"),
                            "candidates_32bit": r.get("candidates_32bit", {}),
                            "bit_area": r.get("bit_area", False),
                            "values": r.get("values", []),
                            "bits_series": r.get("bits_series", {}),
                            "bits_on": r.get("bits_on", []),
                            "bits_changed": r.get("bits_changed", []),
                        })
                    if "scan_results" in self.screens:
                        self.screens["scan_results"].refresh()
                elif kind == "job_done":
                    self.scan_running = False
                    self.scan_progress = 0.0
                    self.scan_status_text, self.scan_problem_text = self._scan_finished_text()
                if "scan_results" in self.screens:
                    self.screens["scan_results"].update_status()
        except queue.Empty:
            pass
        self.after(200, self._scan_pump)

    def enable_autoscale(self):
        """Fit the window to this screen at start and zoom the text with the window (also when maximised). Opt-in from main(): a test's App() keeps its fixed size."""
        import autoscale
        self._autoscale = autoscale
        self._base_scaling = float(self.tk.call("tk", "scaling"))
        self._zoom = 1.0
        self._zoom_job = None
        self.update_idletasks()
        self.geometry(autoscale.start_geometry(self.winfo_screenwidth(), self.winfo_screenheight()))
        self.bind("<Configure>", self._on_resize_zoom, add="+")

    def _on_resize_zoom(self, event):
        if event.widget is not self:
            return
        if self._zoom_job is not None:
            self.after_cancel(self._zoom_job)
        self._zoom_job = self.after(400, self.apply_zoom)

    def apply_zoom(self, width=None, height=None):
        """width / height: the window size to zoom for (tests give them: a Windows runner's small virtual screen will not let a window grow)."""
        self._zoom_job = None
        try:
            wanted = self._autoscale.zoom_for(width or self.winfo_width(), height or self.winfo_height())
            if self._autoscale.worth_changing(self._zoom, wanted):
                self._zoom = wanted
                self.tk.call("tk", "scaling", self._base_scaling * wanted)
        except tk.TclError:
            return

    def apply_palette(self, key, persist=False):
        """Switch the colour scheme everywhere: every ttk widget (through the style), the plain Tk text boxes, the READ-ONLY badge, the status colours
        already shown, and the screens that colour their own rows. `persist` remembers the choice in prefs.json (not for a plain App() in a test)."""
        old = themes.get()
        new = themes.apply(self, key, sv_ttk if SV_TTK_AVAILABLE else None)
        self.palette_key = key if key in themes.PALETTES and (new is themes.PALETTES[key]) else themes.DEFAULT_KEY
        self.current_theme = "dark" if new["dark"] else "light"
        ui_style.configure()
        for widget in self.dark_aware_texts:
            try:
                widget.configure(bg=new["text_bg"], fg=new["text_fg"], insertbackground=new["text_fg"],
                                 selectbackground=new["select_bg"], selectforeground=new["select_fg"])
            except tk.TclError:
                pass  # widget may have been destroyed
        if hasattr(self, "read_only_badge"):
            self.read_only_badge.configure(background=new["ok"], foreground="#000000" if themes.contrast(new["ok"], "#000000") >= themes.contrast(new["ok"], "#ffffff") else "#ffffff")
        self._recolour_status(old, new)
        for menu in getattr(self, "_menus", []):          # drawn by Tk on Linux; Windows draws its own menu bar and ignores this
            try:
                menu.configure(background=new["panel"], foreground=new["fg"], activebackground=new["accent"], activeforeground=new["accent_fg"])
            except tk.TclError:
                pass
        for screen in self.screens.values():
            hook = getattr(screen, "apply_palette", None)
            if hook:
                hook()
        self._theme_stamp = getattr(self, "_theme_stamp", 0) + 1
        self._restyle_visible()
        if persist and self.prefs_path:
            data = prefs.load(self.prefs_path)
            data["palette"] = self.palette_key
            prefs.save(self.prefs_path, data)

    def set_opacity(self, value, persist=True):
        """Window transparency 0.5..1.0 (remembered in prefs.json when `persist`)."""
        self.opacity = appearance.apply_opacity(self, value)
        if persist and self.prefs_path:
            data = prefs.load(self.prefs_path)
            data["opacity"] = self.opacity
            prefs.save(self.prefs_path, data)

    def set_font(self, family, persist=True):
        """Change the typeface of the shared fonts and every ttk style, and remember it."""
        used = appearance.apply_font(self, family)
        themes.apply(self, self.palette_key, sv_ttk if SV_TTK_AVAILABLE else None)
        ui_style.configure()
        self._restyle_visible()
        if persist and self.prefs_path:
            data = prefs.load(self.prefs_path)
            data["font_family"] = used
            prefs.save(self.prefs_path, data)
        return used

    def _restyle_visible(self):
        """Make every ttk widget that is on screen draw itself again with the new scheme (re-assigning its style forces the redraw). Seen on Windows after a
        switch: labels kept the OLD scheme's background (white boxes on the dark scheme) until something repainted them. Screens that are not shown are done
        when they are shown (show_screen), so a switch only pays for what is visible."""
        shown = self.screens.get(getattr(self, "_placed_screen", None) or "")
        hidden = {id(sc) for sc in self.screens.values() if sc is not shown}

        def walk(widget):
            for child in widget.winfo_children():
                if id(child) in hidden:
                    continue
                try:
                    if child.winfo_class().startswith("T"):
                        child.configure(style=child.cget("style"))
                except tk.TclError:
                    pass
                walk(child)
        walk(self)
        if shown is not None:
            shown._theme_done = self._theme_stamp
        self.update_idletasks()

    def apply_theme(self, theme_name: str):
        """Kept for old callers: 'dark' or 'light' -> the matching scheme."""
        self.apply_palette(("modern_" if SV_TTK_AVAILABLE else "industrial_") + ("dark" if theme_name == "dark" else "light"))

    def _recolour_status(self, old, new):
        """Labels coloured at build time with a state colour (ok / warn / fail / accent) are moved to the new scheme's colour for that role."""
        mapping = {old[role].lower(): new[role] for role in ("ok", "warn", "fail", "accent", "muted")}

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    current = str(child.cget("foreground")).lower()
                    if current in mapping:
                        child.configure(foreground=mapping[current])
                except tk.TclError:
                    pass
                walk(child)
        walk(self)

    def _set_window_icon(self):
        ico_path = resource_path(os.path.join("assets", "protoprobe.ico"))
        try:
            self.iconbitmap(ico_path)
            return
        except tk.TclError:
            pass
        png_path = resource_path(os.path.join("assets", "protoprobe_32.png"))
        try:
            img = tk.PhotoImage(file=png_path)
            self._logo_images["window_icon"] = img
            self.iconphoto(True, img)
        except tk.TclError:
            pass

    def _build_menu(self):
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open workspace...", command=self.open_workspace_file)
        file_menu.add_command(label="Save workspace as...", command=self.save_workspace_as)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="Take the tour", command=self.start_tour)
        help_menu.add_command(label="Which PLC connects how...", command=self.show_plc_guide)
        help_menu.add_command(label="Gateway setup guide...", command=self.show_gateway_guide)
        help_menu.add_separator()
        help_menu.add_command(label="Check for updates...", command=self.check_for_updates)
        help_menu.add_command(label="Connection reports...", command=self.open_reports)
        self.send_reports_var = tk.BooleanVar(master=self, value=False)
        help_menu.add_checkbutton(label="Send connection reports to my dashboard", variable=self.send_reports_var, command=self.toggle_send_reports)
        help_menu.add_command(label="Report a problem...", command=self.send_diagnostics)
        help_menu.add_separator()
        help_menu.add_command(label="About ProtoProbe", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menubar)
        self._menus = [menubar, file_menu, help_menu]

    def show_connector(self):
        """The AI button of the top bar: the engineer's own AI asks ProtoProbe (reads and checks only)."""
        win = getattr(self, "_connector_window", None)
        if win is not None and win.winfo_exists():
            win.lift()
            return win
        import connector_ui
        self._connector_window = connector_ui.ConnectorWindow(self, self._connector_link())
        return self._connector_window

    def _connector_link(self):
        if self.connector is None:
            import connector
            host = self.screens["console"].host
            if not host.places:
                import where
                host.places = where.collect(self)

            def now():
                files = self.screens["project_files"]
                return {"capture": self.last_capture, "reader": None if files._busy else files.reader, "folder": files.folder, "devices": list(self.screens["network"].scanner.devices),
                        "flow": self.connector_flow, "sent": {"messages": self.screens["send_check"].last, "expected": self.screens["send_check"].expected},
                        "log": {"signals": self.screens["log_lab"].signals, "empty": self.screens["log_lab"].empty}}
            self.connector = connector.Connector(connector.Work(host, now), connector.KEY_FILE(), os.path.join(os.path.dirname(workspace.default_path()), "logs"))
            self.connector.work.save = self.add_modbus_tags
            self.connector.work.history = self.history_add
            jobs = queue.Queue()

            def on_screen(run):
                """From the connector's thread: run it in the window's thread and wait, also while the AI window is closed."""
                job = {"run": run, "taken": threading.Lock(), "done": threading.Event(), "error": None}
                jobs.put(job)
                if not job["done"].wait(15) and job["taken"].acquire(blocking=False):
                    raise ValueError("ProtoProbe's window is busy, for example with an open question. Nothing was saved. Try again.")
                job["done"].wait(30)
                if job["error"]:
                    raise job["error"]

            def pump():
                while not jobs.empty():
                    job = jobs.get_nowait()
                    if job["taken"].acquire(blocking=False):
                        try:
                            job["run"]()
                        except Exception as exc:
                            job["error"] = exc
                        job["done"].set()
                self.after(150, pump)
            self.connector.work.on_screen = on_screen
            pump()
        return self.connector

    def show_connector_state(self):
        on = self.connector is not None and self.connector.on
        self.status_labels["connector"].configure(text="AI connector ON" if on else "", foreground=themes.colour("warn"))
        self.ai_button.configure(text="\u2726 AI on" if on else "\u2726 AI", style="Accent.TButton" if on else "TButton")

    def connector_log(self, most=8000):
        """The end of this session's AI log, for Report a problem."""
        try:
            steps = self.connector.work.steps_text()
            return "\n\nAI connector:\n" + (steps + "\n\n" if steps else "") + locked.read_text(self.connector.log_path, strict=False)[-most:]
        except (AttributeError, OSError):
            return ""

    def show_gateway_guide(self):
        """Help > Gateway setup guide: the steps for the PUSR M300 gateway, starting at the first connection that has a PLC type."""
        initial = next((c.plc_type for c in self.connections.values() if getattr(c, "plc_type", None)), None)
        gateway_guide_ui.GatewayGuideWindow(self, initial)

    def show_plc_guide(self, text=""):
        """Help > Which PLC connects how."""
        return plc_guide_ui.PlcGuideWindow(self, text)

    def _console_host(self):
        """What the Ask / commands screen may use: reads and checks only."""
        def read(conn, tags):
            if conn.thread is not None and conn.thread.is_alive() and all(t["name"] in {own["name"] for own in conn.tags} for t in tags):         # already being read: use those values, no second link to the PLC
                if conn.status != "connected":
                    return {}, conn.status
                bad = (conn.health or {}).get("bad", {})
                return {t["name"]: None if t["name"] in bad else conn.latest_values.get(t["name"]) for t in tags}, None
            got = read_tags_once(conn, tags)
            errors = sorted({err for _v, err in got.values() if err})
            return {n: v for n, (v, _err) in got.items()}, "; ".join(errors[:3]) or None

        def tcp_open(ip, port):
            import socket
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(1.0)
                return sock.connect_ex((ip, port)) == 0

        def plcread_run(args, say):
            import contextlib
            import io
            import plcread
            out = io.StringIO()
            try:
                with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
                    plcread.main(args, out=out)
            except SystemExit:
                pass                                                       # a wrong option: argparse wrote what is wrong
            say(out.getvalue().strip() or "No answer.")

        def serial_try(port, baud, parity, ids, stopped):
            got = []
            modbus_scan.search_serial(port, [baud], [parity], [1], ids, timeout=0.25, stop=stopped, found=lambda *a: got.append(a[-2:]))
            return got

        def registers(where, unit, baud, parity, fn, start, count):
            if where.startswith("COM"):
                return modbus_scan.read_rtu(where, baud, parity, 1, unit, fn, start, count, 1.0)["values"]
            return modbus_scan.read(where, 502, unit, fn, start, count)["values"]

        def ping(ip):
            import doctor
            return doctor.ping(ip, hidden_kwargs=hidden_subprocess_kwargs())
        host = console.Host(
            version=APP_VERSION, connections=lambda: self.connections, read=read, ping=ping, plcread=plcread_run, events=lambda: RING.lines, answer=ask.answer,
            check=lambda c: connection_dialog.check(c.protocol, c.interface, sys.modules[__name__])[1], screens=lambda: list(self.screens),
            address=lambda c: connection_dialog.address_text(c.protocol, c.interface), folder=lambda: os.path.join(os.path.dirname(workspace.default_path()), "logs"))
        host.scan = lambda addresses, say, stopped: self.screens["network"].scanner.scan_fn(addresses, say, stopped, None, find_plc.DEFAULT_OPTIONS)
        host.tcp_open, host.laptop = tcp_open, lambda: netcheck.named_adapters(hidden_kwargs=hidden_subprocess_kwargs())
        host.wifi = lambda: netcheck.wifi(hidden_kwargs=hidden_subprocess_kwargs())
        host.traffic = lambda: netcheck.traffic(hidden_kwargs=hidden_subprocess_kwargs())
        host.serial, host.registers = serial_try, registers
        owner_file = os.path.join(os.path.dirname(workspace.default_path()), "owner.on")        # hides the command from others; it is not a lock

        def owner(on=None):
            if on:
                os.makedirs(os.path.dirname(owner_file), exist_ok=True)
                open(owner_file, "w").close()
            elif on is False and os.path.exists(owner_file):
                os.remove(owner_file)
            return os.path.exists(owner_file)
        host.owner = owner
        host.node, host.hidden = lambda: self.screens["lab"].node_path(), hidden_subprocess_kwargs()
        host.port_users = lambda port: netstat_tools.port_users(port, hidden_kwargs=hidden_subprocess_kwargs())
        return host

    def check_for_updates(self):
        """Help > Check for updates: asks GitHub only when the person opens this window (or once a day at start, see enable_update_check)."""
        win = getattr(self, "_update_window", None)
        if win is not None and win.winfo_exists():
            win.lift()
            return win
        self._update_window = update_ui.UpdateWindow(self, APP_VERSION)
        return self._update_window

    def enable_update_check(self, popup=None):
        """Opt-in from main(): at most every few hours, in the background, tell the person in the status bar when a newer version exists.
        Switch off with "update_check": false in prefs.json. A plain App() in a test never calls the internet."""
        if not self.prefs_path:
            return
        data = prefs.load(self.prefs_path)
        if not data["update_check"]:
            return
        self._update_popup = popup                       # main() passes a function that asks the person; None (tests, a plain App) = status bar text only
        self._update_offered = False                     # the pop-up appears once per start of the app
        self._show_update_notice(data["update_available"])          # a newer version found earlier is shown at every start until it is installed
        if time.time() - data["last_update_check"] < updater.CHECK_EVERY_S:
            return
        result = queue.Queue()

        def work():
            try:
                result.put(updater.check(APP_VERSION))
            except Exception:                              # no internet is normal: stay quiet
                result.put(False)
        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                info = result.get_nowait()
            except queue.Empty:
                self.after(1000, poll)
                return
            if info is False:
                return                                      # not recorded: try again at the next start
            d = prefs.load(self.prefs_path)
            d["last_update_check"] = time.time()
            d["update_available"] = info["tag"] if info else ""
            prefs.save(self.prefs_path, d)
            self._show_update_notice(d["update_available"])
        self.after(3000, poll)

    def _show_update_notice(self, tag):
        newer = updater.parse_version(tag) and updater.parse_version(tag) > updater.parse_version(APP_VERSION)
        lbl = self.status_labels["update"]
        lbl.configure(text=f"Update available: {tag}  (click here to update)" if newer else "", foreground=themes.colour("warn"),
                      cursor="hand2" if newer else "")
        lbl.bind("<Button-1>", lambda _e: self.check_for_updates() if newer else None)
        if newer and getattr(self, "_update_popup", None) and not getattr(self, "_update_offered", True):
            self._update_offered = True
            self.after(1500, self._offer_update, tag)

    def _offer_update(self, tag):
        """Once per start: a small question when a newer version exists, so nobody has to remember to look. Later keeps the status bar text."""
        try:
            if self._update_popup(f"A newer ProtoProbe is available: {tag} (you have {APP_VERSION}).\n\nSee what is new and update now?"):
                self.check_for_updates()
        except tk.TclError:
            pass

    def show_about(self):
        win = tk.Toplevel(self)
        win.title(f"About {APP_NAME}")
        win.geometry("360x300")
        win.resizable(False, False)
        win.grab_set()

        png_path = resource_path(os.path.join("assets", "protoprobe_128.png"))
        try:
            logo_img = tk.PhotoImage(file=png_path)
            self._logo_images["about"] = logo_img
            tk.Label(win, image=logo_img).pack(pady=(20, 8))
        except tk.TclError:
            pass

        ttk.Label(win, text=APP_NAME, font=(ui_style.FONT, 16, "bold")).pack()
        ttk.Label(win, text=f"Version {APP_VERSION}", foreground=themes.colour("muted")).pack(pady=(0, 8))
        ttk.Label(win, text=APP_TAGLINE, wraplength=300, justify="center", foreground=themes.colour("muted")).pack(padx=20)
        ttk.Label(
            win, text="Modbus TCP/RTU  ·  S7comm  ·  MC Protocol  ·  OPC UA  ·  BACnet/IP",
            font=(ui_style.FONT, 9), foreground=themes.colour("muted"),
        ).pack(pady=(12, 0))
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=16)

    def _build_status_bar(self):
        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x")
        ttk.Separator(bar).pack(side="top", fill="x")
        self.read_only_badge = tk.Label(bar, text=" READ-ONLY ", background=themes.colour("ok"), foreground="#000000", font=(ui_style.FONT, 8, "bold"))
        self.read_only_badge.pack(side="left", padx=(10, 8), pady=3)
        self.status_labels = {}
        for key in ("connections", "polling", "scan", "admin", "update", "connector", "usage"):
            lbl = ttk.Label(bar, text="", font=(ui_style.FONT, 8), foreground=themes.colour("muted"))
            lbl.pack(side="left", padx=8)
            self.status_labels[key] = lbl
        ttk.Label(bar, text=f"{APP_NAME} v{APP_VERSION}", font=(ui_style.FONT, 8), foreground=themes.colour("muted")).pack(side="right", padx=10)
        help_ui.Tooltip(self.read_only_badge, "ProtoProbe only reads from PLCs. It never writes a value.")

    def show_evaluation(self, text):
        """The corner mark of a copy without a licence file (needs no network)."""
        mark = getattr(self, "_evaluation_mark", None)
        if mark is not None:
            mark.configure(text=" %s " % text)
            return
        mark = self._evaluation_mark = tk.Label(self.read_only_badge.master, text=" %s " % text, background=themes.colour("warn"), foreground="#000000",
                 font=(ui_style.FONT, 8, "bold"))
        mark.pack(side="right", padx=4, pady=3)

    def _build_shell(self):
        self._build_status_bar()
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)

        sidebar = ttk.Frame(container, width=180)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        header = ttk.Frame(sidebar)
        header.pack(fill="x", padx=14, pady=(16, 4))
        png_path = resource_path(os.path.join("assets", "protoprobe_32.png"))
        try:
            logo_img = tk.PhotoImage(file=png_path)
            self._logo_images["sidebar"] = logo_img
            ttk.Label(header, image=logo_img).pack(side="left", padx=(0, 8))
        except tk.TclError:
            pass
        ttk.Label(header, text=APP_NAME, font=(ui_style.FONT, 13, "bold")).pack(side="left")
        ttk.Label(sidebar, text=f"v{APP_VERSION}", font=(ui_style.FONT, 8), foreground=themes.colour("muted")).pack(
            anchor="w", padx=16, pady=(0, 16)
        )

        self.nav_buttons = {}
        labels = dict(NAV_ITEMS)
        for group_title, keys in help_content.GROUPS:
            ttk.Label(sidebar, text=group_title.upper(), style="Group.TLabel").pack(anchor="w", padx=14, pady=(10, 2))
            entries = [(name, group) for name, group in help_content.MENU_GROUPS if group[0] in keys]
            grouped = {k for _name, group in entries for k in group}
            for text, group in entries + [(labels[k], (k,)) for k in keys if k not in grouped and k != "console"]:          # Ask / commands is the >_ button at the top
                btn = ttk.Button(sidebar, text=text, command=lambda k=group[0]: self.show_screen(k))
                btn.pack(fill="x", padx=10, pady=2)
                for k in group:
                    self.nav_buttons[k] = btn

        content_outer = ttk.Frame(container)
        content_outer.pack(side="left", fill="both", expand=True)
        top_bar = ttk.Frame(content_outer)
        top_bar.pack(side="top", fill="x")
        self.crumb = ttk.Label(top_bar, text="", foreground=themes.colour("muted"))
        self.crumb.pack(side="left", padx=20, pady=6)
        ttk.Button(top_bar, text="? Help (F1)", command=lambda: self.show_help(self.current_screen)).pack(side="right", padx=(0, 14), pady=4)
        ttk.Button(top_bar, text="Report a problem", command=self.send_diagnostics).pack(side="right", padx=6, pady=4)
        self.ai_button = ttk.Button(top_bar, text="\u2726 AI", command=self.show_connector)
        self.ai_button.pack(side="right", padx=(6, 0), pady=4)
        self.nav_buttons["console"] = ttk.Button(top_bar, text=">_", width=4, command=lambda: self.show_screen("console"))
        self.nav_buttons["console"].pack(side="right", padx=(6, 0), pady=4)
        help_ui.Tooltip(self.nav_buttons["console"], "Ask / commands: type a question or a command")
        ttk.Separator(content_outer).pack(side="top", fill="x")
        self.sub_bar = ttk.Frame(content_outer)          # the screens of one sidebar entry
        self.sub_labels = labels
        content = ttk.Frame(content_outer)
        content.pack(side="top", fill="both", expand=True)

        self.screens["dashboard"] = HomeScreen(content, self)
        self.screens["connections"] = ConnectionsScreen(content, self)
        self.screens["scan_results"] = ScanResultsScreen(content, self)
        self.screens["live_values"] = LiveValuesScreen(content, self)
        self.screens["guided"] = GuidedScreen(content, self)
        self.screens["commission"] = CommissioningScreen(content, self, DRIVER_FACTORY, build_range_tags)
        self.screens["nodered"] = NodeRedScreen(content, self)
        self.screens["workflow"] = WorkflowScreen(content, self)
        self.screens["crosswalk"] = CrosswalkScreen(content, self)
        self.screens["lab"] = LabScreen(content, self)
        self.screens["oee"] = OEEScreen(content, self)
        self.screens["evidence"] = EvidenceScreen(content, self)
        self.screens["output"] = OutputScreen(content, self)
        self.output_screen = self.screens["output"]
        self.screens["network"] = NetworkToolsScreen(content, self)
        self.screens["modbus_test"] = ModbusTestScreen(
            content, self, adapters=lambda: netcheck.named_adapters(hidden_kwargs=hidden_subprocess_kwargs()), add_tags=self.add_modbus_tags)
        self.screens["opcua_test"] = OpcUaScreen(content, self, cert_folder(os.path.dirname(workspace.default_path())), add_tags=self.add_opcua_tags)
        self.screens["project_files"] = ProjectFilesScreen(content, self)
        self.screens["log_lab"] = LogLabScreen(content, self)
        self.screens["send_check"] = SendCheckScreen(content, self)
        self.screens["console"] = ConsoleScreen(content, self, self._console_host())
        self.screens["settings"] = SettingsScreen(content, self)

        # Only the screen being looked at is placed (mapped). Before, all of them were stacked and only raised, so a theme switch, a zoom or a resize
        # re-laid-out and repainted every hidden screen too: slow, and half-drawn widgets showed through while it ran.
        self._placed_screen = None

    def show_screen(self, key):
        if key == "oee" and "oee" in self.screens:
            self.screens["oee"].refresh_cards()
        if key != "commission" and "commission" in self.screens:
            self.screens["commission"].autosave()

        self.current_screen = key
        if hasattr(self, "crumb"):
            self.crumb.configure(text=f"{help_content.group_of(key)}  >  {help_content.SCREENS[key]['title']}")
        previous = getattr(self, "_placed_screen", None)
        if previous != key:
            self.history_add("screen", help_content.SCREENS[key]["title"])
        if previous is not None and previous != key and previous in self.screens:
            self.screens[previous].place_forget()
        self.screens[key].place(x=0, y=0, relwidth=1, relheight=1)
        self.screens[key].tkraise()
        self._placed_screen = key
        if getattr(self.screens[key], "_theme_done", 0) != getattr(self, "_theme_stamp", 0):          # the scheme changed while this screen was hidden
            self._restyle_visible()
        here = self.nav_buttons.get(key)
        for btn in set(self.nav_buttons.values()):
            btn.state(["pressed"] if btn is here else ["!pressed"])
        self._show_sub_bar(key)
        if key == "nodered":
            self.screens["nodered"].refresh()
        if key == "workflow":
            self.screens["workflow"].refresh()
        if key == "dashboard":
            self.screens["dashboard"].refresh()
        elif key == "connections":
            self.screens["connections"].refresh()
        elif key == "live_values":
            self.screens["live_values"].refresh()
        elif key == "oee":
            self.screens["oee"].refresh()
        elif key == "scan_results":
            self.screens["scan_results"].refresh()
        elif key == "evidence":
            self.screens["evidence"].refresh()

    def _show_sub_bar(self, key):
        if not hasattr(self, "sub_bar"):
            return
        for child in self.sub_bar.winfo_children():
            child.destroy()
        group = next((g for _name, g in help_content.MENU_GROUPS if key in g), ())
        shown = [k for k in group if k not in help_content.HIDDEN_TABS or k == key]
        if len(shown) < 2:
            self.sub_bar.pack_forget()
            return
        for k in shown:
            ttk.Button(self.sub_bar, text=self.sub_labels[k], style="Accent.TButton" if k == key else "TButton",
                       command=lambda s=k: self.show_screen(s)).pack(side="left", padx=(0, 4))
        self.sub_bar.pack(side="top", fill="x", padx=20, pady=(6, 0), before=self.screens[key].master)

    def refresh_dashboard(self):
        self.screens["dashboard"].refresh()
        self.screens["connections"].refresh()
        self.screens["oee"].refresh()

    def get_flat_metrics(self):
        """Always-flat tag-name -> value map across every connection,
        independent of the Output screen's grouping toggle. This is
        what OEE tag-name lookups and the runtime tracker use."""
        metrics = {}
        for c in self.connections.values():
            metrics.update(c.latest_values)
        return metrics

    # ---- the workspace: connections and tags remembered between sessions (opt-in from main(), so tests never touch a real profile) ----
    workspace_file = None
    _workspace_blocked = False
    _workspace_last = None

    def _workspace_dict(self):
        return workspace.snapshot(self.connections.values(), APP_VERSION)

    @staticmethod
    def _workspace_key(data):
        return json.dumps({k: v for k, v in data.items() if k != "saved_at"}, sort_keys=True)

    def _apply_workspace(self, data):
        """Replace the connections with those of a loaded workspace; returns the warnings (what was left out and why)."""
        found, warnings = workspace.restore(data, set(PROTOCOL_LABELS))
        for old in self.connections.values():
            if old.thread:
                old.thread.stop()
        self.connections.clear()
        for c in found:
            conn = Connection(c["name"], c["protocol"], c["interface"], c["plc_type"], c["enabled"], c["poll_interval_s"])
            conn.tags = c["tags"]
            self.connections[conn.name] = conn
        self.screens["connections"].refresh()
        self.refresh_dashboard()
        return warnings

    # ---- help, tour, status bar, diagnostics, crash report ------------------------------------------------------------------

    def checklist(self):
        """[(done, text)] for the Start here list on the Dashboard, worked out from what the person has really done."""
        conns = list(self.connections.values())
        return [
            (bool(conns), "Add a connection: Connections > Add Connection."),
            (READS_OK["seen"], "Read one value to prove the link works: Connections > Read a Value."),
            (any(c.tags for c in conns) or bool(self.scan_results), "Find or add tags: Connections > Scan for Live Tags, or Manage Tags."),
            (any(c.thread is not None and c.thread.is_alive() for c in conns), "Watch live values: Connections > Start All, then open Live values."),
        ]

    def show_help(self, key=None):
        if self._help_window is not None and self._help_window.winfo_exists():
            self._help_window.select(key or self._help_window.current)
            self._help_window.lift()
            return self._help_window
        self._help_window = help_ui.HelpWindow(self, key)
        return self._help_window

    def start_tour(self):
        if self._tour_window is not None and self._tour_window.winfo_exists():
            self._tour_window.lift()
            return self._tour_window
        self._tour_window = help_ui.TourWindow(self, on_close=self._tour_closed)
        return self._tour_window

    def _tour_closed(self, finished):
        if self.prefs_path:
            data = prefs.load(self.prefs_path)
            data["tour_done"] = True                 # shown once: any way of closing it counts as seen
            prefs.save(self.prefs_path, data)

    def maybe_start_tour(self):
        """First run only (prefs file says so); a plain App() in a test has no prefs file and never shows it."""
        if self.prefs_path and not prefs.load(self.prefs_path)["tour_done"]:
            self.start_tour()

    def _status_tick(self):
        try:
            conns = list(self.connections.values())
            polling = sum(1 for c in conns if c.thread is not None and c.thread.is_alive())
            self.status_labels["connections"].configure(text=f"Connections: {len(conns)}")
            self.status_labels["polling"].configure(text=f"Polling: {polling}" if polling else "Polling: off")
            self.status_labels["scan"].configure(text="Scan: running" if self.scan_running else "Scan: idle")
            self.status_labels["admin"].configure(text="Administrator: yes" if self.is_admin else "Administrator: no")
            dash = self.screens.get("dashboard")
            if dash is not None and self.current_screen == "dashboard":
                dash.refresh()
        except tk.TclError:
            return                                    # the window is closing
        self.after(1000, self._status_tick)

    def diagnostics_text(self, hide_ips=True):
        import netcheck
        adapters = netcheck.local_adapters(hidden_kwargs=hidden_subprocess_kwargs())
        return diagnostics.build(APP_NAME, APP_VERSION, list(self.connections.values()), RING.lines, adapters, self.is_admin, hide_ips)

    def problem_text(self, hide=True, what="", with_capture=False):
        """The text of Report a problem: the person's words, the screen, the last capture's findings (never the packets), typed commands, and the diagnostics."""
        network = problem_report.network_text(*self.last_capture) if with_capture and self.last_capture else ""
        answers = getattr(self.screens.get("commission"), "answers", {})
        title = help_content.SCREENS.get(self.current_screen, {}).get("title", "")
        if getattr(self, "_report_base", None) is None or not getattr(self, "_support_window_open", False):
            self._report_base = self.diagnostics_text(False)               # once per window: it asks Windows for the network settings, too slow for every key press
        typed = self.screens["console"].text() if "> " in self.screens["console"].text() else ""
        return problem_report.build(what, title, self._report_base, network, typed + self.connector_log(), problem_report.names_of(self.connections.values(), answers), hide)

    def send_diagnostics(self):
        """Report a problem: shows the exact text; Send needs the VPN, Save and Copy do not."""
        win = getattr(self, "_support_window", None)
        if win is not None and win.winfo_exists():
            win.lift()
            return win
        self._report_base = None
        self._support_window_open = True
        self._support_window = support_ui.SendDiagnosticsWindow(self, APP_NAME, APP_VERSION, self.problem_text, has_capture=bool(self.last_capture))
        self._support_window.bind("<Destroy>", lambda _e: setattr(self, "_support_window_open", False), add="+")
        return self._support_window

    def report_callback_exception(self, exc, val, tb):
        """An error inside a screen must not close the app silently: write a report next to the workspace and say where it is."""
        import traceback
        import tempfile
        text = "".join(traceback.format_exception(exc, val, tb))
        logging.getLogger("protoprobe").error("Unhandled error:\n%s", text)
        path = None
        try:
            folder = os.path.dirname(self.prefs_path) if self.prefs_path else tempfile.gettempdir()
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, time.strftime("protoprobe-crash-%Y%m%d-%H%M%S.txt"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + "\n\n" + self.diagnostics_text(True))
        except Exception:
            path = None
        self.last_crash_report = path
        if time.time() - getattr(self, "_last_crash_dialog", 0) > 10:
            self._last_crash_dialog = time.time()
            where = f"A report was saved here:\n{path}\n\n" if path else ""
            messagebox.showerror(APP_NAME, "Something unexpected went wrong. You can keep working, but this action did not finish.\n\n" + where +
                                 "Please send the report to whoever supports you.")

    def enable_workspace(self, path=None):
        """Remember connections and tags between sessions: load the saved file now, save changes every few seconds and when the window closes."""
        self.workspace_file = path or workspace.default_path()
        locked.lock_folder(os.path.dirname(self.workspace_file) or ".")          # files of an older version
        conn_report.start(self.workspace_file)
        self._start_history(os.path.dirname(self.workspace_file) or ".")
        self.prefs_path = prefs.path_for(self.workspace_file)
        self.send_reports_var.set(prefs.load(self.prefs_path)["send_reports"])
        self.after(60 * 1000, self._send_reports_tick)
        self.screens["guided"].attach(os.path.join(os.path.dirname(self.workspace_file), "guided.json"))   # progress is remembered next to the workspace
        saved_prefs = prefs.load(self.prefs_path)
        saved = saved_prefs.get("palette")
        if saved_prefs.get("font_family"):
            self.set_font(saved_prefs["font_family"], persist=False)
        if saved and saved != self.palette_key and saved in dict(themes.available(SV_TTK_AVAILABLE)):
            self.apply_palette(saved)
        if saved_prefs.get("opacity", 1.0) < 1.0:
            self.set_opacity(saved_prefs["opacity"], persist=False)
            if "settings" in self.screens:
                self.screens["settings"].opacity_var.set(int(round(self.opacity * 100)))
        data, message = workspace.load(self.workspace_file)
        notes = [message] if message else []
        if data:
            try:
                notes += self._apply_workspace(data)
            except ValueError as exc:
                self._workspace_blocked = True          # never overwrite a file this version does not understand
                notes.append(f"{exc}\n\nNothing will be saved over it in this session.")
        self._workspace_last = self._workspace_key(self._workspace_dict())
        if notes:
            messagebox.showwarning("Workspace", "\n\n".join(notes))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(5000, self._autosave_tick)

    connection_class = Connection

    def add_modbus_tags(self, p, tags):
        """Put tags read on the Modbus test screen on the connection for that device, making one if needed. -> (name, how many were new)."""
        protocol = "modbus_rtu" if p["mode"] == 1 else "modbus_tcp"
        if protocol == "modbus_tcp":
            interface = {"ip": p["host"], "port": p["port"], "unit_id": p["unit"]}
            base = "modbus_" + p["host"].split(".")[-1]
        else:
            interface = {"port": p["port"], "baudrate": p["baud"], "parity": p["parity"], "stopbits": p["stopbits"],
                         "bytesize": p["bytesize"], "unit_id": p["unit"]}
            base = "modbus_" + p["port"].split("/")[-1]

        def same(conn):
            have = conn.interface
            keys = ("ip", "port") if protocol == "modbus_tcp" else ("port",)
            return (conn.protocol == protocol and all(str(have.get(k)) == str(interface[k]) for k in keys)
                    and str(have.get("unit_id", 1)) == str(p["unit"]))

        conn = next((c for c in self.connections.values() if same(c)), None)
        if conn is None:
            name, n = base, 2
            while name in self.connections:
                name, n = f"{base}_{n}", n + 1
            conn = self.connections[name] = Connection(name, protocol, interface)
        names = {t["name"] for t in conn.tags}
        new = [t for t in tags if t["name"] not in names]
        conn.tags.extend(new)
        if new:
            self.history_add("saved", f"{len(new)} tags on {conn.name}: " + ", ".join(t["name"] for t in new))
        self.screens["connections"].refresh()
        self.refresh_dashboard()
        return conn.name, len(new)

    def add_opcua_tags(self, endpoint, tags):
        """Put nodes watched on the OPC UA test screen on the connection for that server, making one if needed. -> (name, how many were new)."""
        conn = next((c for c in self.connections.values() if c.protocol == "opcua" and c.interface.get("endpoint") == endpoint), None)
        if conn is None:
            name, n = "opcua", 2
            while name in self.connections:
                name, n = f"opcua_{n}", n + 1
            conn = self.connections[name] = Connection(name, "opcua", {"endpoint": endpoint})
        have, names = {t.get("node_id") for t in conn.tags}, {t["name"] for t in conn.tags}
        new = []
        for t in tags:
            if t["node_id"] in have:
                continue
            name, n = t["name"], 2
            while name in names:
                name, n = f"{t['name']}_{n}", n + 1
            names.add(name)
            new.append({**t, "name": name, "mqtt_key": name})
        conn.tags.extend(new)
        self.screens["connections"].refresh()
        self.refresh_dashboard()
        return conn.name, len(new)

    def _save_workspace_now(self):
        if not self.workspace_file or self._workspace_blocked:
            return False
        data = self._workspace_dict()
        key = self._workspace_key(data)
        if key == self._workspace_last:
            return False
        try:
            workspace.save_atomic(self.workspace_file, data, lock=True)
        except OSError as exc:
            if not getattr(self, "_workspace_error_shown", False):
                self._workspace_error_shown = True
                messagebox.showwarning("Workspace not saved", f"Could not save {self.workspace_file}:\n{exc}")
            return False
        self._workspace_last = key
        return True

    def _autosave_tick(self):
        self._save_workspace_now()
        self.screens["commission"].autosave()
        self.after(5000, self._autosave_tick)

    # ---- usage history (usage_log.py)
    def history_add(self, kind, text):
        """From any thread. Nothing without a workspace."""
        if self.history is not None:
            self.history.add(kind, text)

    def _start_history(self, folder):
        import usage_log
        self._stop_history()
        try:
            self.history = usage_log.History(os.path.join(folder, usage_log.FOLDER), APP_VERSION)
        except OSError:
            return                                          # a full or locked disk never stops the work
        self._history_lines = usage_log.LogLines(self.history)
        logging.getLogger().addHandler(self._history_lines)
        conn_report.also = lambda result, text: self.history_add({"OK": "seen", "FAIL": "failed"}.get(result, "log"), text)
        self.history_sender = usage_log.Sender(folder, self.history.root)
        if self.history_sender.sends():
            self.history.take(folder)                       # what the last session left
        self.history_sender.start()
        lbl = self.status_labels["usage"]
        if not lbl.bind("<Button-1>"):
            lbl.configure(cursor="hand2")
            lbl.bind("<Button-1>", lambda _e: self.open_history())
            help_ui.Tooltip(lbl, "What was asked, done and seen, and how it ended. No passwords, no PLC program. Click to read it.")
            self._history_tick()

    def _history_tick(self):
        if self.history is not None:
            self.history.tick((self.screens["commission"].job_record() or {}).get("machine", ""))
            self.status_labels["usage"].configure(text="Usage, AI log and connection reports are recorded and sent to your company" if self.history_sender.sends()
                                                  else "Usage of this tool is recorded; it goes to your company once this laptop is enrolled")
        self.after(60 * 1000, self._history_tick)

    def open_history(self):
        if self.history is not None:
            records_view.RecordsView(self, "Usage of this tool", [self.history.root, self.history.logs, self.history.sent])

    def _stop_history(self):
        conn_report.also = None
        if self._history_lines is not None:
            logging.getLogger().removeHandler(self._history_lines)
        if self.history_sender is not None:
            self.history_sender.stop()
        if self.history is not None:
            self.history.roll()
        self.history = self.history_sender = self._history_lines = None

    def _end_history(self):
        """How did it go? One click, only after real work. Then up to 10 seconds, with the window already gone, to send it; if that is not enough it goes at the next start."""
        if self.history is None:
            return
        if self.history.any_work and not self.closing_for_update:
            self.history.finish(*self._ask_result())
        self.history.roll()
        if self.history_sender.sends():
            self.history.take(os.path.dirname(self.history.root))
        if not self.closing_for_update:
            self.withdraw()
            self.update_idletasks()
            self.history_sender.last_chance(10)
        self._stop_history()

    def _ask_result(self):
        """(result, reason); ("", "") when the window is closed without an answer."""
        import usage_log
        win, got = tk.Toplevel(self), ["", ""]
        win.title(APP_NAME)
        win.transient(self)
        box = ttk.Frame(win, padding=16)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="Did you get what you needed?", font=(ui_style.FONT, 12, "bold")).pack(anchor="w")
        ttk.Label(box, text="Reason (optional)", foreground=themes.colour("muted")).pack(anchor="w", pady=(10, 2))
        why = ttk.Entry(box, width=52)
        why.pack(fill="x")
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=(12, 0))

        def done(result):
            got[:] = [result, why.get()]
            win.destroy()
        for text in usage_log.RESULTS:
            ttk.Button(row, text=text, command=lambda t=text: done(t)).pack(side="left", padx=(0, 8))
        win.grab_set()
        why.focus_set()
        self.wait_window(win)
        return tuple(got)

    def _on_close(self):
        if self.connector is not None:
            self.connector.stop()
        try:
            self.screens["lab"].stop_all()                 # nothing test-related is left running when the app closes
        except Exception:
            pass
        try:
            self.screens["guided"].phone_stop()            # the phone page is a server on this PC: it never outlives the app
        except Exception:
            pass
        try:
            self.screens["opcua_test"].shutdown()
        except Exception:
            pass
        self._save_workspace_now()
        self.screens["commission"].autosave()
        self._end_history()
        self.destroy()

    def open_workspace_file(self):
        path = filedialog.askopenfilename(filetypes=[("ProtoProbe workspace", "*.json"), ("All files", "*.*")])
        if not path:
            return
        data, message = workspace.load(path)
        if data is None:
            messagebox.showerror("Open workspace", message or "That file could not be read.")
            return
        if self.connections and not messagebox.askyesno("Open workspace", "Replace the current connections and tags with this file?"):
            return
        try:
            warnings = self._apply_workspace(data)
        except ValueError as exc:
            messagebox.showerror("Open workspace", str(exc))
            return
        if warnings:
            messagebox.showwarning("Open workspace", "\n".join(warnings))

    def save_workspace_as(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("ProtoProbe workspace", "*.json")], initialfile="workspace.json")
        if path:
            workspace.save_atomic(path, self._workspace_dict())
            messagebox.showinfo("Saved", f"Workspace saved to:\n{path}")

    def restart_poller(self, conn):
        """A running poller copied the tag list when it started: after a tag changed, start a new poller for that connection so the change is read."""
        old = conn.thread
        if old is None or not old.is_alive():
            return False
        old.stop()
        thread = PollerThread(conn, old.interval_s, self.out_queue)
        conn.thread = thread
        thread.start()
        return True

    def _report_polling(self, conn):
        """Live reading: a line in the connection report each time it changes between working, partly working and not working."""
        colour, text = connection_health(conn.status, conn.health, len(conn.tags))
        result = {"green": "OK", "red": "FAIL"}.get(colour, "PARTLY")
        if colour == "grey" or (colour == "amber" and not (conn.health or {}).get("bad")):
            return                                                    # not reading, or still connecting: nothing to say yet
        bad = (conn.health or {}).get("bad", {}) if colour != "green" else {}
        detail = text + "".join("; %s: %s" % kv for kv in sorted(bad.items())[:10])
        if colour == "green":
            detail += "; tags: " + ", ".join(t["name"] for t in conn.tags)
        conn_report.record(result, "polling", conn.name, conn.protocol, conn.interface, detail, key=result if colour == "green" else detail)

    def toggle_send_reports(self):
        """Off unless switched on here. Asks first, and says once whether the first send worked; after that it is silent."""
        on = self.send_reports_var.get()
        where = getattr(self, "prefs_path", None)
        if not where:
            self.send_reports_var.set(False)
            messagebox.showinfo("Connection reports", "Sending needs the workspace to be in use.")
            return
        data = prefs.load(where)
        if on:
            address = simpledialog.askstring("Send connection reports", "Dashboard address (for example http://<server>:3000).\n\nSent from now on, without asking again: "
                                             "the connection reports, including PLC addresses, tag names and values read.", initialvalue=prefs.dashboard_default(where), parent=self)
            try:
                support_send.endpoint(address)
            except ValueError as exc:
                self.send_reports_var.set(False)
                if address is not None:
                    messagebox.showwarning("Connection reports", str(exc))
                return
            data["support_url"] = address.strip()
        data["send_reports"] = on
        prefs.save(where, data)
        if on:
            self._send_reports(tell=True)

    def _send_reports(self, tell=False):
        """One batch, on a thread (the network must not freeze the window). Failures are kept for the next try."""
        where = getattr(self, "prefs_path", None)
        data = prefs.load(where) if where else {}
        if not data.get("send_reports"):
            return
        result = queue.Queue()

        def work():
            try:
                result.put(("ok", conn_report.send_new(data["support_url"], APP_NAME, APP_VERSION)))
            except Exception as exc:                  # never let a report get in the way
                result.put(("no", str(exc)))

        def look():
            try:
                kind, value = result.get_nowait()
            except queue.Empty:
                self.after(500, look)
                return
            if tell:
                messagebox.showinfo("Connection reports", ("Sent %d line(s)." % value if value else "Switched on. Nothing to send yet.") if kind == "ok"
                                    else "Switched on, but not sent yet: %s\n\nThey are kept and tried again every 10 minutes." % value)

        threading.Thread(target=work, daemon=True).start()
        if tell:
            self.after(500, look)

    def _send_reports_tick(self):
        self._send_reports()
        self.after(10 * 60 * 1000, self._send_reports_tick)          # the dashboard allows 10 an hour

    def open_reports(self):
        where = conn_report.folder()
        if not where:
            messagebox.showinfo("Connection reports", "Reports are written only when the workspace is in use.")
            return
        records_view.RecordsView(self, "Connection reports", [where], starts="connections-")

    def _poll_queue(self):
        """Drain everything the pollers queued, then redraw each screen ONCE (before, every message redrew the Live values table, the dashboard, Connections and OEE,
        so a busy poller made the window feel slow and a burst of messages piled up behind the redraws)."""
        live = dash = conns = False
        try:
            while True:
                kind, data = self.out_queue.get_nowait()
                if kind == "conn_status":
                    name, status = data
                    if name in self.connections:
                        self.connections[name].status = status
                        self._report_polling(self.connections[name])
                        dash = True
                elif kind == "health":
                    name, report = data
                    if name in self.connections:
                        self.connections[name].health = report
                        self._report_polling(self.connections[name])
                        conns = True
                elif kind == "values":
                    name, values, ts = data
                    if name in self.connections:
                        conn = self.connections[name]
                        conn.latest_values.update(values)
                        for tag_name in values:
                            conn.last_updated[tag_name] = ts
                        self.screens["log_lab"].feed(name, [t["name"] for t in conn.tags], values)
                        self.update_oee_runtime()
                        live = dash = True
        except queue.Empty:
            pass
        if live:
            self.screens["live_values"].refresh()
        if dash:
            self.refresh_dashboard()
        elif conns and "connections" in self.screens:
            self.screens["connections"].refresh()
        self.after(100, self._poll_queue)

    def update_oee_runtime(self):
        """Called on every new poll reading. Accumulates real run time
        while the mapped Run Status tag reads true, and tracks the
        first/last Total Count and Reject Count seen this session."""
        cfg = self.oee_config
        metrics = self.get_flat_metrics()
        rt = self.oee_runtime
        now = time.time()

        run_status_tag = cfg.get("run_status_tag")
        run_status_val = metrics.get(run_status_tag) if run_status_tag else None
        if run_status_val is not None:
            is_running = bool(run_status_val)
            if rt["last_check_ts"] is not None and rt["last_run_status"]:
                rt["run_seconds"] += now - rt["last_check_ts"]
            rt["last_check_ts"] = now
            rt["last_run_status"] = is_running

        total_tag = cfg.get("total_count_tag")
        if total_tag and total_tag in metrics:
            val = metrics[total_tag]
            if rt["first_total_count"] is None or val < rt["last_total_count"]:
                # first reading this session, or counter reset (rolled over/restarted)
                rt["first_total_count"] = val
            rt["last_total_count"] = val

        reject_tag = cfg.get("reject_count_tag")
        if reject_tag and reject_tag in metrics:
            val = metrics[reject_tag]
            if rt["first_reject_count"] is None or val < rt["last_reject_count"]:
                rt["first_reject_count"] = val
            rt["last_reject_count"] = val

    def reset_oee_session(self):
        self.oee_runtime = {
            "run_seconds": 0.0, "last_check_ts": None,
            "first_total_count": None, "last_total_count": None,
            "first_reject_count": None, "last_reject_count": None,
            "last_run_status": None,
        }
        self.refresh_dashboard()

    def compute_oee(self):
        """Returns a dict with whatever of availability/cycles/mode/
        performance/quality/oee can be computed from the current
        mapping and session data. Missing pieces are None, not
        guessed -- the Dashboard shows '--' rather than a fake number."""
        cfg = self.oee_config
        rt = self.oee_runtime
        result = {"availability": None, "cycles": None, "mode": None,
                  "performance": None, "quality": None, "oee": None}

        if rt["last_run_status"] is not None:
            result["mode"] = "Running" if rt["last_run_status"] else "Stopped"

        try:
            planned_min = float(cfg.get("planned_time_min", "") or 0)
        except ValueError:
            planned_min = 0
        if planned_min > 0:
            result["availability"] = min(100.0, (rt["run_seconds"] / (planned_min * 60)) * 100)

        cycles = None
        if rt["first_total_count"] is not None and rt["last_total_count"] is not None:
            cycles = rt["last_total_count"] - rt["first_total_count"]
            result["cycles"] = cycles

        try:
            ideal_cycle_s = float(cfg.get("ideal_cycle_s", "") or 0)
        except ValueError:
            ideal_cycle_s = 0
        if ideal_cycle_s > 0 and cycles is not None and rt["run_seconds"] > 0:
            result["performance"] = min(100.0, (ideal_cycle_s * cycles / rt["run_seconds"]) * 100)

        if cycles is not None and cycles > 0 and rt["first_reject_count"] is not None and rt["last_reject_count"] is not None:
            rejects = rt["last_reject_count"] - rt["first_reject_count"]
            result["quality"] = max(0.0, min(100.0, ((cycles - rejects) / cycles) * 100))

        factors = [result["availability"], result["performance"], result["quality"]]
        if all(f is not None for f in factors):
            result["oee"] = (factors[0] / 100) * (factors[1] / 100) * (factors[2] / 100) * 100

        return result

    def start_merge_tick(self):
        self._merge_tick()

    def _merge_tick(self):
        if not self.merge_timer_running:
            return
        payload, error = self.output_screen.build_payload()
        if error is None and self.output_screen._current_metrics():
            ts = time.strftime("%H:%M:%S")
            published = False
            if self.output_screen.mqtt_publish_var.get() and self.mqtt.connected:
                topic = self.output_screen.mqtt_topic.get().strip() or "iiot/telemetry"
                published = self.mqtt.publish(topic, payload)
            self.output_screen.log_send(ts, payload, published)

        interval_s = float(self.output_screen.merge_interval_entry.get().strip() or 5)
        self.after(int(interval_s * 1000), self._merge_tick)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--install-components":     # run by the installer, no window
        import install_components
        sys.exit(install_components.main(sys.argv[2:]))
    app = App()
    app.enable_workspace()
    if not app_licence.gate(app, os.path.dirname(app.workspace_file)):
        app.destroy()
        sys.exit(0)
    app.enable_autoscale()
    app.after(900, app.maybe_start_tour)
    app.enable_update_check(popup=lambda text: messagebox.askyesno("ProtoProbe update", text, parent=app))
    app.mainloop()
