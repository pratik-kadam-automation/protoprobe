"""software_steps.py -- the clicks in the PLC maker's software to connect, read the program out and export it. Text only: the engineer clicks, the AI connector passes the steps on.
Each guide names its sources, and what was not confirmed in a maker's document. No step writes to a PLC; where a setting in the PLC is needed the text says what it can stop."""
import collections
import re

import ask

Guide = collections.namedtuple("Guide", "steps know sources")
TASKS = {"connect": "Connect the software to the PLC", "read_program": "Read the program out of the PLC", "export": "Export program, comments and tags as files", "pdf": "Print the program as a PDF",
         "allow_reading": "The setting in the PLC that lets ProtoProbe read"}
GX, TIA = "GX Works3", "TIA Portal"
READ_IN = "Put the files in the machine's folder. In ProtoProbe: Project files > choose the folder > Read selected files."
_SCRIBD = "GX Works3 Operating Manual SH-081215, in a public copy: https://www.scribd.com/document/541992031/GX-Works3-Ver1-Operating-Manual-SH-NA-081215-Y-12-19"
_EMQX = "EMQX, FX5U guide (third party): https://docs.emqx.com/en/neuron/latest/configuration/south-devices/mitsubishi-3e/fx5u.html"
_OWN_GX = "the words in the windows of GX Works3 1.123"
_OWN_TIA = "the words in the windows of TIA Portal V19"
_TAGS = "Siemens, Exporting PLC tags: https://docs.tia.siemens.cloud/r/en-us/v20/declaring-plc-tags/editing-plc-tag-tables/exporting-and-importing-plc-tags/exporting-plc-tags"
_ET200 = "Siemens ET 200SP system manual, reading out the configuration: https://cache.industry.siemens.com/dl/files/293/58649293/att_863460/v1/et200sp_system_manual_en-US_en-US.pdf"


def _topic(title):
    return list(next(t[3] for t in ask.TOPICS if t[0] == title))


GUIDES = {
    (GX, "connect"): Guide((
        "Laptop IP: first three numbers like the PLC's, the last one different.",
        "In GX Works3: Online > Specify Connection Destination.",
        "One cable straight from laptop to PLC: CPU Module Direct Coupled Setting > Ethernet > Ethernet Port Direct Connection.",
        "Through a switch: the other connection method, then 'Connection via HUB' and the PLC's IP address. Use this one whenever there is a switch in between.",
        "Press Connection Test. It must say that it connected."), "GX Works3 uses its own connection here. The SLMP setting of the PLC (allow_reading) is only for ProtoProbe and gateways: it does not make this test pass or fail.", (_EMQX, _OWN_GX)),
    (GX, "read_program"): Guide((
        "First do the steps of 'connect'. The connection test must pass.",
        "Online > Read from PLC. Check the word READ. 'Write to PLC' would replace the program in the machine.",
        "Select All, then Execute.",
        "Save the project under a new name in the machine's folder."), "If it asks for a password or security key, only the machine's owner or maker can give it.", (_EMQX, _OWN_GX)),
    (GX, "export"): Guide((
        "Program: open the ladder, then Edit > Export to File. This makes a CSV. Do it for each program.",
        "Comments: in the navigation tree right-click the device comment > Export to File.",
        "Global labels: open the label list, right-click in it > Export to File.",
        READ_IN), "The program export refuses programs that use labels, call functions or function blocks, have inline structured text, or are not converted yet. Then use comments, labels and the PDF.", (_SCRIBD,)),
    (GX, "pdf"): Guide(("Project > Print.", "Choose ladder, device comments and the list of used devices.", "Printer: Microsoft Print to PDF. Save it in the machine's folder.", READ_IN), "",
                       ("PLCcode.ai (third party): https://plccode.ai/how-to-print-or-export-the-program-in-gx-works",)),
    (GX, "allow_reading"): Guide(tuple(_topic("Mitsubishi does not connect")), "Writing to the PLC and its restart can stop the machine: the machine's owner decides.", ("ProtoProbe's own help",)),
    (TIA, "connect"): Guide((
        "Laptop IP: first three numbers like the PLC's, the last one different.",
        "In TIA Portal: Online > Accessible devices.",
        "Type of the PG/PC interface: PN/IE. PG/PC interface: the laptop's network adapter.",
        "Start search. The PLC appears with its type and address.",
        "Nothing found: check cable and adapter, then in ProtoProbe ask why it does not connect."), "TIA Portal does not need PUT/GET. That setting (allow_reading) is only for ProtoProbe and gateways.",
        ("Siemens, Displaying accessible devices: https://docs.tia.siemens.cloud/r/en-us/v20/using-online-and-diagnostics-functions/displaying-accessible-devices",)),
    (TIA, "read_program"): Guide((
        "Create a new empty project in the machine's folder. Stay offline: the command is grey while online.",
        "Select the project in the tree. Online > Upload device as new station (hardware and software).",
        "Choose the interface, Start search, select the PLC, then upload.",
        "Save the project. 'Download to device' is the other direction: it would replace the program in the machine."),
        "The TIA Portal version must know the CPU's firmware. A protected PLC asks for its read password: only the owner or maker can give it.",
        (_ET200, "Siemens entry 97554052, as found by search: https://support.industry.siemens.com/cs/document/97554052/", "being offline: Siemens forum", _OWN_TIA)),
    (TIA, "export"): Guide((
        "Project tree > PLC tags > Show all tags.",
        "Press Export in the table. Path of export file: choose a name, type *.xlsx. Save, then OK.",
        "This has the I, Q and M tags, not the values inside data blocks (DB).",
        "Data blocks: select them, right-click > Generate source from blocks, and keep the .db file. ProtoProbe does not read that file: print the block as PDF, or type its addresses.",
        READ_IN), "A DB address can be read only when 'Optimized block access' is off for that block.", (_TAGS, "PLCcode.ai (third party): https://plccode.ai/how-to-print-or-export-the-program-in-tia-portal", _OWN_TIA)),
    (TIA, "pdf"): Guide(("Select the PLC's program blocks in the tree.", "Project > Print. Printer: Microsoft Print to PDF.", "Save it in the machine's folder.", READ_IN), "",
                        ("PLCcode.ai (third party): https://plccode.ai/how-to-print-or-export-the-program-in-tia-portal", _OWN_TIA)),
    (TIA, "allow_reading"): Guide((*_topic("PUT/GET on a Siemens PLC"), "And for each data block:", *_topic("Optimized block access")), "", ("ProtoProbe's own help",)),
}


def find(software, task):
    """The guide, or None. 'TIA Portal V19' counts as TIA Portal."""
    name = next((s for s in (GX, TIA) if software.strip().lower().startswith(s.lower())), None)
    return GUIDES.get((name, task))


def own_connection(question):
    """A connection of the PLC software itself is asked about: its steps come first, since ProtoProbe's help is about reading by ProtoProbe and gateways. '' otherwise."""
    q = question.lower()
    name = GX if re.search(r"gx ?works ?3", q) else TIA if re.search(r"\btia\b", q) else ""
    if not name or not re.search(r"connect|communicat|online|accessible|not found|find", q):
        return ""
    return text(name, "connect") + "\n\nWhat follows is for reading by ProtoProbe or a gateway, not for this connection:"


def text(software, task):
    g, n, out = find(software, task), 0, [f"{TASKS[task]}, in {software}:"]
    for s in g.steps:
        numbered = s[:2].rstrip(".").isdigit()
        if g.sources == ("ProtoProbe's own help",):
            out.append(s)
        else:
            n += 1
            out.append(s if numbered else f"{n}. {s}")
    if g.know:
        out.append("To know: " + g.know)
    return "\n".join(out + ["Sources: " + "; ".join(g.sources), "ProtoProbe did not try these clicks on a PLC. If a menu looks different, trust the screen and ask for a screenshot."])
