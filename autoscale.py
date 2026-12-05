"""autoscale.py -- start the main window at a size that fits the screen, and zoom the text and controls when the window is made bigger or maximised, so nobody has to resize
by hand. Pure arithmetic here; app.enable_autoscale() in protoprobe.py applies it (opt-in from main(), so a plain App() in a test is never resized).
The zoom is Tk's own `scaling` (points -> pixels), which moves every font given in points and every size given in text units together; sizes in pixels (some dialog
geometries) do not zoom, so the zoom is capped."""

BASE_W, BASE_H = 1200, 760            # the size the screens were laid out for: zoom 1.0
MIN_ZOOM, MAX_ZOOM, STEP = 1.0, 1.35, 0.05
START_FRACTION_W, START_FRACTION_H = 0.92, 0.88
START_MAX_W, START_MAX_H = 1600, 1000


def start_geometry(screen_w, screen_h, min_w=980, min_h=620):
    """-> 'WxH+X+Y': most of the screen (capped), centred, never below the minimum size and never larger than the screen."""
    w = int(max(min_w, min(START_MAX_W, screen_w * START_FRACTION_W)))
    h = int(max(min_h, min(START_MAX_H, screen_h * START_FRACTION_H)))
    w, h = min(w, screen_w), min(h, screen_h)
    x, y = max(0, (screen_w - w) // 2), max(0, (screen_h - h) // 3)
    return f"{w}x{h}+{x}+{y}"


def zoom_for(width, height):
    """The zoom for a window of this size: how much bigger than the layout size it is, in steps, between MIN_ZOOM and MAX_ZOOM."""
    raw = min(width / BASE_W, height / BASE_H)
    raw = max(MIN_ZOOM, min(MAX_ZOOM, raw))
    return round(round(raw / STEP) * STEP, 2)


def worth_changing(current, wanted):
    """Only re-zoom for a real step, so dragging the window edge does not re-layout on every pixel."""
    return abs(wanted - current) >= STEP - 1e-9
