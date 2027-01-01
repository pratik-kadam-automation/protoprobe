"""Run a command on a separate, never-shown Windows desktop, so its windows cannot pop up on the user's screen. Windows only; used for tests and screenshots.

    python tools/hidden_run.py <log file> <working dir> <exe> [args...]

It makes a desktop with CreateDesktopW, starts the command attached to it, waits (15 min cap), and writes the command's output to the log file.
The desktop is never shown, so a Tkinter window opened there is invisible but fully working (it can still be photographed with tools/screenshot.py)."""
import ctypes
import msvcrt
import os
import subprocess
import sys
from ctypes import wintypes as w

u, k = ctypes.windll.user32, ctypes.windll.kernel32
u.CreateDesktopW.restype = w.HANDLE


class SI(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("r1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR)] + \
               [(n, w.DWORD) for n in ("x", "y", "xs", "ys", "xc", "yc", "fill", "flags")] + \
               [("show", w.WORD), ("cbr", w.WORD), ("r2", ctypes.c_void_p), ("inp", w.HANDLE), ("out", w.HANDLE), ("err", w.HANDLE)]


class PI(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def main():
    log, cwd, cmd = sys.argv[1], sys.argv[2], sys.argv[3:]
    desk = u.CreateDesktopW("protoprobe_hidden", None, None, 0, 0x10000000, None)      # GENERIC_ALL
    if not desk:
        raise SystemExit("could not create the hidden desktop")
    f = open(log, "wb")
    h = msvcrt.get_osfhandle(f.fileno())
    os.set_handle_inheritable(h, True)
    si = SI(cb=ctypes.sizeof(SI), desktop="protoprobe_hidden", flags=0x100, out=h, err=h)       # STARTF_USESTDHANDLES
    pi = PI()
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
    if not k.CreateProcessW(None, line, None, None, True, 0x08000000, None, cwd, ctypes.byref(si), ctypes.byref(pi)):   # CREATE_NO_WINDOW
        raise SystemExit("could not start: %d" % ctypes.GetLastError())
    code = w.DWORD()
    if k.WaitForSingleObject(w.HANDLE(pi.process), 900000) != 0:
        k.TerminateProcess(w.HANDLE(pi.process), 1)
        print("timed out; stopped the process this script started")
    k.GetExitCodeProcess(w.HANDLE(pi.process), ctypes.byref(code))
    print("exit", code.value)


if __name__ == "__main__":
    main()
