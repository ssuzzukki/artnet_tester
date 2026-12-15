"""DMX monitor: 512-channel view of one universe with direct editing.

The grid scales with the available space so it can sit next to the
programmer. Channels of the fixtures selected in the programmer are outlined.
"""

import tkinter as tk
from tkinter import messagebox, ttk

from ..artnet import DMX_CHANNELS, MAX_UNIVERSE
from .widgets import parse_int

COLUMNS = 32
ROWS = DMX_CHANNELS // COLUMNS
PAD = 2
SELECTED_FIXTURE_OUTLINE = "#4fc3f7"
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
        self._fixture_cells = set()
        self.cw, self.ch = 30.0, 22.0
        self._layout_job = None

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
        ttk.Button(top, text="All Full", command=lambda: self.fill(255)).pack(side="left")
        ttk.Button(top, text="All Zero", command=lambda: self.fill(0)).pack(side="left", padx=2)
        self.follow_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="選択灯体の Universe に追従",
                        variable=self.follow_var).pack(side="left", padx=(12, 0))

        self.info_var = tk.StringVar(
            value="ドラッグで選択 / ホイールで増減 / ダブルクリックで 0⇔255"
        )
        ttk.Label(self, textvariable=self.info_var, padding=(6, 0)).pack(fill="x")

        self.canvas = tk.Canvas(self, width=COLUMNS * 30, height=ROWS * 14, bg="#1e1e1e",
                                highlightthickness=0)
        self.canvas.pack(padx=6, pady=(2, 6), fill="both", expand=True)
        self._build_cells()
        self.canvas.bind("<Configure>", self._schedule_layout)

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
            self.rects.append(self.canvas.create_rectangle(
                0, 0, 0, 0, fill="#2a2a2a", outline="#3a3a3a"))
            self.bars.append(self.canvas.create_rectangle(0, 0, 0, 0, fill="", outline=""))
            self.num_texts.append(self.canvas.create_text(
                0, 0, text=str(index + 1), anchor="nw", fill="#8a8a8a", font=("", 7)))
            self.val_texts.append(self.canvas.create_text(
                0, 0, text="0", anchor="se", fill="#777777", font=("Consolas", 9)))

    def _schedule_layout(self, _=None):
        if self._layout_job is not None:
            self.after_cancel(self._layout_job)
        self._layout_job = self.after(30, self._layout)

    def _layout(self):
        self._layout_job = None
        width = max(COLUMNS * 12, self.canvas.winfo_width())
        height = max(ROWS * 10, self.canvas.winfo_height())
        self.cw = (width - PAD * 2) / COLUMNS
        self.ch = (height - PAD * 2) / ROWS
        show_numbers = self.ch >= 15 and self.cw >= 26
        value_font = ("Consolas", max(6, min(10, int(min(self.ch * 0.45, self.cw / 3)))))
        bar = max(2, min(4, int(self.ch / 6)))
        for i in range(DMX_CHANNELS):
            row, col = divmod(i, COLUMNS)
            x0, y0 = PAD + col * self.cw, PAD + row * self.ch
            x1, y1 = x0 + self.cw, y0 + self.ch
            self.canvas.coords(self.rects[i], x0 + 1, y0 + 1, x1 - 1, y1 - 1)
            self.canvas.coords(self.bars[i], x0 + 1, y0 + 1, x1 - 1, y0 + 1 + bar)
            self.canvas.coords(self.num_texts[i], x0 + 3, y0 + bar + 1)
            self.canvas.itemconfigure(self.num_texts[i],
                                      state="normal" if show_numbers else "hidden")
            self.canvas.coords(self.val_texts[i], x1 - 3, y1 - 2)
            self.canvas.itemconfigure(self.val_texts[i], font=value_font)

    def _cell_at(self, x, y):
        col = int((x - PAD) // self.cw)
        row = int((y - PAD) // self.ch)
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
        self.selection_changed(follow=False)
        self._last_frame = None
        self.refresh()

    def selection_changed(self, follow=True):
        """Outline the channels of the fixtures selected in the programmer."""
        selected = self.app.selected_fixtures()
        if follow and self.follow_var.get() and selected:
            universe = selected[0].universe
            if universe != self.universe:
                self.universe_var.set(str(universe))
                self._universe_changed()
                return
        self._fixture_cells = set()
        for fixture, part in self.app.selected_targets():
            if fixture.universe != self.universe:
                continue
            if part is None:
                self._fixture_cells |= fixture.occupied()
            else:
                for channel in fixture.fixture_type.part_channels(part):
                    self._fixture_cells.update(fixture.addresses(channel))
        self._draw_selection()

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
            if (i + 1) in self.selection:
                outline, width = "#ffd24a", 2
            elif (i + 1) in self._fixture_cells:
                outline, width = SELECTED_FIXTURE_OUTLINE, 2
            else:
                outline, width = "#3a3a3a", 1
            self.canvas.itemconfigure(self.rects[i], outline=outline, width=width)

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
