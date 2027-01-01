"""plc_software.py -- which maker's software a PLC or a project file needs, from which version, and whether it is installed on this laptop.
Reads Windows' own list of installed programs and the common Start menu. Starts a program only through start(), which the AI connector calls after the engineer pressed Open.
Every row has the key of its source (SOURCES). A row without one is general knowledge and the answer says so. A PLC that is in no row gets no answer, never a guess. No version may be added without a source."""
import os
import re
import subprocess

import comm_faults

TIA = "TIA Portal"
GX3, GX2, STUDIO = "GX Works3", "GX Works2", "Studio 5000 / RSLogix 5000"
SOURCES = {  # key: (what, link). "(third party)" = not the PLC maker's own page.
    "gx3": ("Mitsubishi, GX Works3 product page", "https://www.mitsubishielectric.com/fa/sg_en/products/cnt/plceng/smerit/gx_works3/index.html"),
    "gx3min": ("Mitsubishi FAQ 22327: lowest GX Works3 version that simulates this CPU", "https://fa-faq.mitsubishielectric.com/faq/show/22327"),
    "gx2": ("Mitsubishi, GX Works2 supported CPUs", "https://www.mitsubishielectric.com/fa/products/cnt/plceng/smerit/gx_works2/support/index.html"),
    "gx2fx3g": ("Mitsubishi FAQ 24922, FX3G / FX3GC", "https://fa-faq.mitsubishielectric.com/faq/show/24922"),
    "tiav19": ("Siemens, TIA Portal V19 technical slides and firmware table, as found by search", "https://support.industry.siemens.com/cs/document/109821307/sales-and-delivery-release-of-tia-portal-v19"),
    "s71200v46": ("Siemens entry 109814248, S7-1200 firmware V4.6, as found by search", "https://support.industry.siemens.com/cs/document/109814248/firmware-v4-6-for-s7-1200-available"),
    "s71500v30": ("Siemens entry 109814899, firmware V3.0 with TIA Portal V18, as found by search", "https://support.industry.siemens.com/cs/document/109814899/"),
    "tiav16": ("Siemens, TIA Portal V16 webinar, as found by search", "https://assets.new.siemens.com/siemens/assets/api/uuid:1e811298-01a7-4194-8d1f-55d19c64dd93/version:1583828464/webinar-tia-v16-documentacion.pdf"),
    "tiav17": ("Siemens, TIA Portal V17 technical highlights, as found by search", "https://assets.new.siemens.com/siemens/assets/api/uuid:1dbdbf0e-eb1c-429b-b043-2e78e818d8b2/v17-launch-webinar-tia-portal-v17-technical-highlights.pdf"),
    "g2": ("Siemens entry 109988346, S7-1200 G2, as found by search", "https://support.industry.siemens.com/cs/document/109988346/product-delivery-release-communication-modules-for-simatic-s7-1200-g2"),
    "logo": ("Siemens entry 109826554, LOGO! 8.4", "https://support.industry.siemens.com/cs/document/109826554/"),
    "omron": ("Omron FAQ, software required for each PLC", "https://omronelectronicsllc.freshdesk.com/en/support/solutions/articles/150000213389-faq-software-required-for-each-plc"),
    "sysmac": ("Omron, Sysmac Studio version history", "https://www.ia.omron.com/product/tool/454/sysmac-studio/e1_doc.html"),
    "delta": ("Delta FAQ 326", "https://www.deltaww.com/en-US/FAQ/326"), "delta2": ("Delta, ISPSoft", "https://www.deltaww.com/en-US/products/PLC-Programmable-Logic-Controllers/3598"),
    "m221": ("Schneider FAQ FA404219", "https://www.se.com/ca/en/faqs/FA404219/"), "se": ("Schneider, PLC and PAC software", "https://www.productinfo.schneider-electric.com/nadigest/5c51d645347bdf0001f1f280/Master/17727_MAIN%20(bookmap)_0000053412.xml/$/PLCAndPACSoftware-EBAE3717"),
    "logix": ("Rockwell, controller firmware and Logix Designer", "https://www.rockwellautomation.com/en-id/docs/technical/logix5000/_online/1756-um900/controllogix-5590-controller-user-manual-ditamap/connect-to-the-controller/controller-firmware-and-logix-designer-application.html"),
    "logixmin": ("Rockwell 5069-RM001, lowest versions", "https://literature.rockwellautomation.com/idc/groups/literature/documents/rm/5069-rm001_-en-p.pdf"),
    "ccw": ("Rockwell, Connected Components Workbench", "https://ab.rockwellautomation.com/Drives/Software/Connected-Components-Workbench-Software"),
    "abb": ("ABB, AC500 engineering", "https://new.abb.com/plc/automationbuilder/plcs"), "fatek": ("FATEK FBs catalogue, copy of a distributor", "https://www.logicbus.com.mx/pdf/catalogos/FBs_PLC_Catalog_en.pdf"),
    "inovance": ("Inovance H1U catalogue", "https://pdf.directindustry.com/pdf/shenzhen-inovance-technology-co-ltd/h1u-series-plc-economical-simple-to-use/66436-982849.html"),
    "inovance2": ("Inovance, PLCs and HMIs", "https://inovance.eu/products/plcs-hmis"), "ls": ("LS Electric XG5000 manuals at AutomationDirect", "https://cdn.automationdirect.com/static/helpfiles/ls_plc/content/D_MoreInformation/UserManuals.htm"),
    "keyence": ("KEYENCE, KV STUDIO", "https://www.keyence.com/products/controls/plc-building-block-type/kv-8000/models/kv-h1g-dl/"),
    "panasonic": ("Panasonic, Control FPWIN Pro7", "https://industry.panasonic.com/global/en/products/fasys/plc/software/fpwinpro7"),
    "vision": ("Unitronics, VisiLogic", "https://www.unitronicsplc.com/software-visilogic-for-programmable-controllers/"), "unistream": ("Unitronics, UniLogic", "https://www.unitronicsplc.com/software-unilogic-for-programmable-controllers-2/"),
    "click": ("AutomationDirect, CLICK", "https://www.automationdirect.com/clickplcs"), "productivity": ("AutomationDirect, Productivity Suite history", "https://www.automationdirect.com/productivity/software/softwarewhatsnew"),
    "beckhoff": ("Beckhoff, automation", "https://www.beckhoff.com/en-en/products/automation/"), "wago": ("WAGO, software", "https://www.wago.com/au/automation-technology/discover-software/codesys-v3"),
    "phoenix": ("Phoenix Contact, PLC programming", "https://www.phoenixcontact.com/en-us/products/software/plc-programming"),
    "xinje": ("Xinje XD / XL / XG software manual", "https://cdn-en.xinje.com/2026/Updated%20manual/XD%20XL%20XG%20Series%20Programmable%20Controller%20User%20Manual%20(Software%20Section)%20(V3.8.0)%20(PD03%2020250717%201.4.1).pdf"),
    "haiwell": ("Haiwell FAQ", "https://en.haiwell.com/faq/list-316-4.html"), "wecon": ("Wecon PLC Editor2 page (third party)", "https://365manuals.blogspot.com/2024/12/wecon-plc-editor-2-download-free-new-version-2024.html"),
}
NEEDS = (  # (words that name the PLC family, software that opens it, to know, source key). First fit wins.
    (r"nx-era|cpx-e|codesys", ("CODESYS",), "With the maker's device package for this PLC.", "festo"),
    (r"fx5|iq-?f\b|iq-?r\b|\br(?:04|08|16|32|120)(?:en)?cpu|melsec mx|\bmx controller", (GX3,), "", "gx3"),
    (r"\bfx ?3gc?\b", (GX2,), "An old project may have been made with GX Developer; GX Works2 opens those too.", "gx2fx3g"),
    (r"\bq(?:03|04|06|13|26)udv", (GX2,), "", "gx2"),
    (r"\bfx ?[123]|\bq\d\d|\bq series|\bl\d\dcpu|\bl series|melsec-?[ql]", (GX2,), "An old project may have been made with GX Developer; GX Works2 opens those too.", ""),
    (r"s7-? ?1[25]00|\bet ?200sp", (TIA,), "The TIA Portal version must fit the CPU's firmware, and be at least the one the project was made with.", "tiav19"),
    (r"s7-? ?[34]00", ("STEP 7 V5.x", TIA), "The program was made in one of the two: a .s7p project needs STEP 7 V5.x, an .apNN project needs TIA Portal.", ""),
    (r"s7-? ?200 ?smart", ("STEP 7-Micro/WIN SMART",), "", ""), (r"s7-? ?200\b(?! ?smart)", ("STEP 7-Micro/WIN",), "", ""), (r"\blogo\b", ("LOGO!Soft Comfort",), "", "logo"),
    (r"compactlogix|controllogix|\b1756-l|\b5069-l|\b1769-l", (STUDIO,), "The first number of the software's version must be the same as the controller's firmware: firmware 32 needs version 32.", "logix"),
    (r"micrologix|slc ?500", ("RSLogix 500",), "", "ccw"), (r"micro ?8[0-9]{2}", ("Connected Components Workbench",), "", "ccw"),
    (r"\bcp[12]|\bcj[12]|\bcs1|omron c[pjs]\b", ("CX-Programmer",), "", "omron"), (r"\bnx(?:1|7|-)|\bnj[1-9-]|\bny5|omron n[xjy]\b", ("Sysmac Studio",), "", "omron"),
    (r"\bdvp", ("ISPSoft", "WPLSoft"), "Delta: ISPSoft is for all DVP types. A .dvp project was made with WPLSoft.", "delta"), (r"\bas[23]\d\d|\bah ?5|delta a[sh]\b", ("ISPSoft",), "", "delta2"),
    (r"\b(?:tm)?221\b|\bm221|tm221", ("EcoStruxure Machine Expert - Basic",), "A free download of Schneider.", "m221"), (r"m2[45]1|tm2[45]1|m262|tm262", ("EcoStruxure Machine Expert",), "", "se"),
    (r"m340|m580|modicon (?:premium|quantum|momentum)", ("EcoStruxure Control Expert / Unity Pro",), "", "se"),
    (r"ac500", ("Automation Builder",), "", "abb"), (r"fatek|\bfbs\b", ("WinProladder",), "", "fatek"), (r"\bh[01]u\b", ("AutoShop",), "", "inovance"),
    (r"\bh[235][us]\b", ("AutoShop", "InoProShop"), "Inovance names both for its small PLCs; the page does not say which one for this type.", "inovance2"), (r"\bxg[kbir]\b|\bx[be][cm]-", ("XG5000",), "", "ls"),
    (r"\bkv-?\w*\d{2,4}|\bkv nano", ("KV STUDIO",), "", "keyence"), (r"\bfp(?:0h|0r|7|-?x|-?xh|2|sigma)\b", ("Control FPWIN Pro7", "Control FPWIN GR7"), "Panasonic names Pro7 for all FP types (FP7: CPUs without encryption). A project opens in the one it was made with.", "panasonic"),
    (r"unistream", ("UniLogic",), "", "unistream"), (r"unitronics|\bsamba\b|vision ?\d{2,4}|\bv(?:130|230|350|570|700|1040|1210)\b", ("VisiLogic",), "", "vision"),
    (r"\bclick\b", ("CLICK Programming Software",), "", "click"), (r"productivity ?\d?|\bp[123]-?000\b", ("Productivity Suite",), "Productivity2000 needs 2.0, P3-622 needs 3.4, P1000 modules need 3.5 or later.", "productivity"),
    (r"twincat|beckhoff|\bcx\d{4}", ("TwinCAT 3",), "", "beckhoff"), (r"pfc[12]00|wago", ("e!COCKPIT", "CODESYS"), "WAGO names both for the PFC200: the project opens in the one it was made with.", "wago"),
    (r"plcnext|\baxc ?f", ("PLCnext Engineer",), "", "phoenix"), (r"xinje|\bx[dlg][35ehm]?\b", ("XDPPro",), "", "xinje"), (r"haiwell", ("HaiwellHappy",), "", "haiwell"),
    (r"\blx[56]", ("Wecon PLC Editor2",), "", "wecon"), (r"\blx[123]", ("Wecon PLC Editor",), "", "wecon"),
    (r"fc6a", ("WindLDR",), "", "idec"), (r"b&r|\bx20\b", ("Automation Studio",), "", "br"), (r"easye4", ("easySoft",), "", "eaton"), (r"kinco|\bk[256]\d\d\b", ("KincoBuilder",), "", "kinco"),
    (r"horner|\bxl4\b", ("Cscape",), "", "horner"), (r"sph\d{3,4}|micrex", ("SX-Programmer",), "", "fuji"),
)
FIRMWARE = (  # (family, firmware, lowest TIA Portal, source key): the pairs that were found, not a full list
    ("s7-1200 g2", (1, 0), 20.0, "g2"), ("s7-1200", (4, 4), 16.0, "tiav16"), ("s7-1200", (4, 5), 17.0, "tiav17"), ("s7-1200", (4, 6), 18.0, "s71200v46"),
    ("s7-1500", (2, 8), 16.0, "tiav16"), ("s7-1500", (2, 9), 17.0, "tiav17"), ("s7-1500", (3, 0), 18.0, "s71500v30"), ("s7-1500", (3, 1), 19.0, "tiav19"))
LOWEST = (  # (words in the model, software, lowest version, source key)
    (r"fx5uj", GX3, "1.065T", "gx3min"), (r"fx5s", GX3, "1.085P", "gx3min"), (r"fx5uc?", GX3, "1.025B", "gx3min"), (r"\bq(?:03|04|06|13|26)udv", GX2, "1.98C", "gx2"),
    (r"1756-l8[124]e", STUDIO, "29", "logixmin"), (r"1756-l8[35]e", STUDIO, "28", "logixmin"), (r"5069-l3(?:20er|40erm)\b", STUDIO, "28", "logixmin"), (r"logo.*8\.4|6ed1052-\w+-0ba2", "LOGO!Soft Comfort", "8.4", "logo"))
FOUND = (  # how the programs call themselves in Windows. Seen: Mitsubishi and Siemens. The others: the product's own name
    ("GX Works3", r"^GX Works3\b"), ("GX Works2", r"^GX Works2\b"), ("GX Developer", r"^GX Developer\b"), ("STEP 7 V5.x", r"^SIMATIC\s+STEP 7( V5\.\d.*)?$"), ("STEP 7-Micro/WIN SMART", r"Micro/?WIN SMART"),
    ("STEP 7-Micro/WIN", r"Micro/?WIN(?!.*SMART)"), ("LOGO!Soft Comfort", r"LOGO! ?Soft ?Comfort"), (STUDIO, r"Studio 5000|RSLogix 5000"), ("RSLogix 500", r"RSLogix 500\b"), ("Connected Components Workbench", r"Connected Components Workbench"),
    ("CX-Programmer", r"CX-(Programmer|One)"), ("Sysmac Studio", r"Sysmac Studio"), ("WPLSoft", r"WPLSoft"), ("ISPSoft", r"ISPSoft"), ("CODESYS", r"^CODESYS"), ("TwinCAT 3", r"TwinCAT 3"), ("XG5000", r"XG5000"),
    ("EcoStruxure Control Expert / Unity Pro", r"Control Expert|Unity Pro"), ("EcoStruxure Machine Expert - Basic", r"Machine Expert.*Basic"), ("EcoStruxure Machine Expert", r"Machine Expert(?!.*Basic)"), ("Automation Builder", r"^(ABB )?Automation Builder"),
    ("WinProladder", r"WinProladder"), ("AutoShop", r"^AutoShop"), ("InoProShop", r"InoProShop"), ("KV STUDIO", r"^KV STUDIO"), ("Control FPWIN Pro7", r"FPWIN Pro"), ("Control FPWIN GR7", r"FPWIN GR"), ("UniLogic", r"^UniLogic"), ("VisiLogic", r"VisiLogic"),
    ("CLICK Programming Software", r"^CLICK (Programming|PLC)"), ("Productivity Suite", r"Productivity Suite"), ("e!COCKPIT", r"e!COCKPIT"), ("PLCnext Engineer", r"PLCnext Engineer"), ("XDPPro", r"XDPPro"), ("HaiwellHappy", r"Haiwell ?Happy"),
    ("Wecon PLC Editor2", r"PLC Editor ?2"), ("Wecon PLC Editor", r"Wecon PLC Editor(?! ?2)"), ("WindLDR", r"WindLDR"), ("Automation Studio", r"^(B&R )?Automation Studio"), ("easySoft", r"^easySoft"), ("KincoBuilder", r"KincoBuilder"),
    ("Cscape", r"^Cscape"), ("SX-Programmer", r"SX-Programmer"))


def programs():
    """[(name, version)] from Windows, or [] on another system."""
    try:
        import winreg
    except ImportError:
        return []
    out = []
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_CURRENT_USER, 0)):
        try:
            base = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with base:
            for i in range(winreg.QueryInfoKey(base)[0]):
                try:
                    with winreg.OpenKey(base, winreg.EnumKey(base, i)) as k:
                        name = str(winreg.QueryValueEx(k, "DisplayName")[0]).strip()
                        try:
                            version = str(winreg.QueryValueEx(k, "DisplayVersion")[0]).strip()
                        except OSError:
                            version = ""
                        out.append((name, version))
                except OSError:
                    pass
    return out


def installed(listed=None):
    """{software: newest version or ''}; TIA Portal once per version: 'TIA Portal V19'."""
    out = {}
    for name, version in programs() if listed is None else listed:
        m = re.fullmatch(r"(?:Siemens\s+)?Totally Integrated Automation Portal V(\d+(?:\.\d)?)(?: -\s+TIA Portal Single SetupPackage.*)?", name)
        if m:
            out[f"{TIA} V{m[1]}"] = ""
            continue
        for software, rx in FOUND:
            if re.search(rx, name):
                if software not in out or _number(version) > _number(out[software]):
                    out[software] = version
                break
    return dict(sorted(out.items()))


def for_plc(model):
    """(software names, to know, source key) or None when the family is not in the list."""
    return next(((need, note, source) for rx, need, note, source in NEEDS if re.search(rx, model, re.I)), None)


def source_text(key):
    """'what: link' of a source key; the keys of comm_faults count too."""
    if not key:
        return "general knowledge, no page was checked"
    what, link = SOURCES.get(key) or comm_faults.SOURCES[key]
    return f"{what}: {link}"


def _number(version):
    return [int(x) for x in re.findall(r"\d+", version)]


def version_lines(model, firmware, here):
    """[sentence]: which version this model or firmware needs, and if the one on this laptop is enough. Only from the tables."""
    out, tia = [], (for_plc(model) or ((),))[0] == (TIA,)
    m = re.search(r"(\d+)[.,](\d+)", firmware) or re.search(r"\d+", firmware)
    if tia:
        family = "s7-1200 g2" if re.search(r"1200.*\bg2\b", model, re.I) else "s7-1500" if re.search("1500", model) else "s7-1200" if re.search("1200", model) else ""
        pairs = [(fw, v, key) for f, fw, v, key in FIRMWARE if f == family]
        known = "; ".join(f"firmware V{fw[0]}.{fw[1]} needs TIA Portal V{v:g}" for fw, v, _k in pairs)
        asked = tuple(int(x) for x in m.groups()) if m and m.groups() else None
        hit = next((p for p in pairs if p[0] == asked), None) or (pairs[0] if family == "s7-1200 g2" and asked is None else None)
        if hit:
            out.append(f"Firmware V{hit[0][0]}.{hit[0][1]} needs TIA Portal V{hit[1]:g} or newer. On this laptop: {have_tia(hit[1], here, project=False)}. Source: {source_text(hit[2])}")
        elif pairs:
            out.append(("This firmware is not in ProtoProbe's list. " if asked else "The version depends on the CPU's firmware. Read it on the CPU's label, or in TIA Portal: Online > Accessible devices. ") + "Known: " + known + ".")
        return out
    for rx, software, lowest, key in LOWEST:
        if re.search(rx, model, re.I):
            got = here.get(software, "")
            state = "not installed here" if software not in here else "its version here is not known" if not _number(got) else f"{got} here is enough" if _number(got)[:2] >= _number(lowest)[:2] else f"{got} here is TOO OLD"
            out.append(f"{software} {lowest} or newer: {state}. Source: {source_text(key)}")
            break
    if m and (for_plc(model) or ((),))[0] == (STUDIO,):
        out.append(f"Firmware {_number(firmware)[0]} needs Logix Designer version {_number(firmware)[0]}, the same first number. Source: {source_text('logix')}")
    return out


def have(software, here):
    """What to say about one needed program."""
    got = [n + (f" ({v})" if v else "") for n, v in here.items() if n == software or n.startswith(software + " V")]
    return "installed: " + ", ".join(got) if got else "NOT installed on this laptop"


def have_tia(wanted, here, project=True):
    """For a project made with TIA Portal `wanted` (16.0), or with project=False a CPU that needs at least it."""
    got = sorted(float(n.rsplit("V", 1)[1]) for n in here if n.startswith(TIA + " V"))
    if wanted in got:
        return "that version is installed"
    newer = [v for v in got if v > wanted]
    if newer and not project:
        return f"V{newer[0]:g} is installed, which is newer"
    if newer:
        return f"that version is NOT installed; V{newer[0]:g} is, and would upgrade a copy"
    return "NOT installed" + (f"; V{got[-1]:g} is older and {'cannot open it' if project else 'not enough'}" if got else "")


def have_file(name, here):
    """Installed or not, for a project file's ending; '' when that cannot be said."""
    ext = os.path.splitext(name.lower())[1].lstrip(".") or name.lower().lstrip(".")
    m = re.fullmatch(r"z?ap(\d\d)(?:_(\d))?", ext)
    if m:
        return have_tia(float(f"{m[1]}.{m[2] or 0}"), here)
    need = {"gx3": "GX Works3", "gxw": "GX Works2", "gpj": "GX Developer", "s7p": "STEP 7 V5.x", "smart": "STEP 7-Micro/WIN SMART", "mwp": "STEP 7-Micro/WIN", "acd": "Studio 5000 / RSLogix 5000", "rss": "RSLogix 500",
            "ccwsln": "Connected Components Workbench", "cxp": "CX-Programmer", "smc2": "Sysmac Studio", "dvp": "WPLSoft", "tsproj": "TwinCAT 3", "xgwx": "XG5000"}.get(ext)
    return have(need, here) if need else ""


# ---- opening it ----
def start_menu():
    """{name: shortcut} of the Start menu for all users: only an administrator can put something there."""
    out = {}
    for base, _dirs, files in os.walk(os.path.join(os.environ.get("ProgramData", ""), "Microsoft", "Windows", "Start Menu", "Programs") if os.environ.get("ProgramData") else ""):
        for f in files:
            if f.lower().endswith(".lnk"):
                out.setdefault(f[:-4], os.path.join(base, f))
    return out


def shortcut(software, links):
    """(name, path) of the program's entry in the Start menu, or None. 'TIA Portal' = the newest, 'TIA Portal V16' = that one."""
    if re.fullmatch(TIA + r"( V\d+(\.\d)?)?", software):
        names = [n for n in links if re.fullmatch(TIA + r" V\d+(\.\d)?", n) and (software == TIA or n == software)]
    else:
        rx = r"^SIMATIC Manager$" if software == "STEP 7 V5.x" else next((rx for s, rx in FOUND if s == software), None)
        names = [n for n in links if rx and re.search(rx, n, re.I) and not re.search(r"help|manual|uninstall|read ?me|release|licen|note|guide|tool", n, re.I)]
    best = max(names, key=lambda n: (_number(n), -len(n)), default=None)
    return (best, links[best]) if best else None


def start(path):
    """Opens it the way a double click does: Explorer starts it, so it does not get ProtoProbe's administrator rights."""
    subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"), path])
