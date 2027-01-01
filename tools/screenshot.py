"""Photograph a ProtoProbe window without showing it, for the user guide and for checking a screen. Windows only. Run it through tools/hidden_run.py so nothing pops up:

    python tools/hidden_run.py shot.log . python tools/screenshot.py dashboard out\\home.png

`capture(window, path)` writes a .png of any Tk window with PrintWindow (PW_RENDERFULLCONTENT), which paints even a window on a never-shown desktop.

The catch: a real ProtoProbe without an `admin` licence leaves every window out of capture (app_licence.block_capture, SetWindowDisplayAffinity), so the
photo comes out BLACK -- which is the protection working. To take a real picture you therefore need the source with an admin licence, or, for a dev shot only,
turn that block off for the run (`app_licence.block_capture = lambda *a, **k: None`). That option needs the source; a customer's installed copy cannot do it."""
import ctypes
import os
import struct
import sys
import time
import zlib
from ctypes import wintypes as w

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def capture(window, path):
    window.update_idletasks()
    window.update()
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = u.GetAncestor(window.winfo_id(), 2)                                  # GA_ROOT: the real top window
    r = w.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    W, H = r.right - r.left, r.bottom - r.top
    dc = u.GetWindowDC(hwnd)
    mem = g.CreateCompatibleDC(dc)
    bmp = g.CreateCompatibleBitmap(dc, W, H)
    g.SelectObject(mem, bmp)
    u.PrintWindow(hwnd, mem, 2)                                                 # PW_RENDERFULLCONTENT

    class BI(ctypes.Structure):
        _fields_ = [("s", w.DWORD), ("w", w.LONG), ("h", w.LONG), ("p", w.WORD), ("b", w.WORD)] + \
                   [(n, w.DWORD) for n in ("c", "z")] + [("x", w.LONG), ("y", w.LONG), ("u", w.DWORD), ("i", w.DWORD)]
    bi = BI(40, W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(W * H * 4)
    g.GetDIBits(mem, bmp, 0, H, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(hwnd, dc)
    _png(path, W, H, buf.raw)


def _png(path, W, H, bgra):
    rows = []
    for y in range(H):
        line = bgra[y * W * 4:(y + 1) * W * 4]
        out = bytearray(W * 3)
        out[0::3], out[1::3], out[2::3] = line[2::4], line[1::4], line[0::4]    # BGRA -> RGB
        rows.append(b"\0" + bytes(out))
    chunk = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(b"".join(rows))))
        f.write(chunk(b"IEND", b""))


def main():
    screen, out = sys.argv[1], sys.argv[2]
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    import protoprobe as pp
    app = pp.App()
    app.geometry("1366x728+0+0")
    app.show_screen(screen)
    end = time.time() + 1.5
    while time.time() < end:                                                    # let the screen settle
        app.update()
        time.sleep(0.02)
    capture(app, out)
    print("wrote", out)
    app.destroy()


if __name__ == "__main__":
    main()
