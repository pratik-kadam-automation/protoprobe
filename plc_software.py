"""plc_software.py -- which maker's software a PLC or a project file needs, and whether it is installed on this laptop. Reads Windows' own list of installed programs; starts and changes nothing.
Only families in NEEDS are answered; any other PLC is "not in the list", never a guess."""
import os
import re

TIA = "TIA Portal"
NEEDS = (  # (words that name the PLC family, software that opens it, to know)
    (r"fx5|iq-?f\b|iq-?r\b|\br(?:04|08|16|32|120)(?:en)?cpu", ("GX Works3",), ""),
    (r"\bfx ?[123]|\bq\d\d|\bq series|\bl\d\dcpu|\bl series|melsec-?[ql]", ("GX Works2",), "An old project may have been made with GX Developer; GX Works2 opens those too."),
    (r"s7-? ?1[25]00|\bet ?200sp", (TIA,), "The TIA Portal version must be at least the one the project was made with."),
    (r"s7-? ?[34]00", ("STEP 7 V5.x", TIA), "The program was made in one of the two: a .s7p project needs STEP 7 V5.x, an .apNN project needs TIA Portal."),
    (r"s7-? ?200 ?smart", ("STEP 7-Micro/WIN SMART",), ""),
    (r"s7-? ?200\b(?! ?smart)", ("STEP 7-Micro/WIN",), ""),
    (r"compactlogix|controllogix", ("Studio 5000 / RSLogix 5000",), ""), (r"micrologix|slc ?500", ("RSLogix 500",), ""), (r"micro ?8[0-9]{2}", ("Connected Components Workbench",), ""),
    (r"\bcp1|\bcj[12]|\bcs1", ("CX-Programmer",), ""), (r"\bnx1|\bnx7|\bnj[1-9]", ("Sysmac Studio",), ""),
)
FOUND = (  # how the programs call themselves in Windows
    ("GX Works3", r"^GX Works3\b"), ("GX Works2", r"^GX Works2\b"), ("GX Developer", r"^GX Developer\b"), ("STEP 7 V5.x", r"^SIMATIC\s+STEP 7( V5\.\d.*)?$"), ("STEP 7-Micro/WIN SMART", r"Micro/?WIN SMART"),
    ("STEP 7-Micro/WIN", r"Micro/?WIN(?!.*SMART)"), ("Studio 5000 / RSLogix 5000", r"Studio 5000|RSLogix 5000"), ("RSLogix 500", r"RSLogix 500\b"), ("Connected Components Workbench", r"Connected Components Workbench"),
    ("CX-Programmer", r"CX-(Programmer|One)"), ("Sysmac Studio", r"Sysmac Studio"), ("WPLSoft", r"WPLSoft"), ("ISPSoft", r"ISPSoft"), ("CODESYS", r"^CODESYS"), ("TwinCAT 3", r"TwinCAT 3"), ("XG5000", r"XG5000"),
    ("EcoStruxure Control Expert / Unity Pro", r"Control Expert|Unity Pro"), ("EcoStruxure Machine Expert - Basic", r"Machine Expert.*Basic"))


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
                number = lambda v: [int(x) for x in re.findall(r"\d+", v)]
                if software not in out or number(version) > number(out[software]):
                    out[software] = version
                break
    return dict(sorted(out.items()))


def for_plc(model):
    """(software names, to know) or None when the family is not in the list."""
    return next(((need, note) for rx, need, note in NEEDS if re.search(rx, model, re.I)), None)


def have(software, here):
    """What to say about one needed program."""
    got = [n + (f" ({v})" if v else "") for n, v in here.items() if n == software or n.startswith(software + " V")]
    return "installed: " + ", ".join(got) if got else "NOT installed on this laptop"


def have_tia(wanted, here):
    """For a project made with TIA Portal `wanted` (16.0)."""
    got = sorted(float(n.rsplit("V", 1)[1]) for n in here if n.startswith(TIA + " V"))
    if wanted in got:
        return "that version is installed"
    newer = [v for v in got if v > wanted]
    if newer:
        return f"that version is NOT installed; V{newer[0]:g} is, and would upgrade a copy"
    return "NOT installed" + (f"; V{got[-1]:g} is older and cannot open it" if got else "")


def have_file(name, here):
    """Installed or not, for a project file's ending; '' when that cannot be said."""
    ext = os.path.splitext(name.lower())[1].lstrip(".") or name.lower().lstrip(".")
    m = re.fullmatch(r"z?ap(\d\d)(?:_(\d))?", ext)
    if m:
        return have_tia(float(f"{m[1]}.{m[2] or 0}"), here)
    need = {"gx3": "GX Works3", "gxw": "GX Works2", "gpj": "GX Developer", "s7p": "STEP 7 V5.x", "smart": "STEP 7-Micro/WIN SMART", "mwp": "STEP 7-Micro/WIN", "acd": "Studio 5000 / RSLogix 5000", "rss": "RSLogix 500",
            "ccwsln": "Connected Components Workbench", "cxp": "CX-Programmer", "smc2": "Sysmac Studio", "dvp": "WPLSoft", "tsproj": "TwinCAT 3", "xgwx": "XG5000"}.get(ext)
    return have(need, here) if need else ""
