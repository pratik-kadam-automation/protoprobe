"""where.py -- "where is ...?": finds a button, tab, box or menu entry among the ones the running app really has (collect), so the answer cannot point to a place that does not exist. Logic only needs the list."""
import difflib
import re
from collections import namedtuple

import help_content

Place = namedtuple("Place", "text key")                   # key: the screen, or "menu:Help"
KINDS = ("TButton", "TCheckbutton", "TRadiobutton", "TLabelframe", "TMenubutton")
ASKING = set("where which how use find open see press click button tab screen page option menu located location is the a an to do i can in on of it for protoprobe app tool get go show me my you please what does mean explain about and with from "
             "has have got under inside feature function setting settings there".split())
WHERE = re.compile(r"\b(where|which (screen|button|page|tab|menu)|locat\w*|find the|how (do|can|to) .*\b(open|use)|how to use|what (is|does)|explain|what .* (for|do)|use of)\b")


def collect(app):
    """Every place of the running app, once per screen. Call it on the Tk thread."""
    found = []

    def add(text, key):
        text = re.sub(r"^[^\w?]+|^\d+\. |\s*\.\.\.$", "", str(text).replace("\n", " ")).strip()
        if re.search(r"[A-Za-z]{2}", text) and Place(text, key) not in found:
            found.append(Place(text, key))

    def walk(widget, key):
        for child in widget.winfo_children():
            kind = child.winfo_class()
            if kind in KINDS:
                add(child.cget("text"), key)
            if kind == "TMenubutton" and str(child.cget("menu")):
                add(child.cget("text"), key)
                items = child.nametowidget(child.cget("menu"))
                for j in range((items.index("end") or 0) + 1):
                    if items.type(j) != "separator":
                        add(items.entrycget(j, "label"), key)
            elif kind == "TNotebook":
                for tab in child.tabs():
                    add(child.tab(tab, "text"), key)
            walk(child, key)
    for key, screen in app.screens.items():
        walk(screen, key)
    bar = app.nametowidget(app["menu"])
    for i in range(bar.index("end") + 1):
        if bar.type(i) == "cascade":
            menu = app.nametowidget(bar.entrycget(i, "menu"))
            for j in range((menu.index("end") or 0) + 1):
                if menu.type(j) != "separator":
                    add(menu.entrycget(j, "label"), "menu:" + bar.entrycget(i, "label"))
    return found


def title(key):
    return "Publish from this laptop" if key == "output" else help_content.SCREENS[key]["title"]


def route(key):
    """How to reach a screen from the sidebar: 'Files and logs > Log lab'."""
    if key.startswith("menu:"):
        return f"{key[5:]} menu (top left)"
    for name, group in help_content.MENU_GROUPS:
        if key in group and key not in help_content.HIDDEN_TABS:
            return title(key) if name == title(key) or len([k for k in group if k not in help_content.HIDDEN_TABS]) == 1 and key != "commission" else f"{name} > {title(key)}"
    return title(key) if key not in help_content.HIDDEN_TABS else "Commission machine > step 5 Deploy"


def _words(text):
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z0-9]+", text.lower().replace("don't", "dont"))]


def asks(question):
    return bool(WHERE.search(question.lower()))


def find(question, places, limit=4):
    """-> the places whose own words hold every telling word of the question, best first. A mistyped word of five letters or more is allowed for."""
    asked = [w for w in _words(question) if w not in ASKING]
    if not asked or not places:
        return []
    vocabulary = {w for p in places for w in _words(p.text)}
    asked = {w if w in vocabulary or len(w) < 5 else (difflib.get_close_matches(w, vocabulary, 1, 0.8) or [w])[0] for w in asked}
    hits = []
    for p in places:
        own = set(_words(p.text))
        rest = asked - own
        if rest == asked or rest - set(_words(title(p.key) if not p.key.startswith("menu:") else p.key[5:])):
            continue
        extra = own - asked - ASKING
        hits.append((len(extra) + 0.5 * len(rest), p.key in help_content.HIDDEN_TABS, len(hits), p))
    hits.sort()
    return [h[3] for h in hits if h[0] <= hits[0][0] + 1][:limit]


def screen_text(key):
    """What a screen is for, how to get there and its steps, from the same help as F1."""
    s = help_content.SCREENS[key]
    return "\n".join([title(key), s["summary"], f"Where: {route(key)}"] + [f"{i}. {t}" for i, t in enumerate(s["steps"], 1)] + [f"Note: {t}" for t in s["watch"][:2]])


def place_text(places):
    return "\n".join(f"{p.text}:  {route(p.key)}" for p in places)
