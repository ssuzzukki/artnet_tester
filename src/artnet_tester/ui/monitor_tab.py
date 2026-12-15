"""Monitor tab: 512-channel view of one universe with direct editing."""

import tkinter as tk
from tkinter import messagebox, ttk

from ..artnet import DMX_CHANNELS, MAX_UNIVERSE
from .widgets import parse_int

COLUMNS = 32
ROWS = DMX_CHANNELS // COLUMNS
CELL_W = 36
CELL_H = 30
PAD = 2
FIXTURE_COLORS = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2",
                  "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"]


class MonitorTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.universe = 0
        self._last_frame = None
        self._patch_map = {}  # channel -> (fixture, channel_def, color)
        self.selection = set()
        self._anchor = None

        top = ttk.Frame(self, padding=4)
        top.pack(fill="x")
        ttk.Label(top, text="Universe").pack(side="left")
        self.universe_var = tk.StringVar(value="0")
        spin = ttk.Spinbox(top, from_=0, to=MAX_UNIVERSE, width=7,
                           textvariable=self.universe_var, command=self._universe_changed)
        spin.pack(side="left", padx=4)
        spin.bind("<Return>", lambda _: self._universe_changed())
        spin.bind("<FocusOut>", lambda _: self._universe_changed())

        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(top, text="Selected").pack(side="left")
        self.value_var = tk.StringVar()
        entry = ttk.Entry(top, width=6, textvariable=self.value_var, justify="center")
        entry.pack(side="left", padx=4)
        entry.bind("<Return>", lambda _: self.set_selected())
        ttk.Button(top, text="Set", width=5, command=self.set_selected).pack(side="left")
        ttk.Button(top, text="Full", width=5, command=lambda: self.set_selected(255)).pack(side="left", padx=2)
        ttk.Button(top, text="Zero", width=5, command=lambda: self.set_selected(0)).pack(side="left")
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(top, text="Universe Full", command=lambda: self.fill(255)).pack(side="left")
        ttk.Button(top, text="Universe Zero", command=lambda: self.fill(0)).pack(side="left", padx=2)

        self.info_var = tk.StringVar(
            value="クリック/ドラッグで選択 (Shift で範囲追加, Ctrl で個別追加)、ホイールで値を増減"
        )
        ttk.Label(self, textvariable=self.info_var, padding=(6, 0)).pack(fill="x")

        width = COLUMNS * CELL_W + PAD * 2
        height = ROWS * CELL_H + PAD * 2
        self.canvas = tk.Canvas(self, width=width, height=height, bg="#1e1e1e",
                                highlightthickness=0)
        self.canvas.pack(padx=6, pady=6, anchor="nw")
        self._build_cells()

        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda _: self._show_info(None))
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Double-1>", self._double)

    # ----- drawing -----

    def _build_cells(self):
        self.rects, self.bars, self.num_texts, self.val_texts = [], [], [], []
        for index in range(DMX_CHANNELS):
            row, col = divmod(index, COLUMNS)
            x0 = PAD + col * CELL_W
            y0 = PAD + row * CELL_H
            self.rects.append(self.canvas.create_rectangle(
                x0 + 1, y0 + 1, x0 + CELL_W - 1, y0 + CELL_H - 1,
                fill="#2a2a2a", outline="#3a3a3a"))
            self.bars.append(self.canvas.create_rectangle(
                x0 + 1, y0 + 1, x0 + CELL_W - 1, y0 + 4, fill="", outline=""))
            self.num_texts.append(self.canvas.create_text(
                x0 + 3, y0 + 5, text=str(index + 1), anchor="nw",
                fill="#8a8a8a", font=("", 7)))
            self.val_texts.append(self.canvas.create_text(
                x0 + CELL_W - 3, y0 + CELL_H - 3, text="0", anchor="se",
                fill="#dddddd", font=("Consolas", 9)))

    def _cell_at(self, x, y):
        col = int((x - PAD) // CELL_W)
        row = int((y - PAD) // CELL_H)
        if 0 <= col < COLUMNS and 0 <= row < ROWS:
            return row * COLUMNS + col + 1
        return None

    def rebuild_patch_map(self):
        self._patch_map = {}
        index = 0
        for fixture in self.app.fixtures:
            if fixture.universe != self.universe:
                continue
            color = FIXTURE_COLORS[index % len(FIXTURE_COLORS)]
            index += 1
            for channel in fixture.fixture_type.channels:
                for addr in fixture.addresses(channel):
                    self._patch_map[addr] = (fixture, channel, color)
        for ch in range(1, DMX_CHANNELS + 1):
            entry = self._patch_map.get(ch)
            self.canvas.itemconfigure(self.bars[ch - 1], fill=entry[2] if entry else "")
        self._last_frame = None
        self.refresh()

    def refresh(self):
        frame = self.app.sender.get_universe(self.universe)
        last = self._last_frame
        for i, value in enumerate(frame):
            if last is not None and last[i] == value:
                continue
            shade = 42 + value * 150 // 255
            if value:
                fill = f"#{shade // 3:02x}{shade:02x}{shade // 2:02x}"
            else:
                fill = "#2a2a2a"
            self.canvas.itemconfigure(self.rects[i], fill=fill)
            self.canvas.itemconfigure(self.val_texts[i], text=str(value),
                                      fill="#ffffff" if value else "#777777")
            self.canvas.itemconfigure(self.num_texts[i],
                                      fill="#e8ffe8" if value else "#8a8a8a")
        self._last_frame = frame

    def _draw_selection(self):
        for i in range(DMX_CHANNELS):
            selected = (i + 1) in self.selection
            self.canvas.itemconfigure(
                self.rects[i],
                outline="#ffd24a" if selected else "#3a3a3a",
                width=2 if selected else 1,
            )

    # ----- interaction -----

    def _universe_changed(self):
        try:
            universe = parse_int(self.universe_var.get(), "Universe", 0, MAX_UNIVERSE)
        except ValueError:
            self.universe_var.set(str(self.universe))
            return
        if universe != self.universe:
            self.universe = universe
            self.selection.clear()
            self._draw_selection()
            self.rebuild_patch_map()

    def _show_info(self, channel):
        if channel is None:
            return
        value = self.app.sender.get_value(self.universe, channel)
        text = f"U{self.universe} ch{channel} = {value} ({value * 100 / 255:.0f}%)"
        entry = self._patch_map.get(channel)
        if entry:
            fixture, chdef, _ = entry
            text += f"   |   {fixture.name}: {chdef.name}"
            if chdef.resolution > 1:
                byte = fixture.addresses(chdef).index(channel)
                text += " (coarse)" if byte == 0 else " (fine)"
        if self.selection:
            text += f"   |   {len(self.selection)} ch selected"
        self.info_var.set(text)

    def _hover(self, event):
        self._show_info(self._cell_at(event.x, event.y))

    def _press(self, event):
        channel = self._cell_at(event.x, event.y)
        if channel is None:
            return
        if event.state & 0x0001 and self._anchor:  # Shift
            lo, hi = sorted((self._anchor, channel))
            self.selection |= set(range(lo, hi + 1))
        elif event.state & 0x0004:  # Ctrl
            self.selection ^= {channel}
            self._anchor = channel
        else:
            self.selection = {channel}
            self._anchor = channel
        self._drag_base = set(self.selection)
        self._draw_selection()
        self.value_var.set(str(self.app.sender.get_value(self.universe, channel)))
        self._show_info(channel)

    def _drag(self, event):
        channel = self._cell_at(event.x, event.y)
        if channel is None or self._anchor is None:
            return
        lo, hi = sorted((self._anchor, channel))
        self.selection = getattr(self, "_drag_base", set()) | set(range(lo, hi + 1))
        self._draw_selection()
        self._show_info(channel)

    def _wheel(self, event):
        channel = self._cell_at(event.x, event.y)
        targets = self.selection if channel in self.selection else ({channel} if channel else set())
        if not targets:
            return
        step = 1 if not event.state & 0x0001 else 10
        delta = step if event.delta > 0 else -step
        self.app.stop_pattern(restore=False)
        values = {
            ch: max(0, min(255, self.app.sender.get_value(self.universe, ch) + delta))
            for ch in targets
        }
        self.app.sender.set_values(self.universe, values)
        self.refresh()
        self._show_info(channel)

    def _double(self, event):
        channel = self._cell_at(event.x, event.y)
        if channel is None:
            return
        self.app.stop_pattern(restore=False)
        current = self.app.sender.get_value(self.universe, channel)
        self.app.sender.set_value(self.universe, channel, 0 if current else 255)
        self.refresh()

    def set_selected(self, value=None):
        if not self.selection:
            messagebox.showinfo("No Selection", "チャンネルを選択してください。")
            return
        if value is None:
            try:
                value = parse_int(self.value_var.get(), "Value", 0, 255)
            except ValueError as exc:
                messagebox.showerror("Invalid Value", str(exc))
                return
        self.app.stop_pattern(restore=False)
        self.app.sender.set_values(self.universe, {ch: value for ch in self.selection})
        self.value_var.set(str(value))
        self.refresh()

    def fill(self, value):
        self.app.stop_pattern(restore=False)
        self.app.sender.fill_universe(self.universe, value)
        self.refresh()
