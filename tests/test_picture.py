"""The PNG writer, and a real picture of a window (Windows only)."""
import os
import struct
import sys
import tempfile
import time
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import picture  # noqa: E402


def unpack(data):
    """(width, height, rows of RGB bytes) of a PNG written by picture.png."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, parts = 8, {}
    while at < len(data):
        n = struct.unpack(">I", data[at:at + 4])[0]
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + n]
        assert struct.unpack(">I", data[at + 8 + n:at + 12 + n])[0] == zlib.crc32(kind + body)
        parts[kind], at = body, at + 12 + n
    w, h = struct.unpack(">II", parts[b"IHDR"][:8])
    raw = zlib.decompress(parts[b"IDAT"])
    return w, h, [raw[y * (w * 3 + 1) + 1:(y + 1) * (w * 3 + 1)] for y in range(h)]


class Png(unittest.TestCase):
    def test_crop_keeps_the_right_points_and_colours(self):
        bgrx = b"".join(bytes((x, y, 200, 0)) for y in range(3) for x in range(4))          # blue = x, green = y, red = 200
        rgb = picture.crop(bgrx, 4, (1, 1, 3, 3))
        self.assertEqual(rgb, bytes((200, 1, 1, 200, 1, 2, 200, 2, 1, 200, 2, 2)))
        self.assertEqual(unpack(picture.png(2, 2, rgb)), (2, 2, [rgb[:6], rgb[6:]]))


    def test_parts_are_put_under_each_other(self):
        self.assertEqual(picture.stack([(1, 1, b"abc"), (2, 1, b"defghi")], b"xyz"), (2, 2, b"abcxyzdefghi"))


@unittest.skipUnless(sys.platform.startswith("win"), "pictures are taken on Windows only")
class Window(unittest.TestCase):
    def test_a_coloured_part_of_a_window(self):
        import tkinter as tk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        tk.Frame(root, width=300, height=40, background="#00ff00").pack()
        part = tk.Frame(root, width=300, height=100, background="#ff2010")
        part.pack()
        end = time.time() + 0.5                                     # Windows needs a moment to draw a new window; before that its picture is black
        while time.time() < end:
            root.update()
            time.sleep(0.02)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.png")
            picture.save([[part], []], path)
            with open(path, "rb") as f:
                w, h, rows = unpack(f.read())
        self.assertEqual((w, h), (part.winfo_width(), part.winfo_height()))
        self.assertEqual({rows[y][x * 3:x * 3 + 3] for y in (2, h // 2, h - 3) for x in (2, w // 2, w - 3)}, {b"\xff\x20\x10"})


if __name__ == "__main__":
    unittest.main()
