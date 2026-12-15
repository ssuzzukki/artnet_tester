"""Small shared tkinter helpers."""

import tkinter as tk
from tkinter import ttk


def parse_int(text, name, min_value, max_value):
    try:
        value = int(str(text).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if not (min_value <= value <= max_value):
        raise ValueError(f"{name} must be between {min_value} and {max_value}.")
    return value


def parse_float(text, name, min_value, max_value):
    try:
        value = float(str(text).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be a number.") from exc
    if not (min_value <= value <= max_value):
        raise ValueError(f"{name} must be between {min_value} and {max_value}.")
    return value


class HScrollFrame(ttk.Frame):
    """A frame whose `inner` child scrolls horizontally (and vertically if needed)."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.canvas = tk.Canvas(self, highlightthickness=0)
        xbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        ybar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        xbar.pack(side="bottom", fill="x")
        ybar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._update_region)

    def _update_region(self, _=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
