"""appearance.py -- the two look-and-feel choices that are not a colour scheme: the window's see-through level and the typeface.

Transparency is the whole WINDOW's opacity (Tk's -alpha: what is behind shows through the window, text included), 50 to 100 percent. It needs a desktop
that supports it (Windows does; some Linux setups without a compositor ignore it). Tk cannot blur what is behind, so this is "see-through", not frosted.
The typeface is changed live on the shared named fonts and on every ttk style; headings drawn with their own font follow after the next start.
Both are remembered in prefs.json.
"""
import tkinter as tk
from tkinter import font as tkfont

import themes
import ui_style

MIN_OPACITY, MAX_OPACITY = 0.5, 1.0
# typefaces offered when they are installed on this PC (the first one found is the default); Segoe UI comes with Windows
FONT_CHOICES = ["Segoe UI", "Inter", "Geist", "Calibri", "Arial", "Verdana", "Tahoma", "Trebuchet MS", "DejaVu Sans", "Liberation Sans", "Noto Sans", "Ubuntu"]
NAMED_FONTS = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont", "TkTooltipFont", "TkSmallCaptionFont", "TkIconFont")


def clamp_opacity(value):
    """A number between 0.5 and 1.0; anything else (text, nothing, NaN) is fully opaque."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return MAX_OPACITY
    if v != v:
        return MAX_OPACITY
    return round(min(MAX_OPACITY, max(MIN_OPACITY, v)), 2)


def apply_opacity(root, value):
    """Set the window's opacity; returns the value used. A desktop that refuses is ignored (the app must still start)."""
    v = clamp_opacity(value)
    try:
        root.attributes("-alpha", v)
    except tk.TclError:
        pass
    return v


def installed_fonts(root):
    have = {f.lower() for f in tkfont.families(root)}
    return [f for f in FONT_CHOICES if f.lower() in have]


def apply_font(root, family):
    """Use `family` for the shared fonts and every ttk style; returns the family used (an unknown one keeps the current)."""
    if not family or family.lower() not in {f.lower() for f in tkfont.families(root)}:
        return themes.FONT_FAMILY
    themes.FONT_FAMILY = ui_style.FONT = family
    for name in NAMED_FONTS:
        try:
            tkfont.nametofont(name, root=root).configure(family=family)
        except tk.TclError:
            pass
    return family
