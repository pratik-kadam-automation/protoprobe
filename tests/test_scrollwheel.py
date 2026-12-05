"""The mouse wheel scrolls a page even when the pointer is over a button or label inside it (the old binding only worked over empty gaps)."""
import gc
import os
import sys
import tkinter as tk
import unittest
from tkinter import ttk

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrollwheel as sw  # noqa: E402


class Ev:
    def __init__(self, delta=0, num=0):
        self.delta, self.num, self.x_root, self.y_root = delta, num, 0, 0


class Units(unittest.TestCase):
    def test_directions(self):
        self.assertEqual(sw.units(Ev(delta=120)), -1)
        self.assertEqual(sw.units(Ev(delta=-120)), 1)
        self.assertEqual(sw.units(Ev(num=4)), -1)
        self.assertEqual(sw.units(Ev(num=5)), 1)
        self.assertEqual(sw.units(Ev()), 0)


class OnACanvas(unittest.TestCase):
    def setUp(self):
        self.old = tk._default_root
        tk._default_root = None
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            tk._default_root = self.old
            self.skipTest(str(exc))
        self.canvas = tk.Canvas(self.root, height=100, width=200, scrollregion=(0, 0, 200, 2000))
        self.canvas.pack()
        self.inner = ttk.Frame(self.canvas)
        self.button = ttk.Button(self.inner, text="x")
        self.button.pack()
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.root.update()
        self.handler = sw.attach(self.canvas)

    def tearDown(self):
        self.root.destroy()
        gc.collect()
        tk._default_root = self.old

    def _scroll_over(self, widget, delta=-120):
        """How far the page moved (0.0 = not at all)."""
        before = self.canvas.yview()[0]
        self.canvas.winfo_containing = lambda x, y: widget
        self.handler(Ev(delta=delta))
        return self.canvas.yview()[0] - before

    def test_scrolls_when_the_pointer_is_over_a_button_inside_the_page(self):
        self.assertGreater(self._scroll_over(self.button), 0.0)

    def test_does_not_scroll_over_something_outside_or_a_list_with_its_own_scroll(self):
        other = tk.Frame(self.root)
        self.assertEqual(self._scroll_over(other), 0.0)
        lst = tk.Listbox(self.inner)
        lst.pack()
        self.assertEqual(self._scroll_over(lst), 0.0)

    def test_a_short_note_box_lets_the_page_move(self):
        note = tk.Text(self.inner, height=3)
        note.pack()
        self.root.update()
        self.assertGreater(self._scroll_over(note), 0.0)


if __name__ == "__main__":
    unittest.main()
