"""picture.py -- saves a part of ProtoProbe's own window as a PNG file. Windows only, no extra package: the window is asked to draw itself, so other
programs on the screen are never in the picture."""
import ctypes
import struct
import sys
import zlib


def png(width, height, rgb):
    """PNG bytes of 8-bit RGB rows."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    line = width * 3
    rows = b"".join(b"\x00" + rgb[i * line:(i + 1) * line] for i in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


def crop(bgrx, width, box):
    """RGB bytes of box (left, top, right, bottom) out of a BGRX picture `width` pixels wide."""
    left, top, right, bottom = box
    out = bytearray()
    for y in range(top, bottom):
        row = bgrx[(y * width + left) * 4:(y * width + right) * 4]
        rgb = bytearray((right - left) * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        out += rgb
    return bytes(out)


def _window(handle):
    """(width, height, BGRX bytes, left, top) of a whole window, drawn by itself."""
    from ctypes import wintypes as w

    class Header(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD), ("bits", w.WORD), ("compression", w.DWORD), ("image", w.DWORD),
                    ("xppm", w.LONG), ("yppm", w.LONG), ("used", w.DWORD), ("important", w.DWORD)]
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    for lib, name, result, args in ((user, "GetAncestor", w.HWND, (w.HWND, w.UINT)), (user, "GetWindowRect", w.BOOL, (w.HWND, ctypes.POINTER(w.RECT))),
                                    (user, "GetWindowDC", w.HDC, (w.HWND,)), (user, "ReleaseDC", ctypes.c_int, (w.HWND, w.HDC)),
                                    (user, "PrintWindow", w.BOOL, (w.HWND, w.HDC, w.UINT)), (gdi, "CreateCompatibleDC", w.HDC, (w.HDC,)),
                                    (gdi, "CreateCompatibleBitmap", w.HBITMAP, (w.HDC, ctypes.c_int, ctypes.c_int)), (gdi, "SelectObject", w.HGDIOBJ, (w.HDC, w.HGDIOBJ)),
                                    (gdi, "DeleteObject", w.BOOL, (w.HGDIOBJ,)), (gdi, "DeleteDC", w.BOOL, (w.HDC,)),
                                    (gdi, "GetDIBits", ctypes.c_int, (w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.UINT))):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    top = user.GetAncestor(handle, 2)
    rect = w.RECT()
    user.GetWindowRect(top, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    screen = user.GetWindowDC(top)
    memory = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
    try:
        before = gdi.SelectObject(memory, bitmap)
        drawn = user.PrintWindow(top, memory, 2)
        gdi.SelectObject(memory, before)
        header = Header(ctypes.sizeof(Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        data = ctypes.create_string_buffer(width * height * 4)
        if not drawn or gdi.GetDIBits(memory, bitmap, 0, height, data, ctypes.byref(header), 0) != height:
            raise OSError("Windows did not give the picture. Try again with the window open.")
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(top, screen)
    return width, height, data.raw, rect.left, rect.top


def stack(parts, back):
    """(width, height, RGB bytes) of (width, height, RGB bytes) pictures put under each other; narrower ones are filled up with the colour `back`."""
    width = max(w for w, _h, _rgb in parts)
    rows = []
    for w, h, rgb in parts:
        rows += [rgb[y * w * 3:(y + 1) * w * 3] + back * (width - w) for y in range(h)]
    return width, len(rows), b"".join(rows)


def save(groups, path):
    """Save parts of one window under each other. A group is a list of widgets: the smallest rectangle that holds the shown ones is one part.
    Raises OSError with words for the user."""
    if not sys.platform.startswith("win"):
        raise OSError("Saving a picture works on Windows only.")
    groups = [g for g in ([x for x in group if x.winfo_ismapped()] for group in groups) if g]
    if not groups:
        raise OSError("Nothing to save: open the screen first.")
    groups[0][0].update_idletasks()
    width, height, data, x0, y0 = _window(groups[0][0].winfo_id())
    parts = []
    for shown in groups:
        box = (max(0, min(x.winfo_rootx() for x in shown) - x0), max(0, min(x.winfo_rooty() for x in shown) - y0),
               min(width, max(x.winfo_rootx() + x.winfo_width() for x in shown) - x0), min(height, max(x.winfo_rooty() + x.winfo_height() for x in shown) - y0))
        if box[2] > box[0] and box[3] > box[1]:
            parts.append((box[2] - box[0], box[3] - box[1], crop(data, width, box)))
    if not parts:
        raise OSError("Nothing to save: the window is too small.")
    with open(path, "wb") as f:
        f.write(png(*stack(parts, parts[-1][2][:3])))
