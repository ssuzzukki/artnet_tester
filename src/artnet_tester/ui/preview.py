"""2D stage preview.

Shows every patched fixture at its position with its current output
(intensity x color, color wheel slot colors, Pan/Tilt direction) and is a
selection tool for the programmer:

- click / drag a rectangle to select fixtures (Ctrl = toggle, Shift = add)
- "Cells" mode selects single cells of multi-cell fixtures (pixel bars ...)
- "Move" mode drags fixtures around; wheel = zoom, middle drag = pan
"""

import math
import tkinter as tk
from tkinter import ttk

from ..fixture import preview_color

GAP = 60.0  # default spacing between fixtures (world units)
RADIUS = 14.0  # single fixture body
CELL = 12.0  # one cell of a multi-cell fixture
ROW_WIDTH = 8 * GAP
SELECT_COLOR = "#ffd24a"
OFF_COLOR = "#2b2b2b"


def _hex(rgb):
    r, g, b = (max(0.0, min(1.0, v)) for v in rgb)
    if max(r, g, b) < 0.02:
        return OFF_COLOR
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def body_size(fixture):
    """(width, height) of a fixture in world units."""
    t = fixture.fixture_type
    if t.parts:
        grid = t.part_grid()
        cols = max(c for c, _ in grid.values()) + 1
        rows = max(r for _, r in grid.values()) + 1
        return cols * CELL, rows * CELL
    return RADIUS * 2, RADIUS * 2


class Preview(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.scale = 1.0
        self.ox = self.oy = 0.0
        self._items = {}  # canvas item -> (fixture, part or None)
        self._shapes = {}  # (fixture, part) -> canvas item to color / outline
        self._beams = {}  # fixture -> line item
        self._colors = {}
        self._press = None
        self._band = None
        self._fitted = False

        bar = ttk.Frame(self, padding=(0, 0, 0, 4))
        bar.pack(fill="x")
        self.cells_var = tk.BooleanVar(value=False)
        self.move_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Cells", style="Toolbutton", width=7,
                        variable=self.cells_var).pack(side="left")
        ttk.Checkbutton(bar, text="Move", style="Toolbutton", width=7,
                        variable=self.move_var).pack(side="left", padx=2)
        ttk.Button(bar, text="Fit", width=5, command=self.fit).pack(side="left", padx=(8, 2))
        ttk.Button(bar, text="Auto Layout", command=self.auto_layout).pack(side="left")
        self.info_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.info_var, foreground="gray").pack(side="left", padx=8)

        self.canvas = tk.Canvas(self, bg="#141414", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self._on_resize())
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<ButtonPress-2>", self._pan_start)
        self.canvas.bind("<B2-Motion>", self._pan_move)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Button-3>", self._popup)

        self.menu = tk.Menu(self.canvas, tearoff=False)
        self.menu.add_command(label="Arrange Selected in Row", command=lambda: self.arrange("row"))
        self.menu.add_command(label="Arrange Selected in Grid", command=lambda: self.arrange("grid"))
        self.menu.add_command(label="Arrange Selected in Circle",
                              command=lambda: self.arrange("circle"))
        self.menu.add_separator()
        self.menu.add_command(label="Select Same Type",
                              command=lambda: app.fixture_list.select_same_type())

    # ----- coordinates -----

    def to_screen(self, x, y):
        return x * self.scale + self.ox, y * self.scale + self.oy

    def to_world(self, sx, sy):
        return (sx - self.ox) / self.scale, (sy - self.oy) / self.scale

    def _bounds(self):
        boxes = []
        for f in self.app.fixtures:
            if f.x is None:
                continue
            w, h = body_size(f)
            boxes.append((f.x - w / 2 - 10, f.y - h / 2 - 10, f.x + w / 2 + 10, f.y + h / 2 + 22))
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def fit(self):
        bounds = self._bounds()
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if not bounds or width < 20 or height < 20:
            return
        x0, y0, x1, y1 = bounds
        self.scale = max(0.2, min(3.0, min((width - 20) / max(1, x1 - x0),
                                           (height - 20) / max(1, y1 - y0))))
        self.ox = width / 2 - (x0 + x1) / 2 * self.scale
        self.oy = height / 2 - (y0 + y1) / 2 * self.scale
        self._fitted = True
        self.redraw()

    def _on_resize(self):
        if not self._fitted:
            self.fit()
        else:
            self.redraw()

    # ----- layout -----

    def place_unplaced(self):
        """Give a position to fixtures that have none (new rows below the rest)."""
        unplaced = [f for f in self.app.fixtures if f.x is None or f.y is None]
        if not unplaced:
            return
        placed = [f for f in self.app.fixtures if f.x is not None and f.y is not None]
        y = max((f.y + body_size(f)[1] / 2 for f in placed), default=-GAP) + GAP
        self._flow(unplaced, 0.0, y)
        self._fitted = False

    def _flow(self, fixtures, x0, y0):
        x, y, row_h = x0, y0, 0.0
        for f in fixtures:
            w, h = body_size(f)
            step = max(GAP, w + 24)
            if x > x0 and x + step > x0 + ROW_WIDTH:
                x, y, row_h = x0, y + max(GAP, row_h + 34), 0.0
            f.x, f.y = x + step / 2, y
            x += step
            row_h = max(row_h, h)

    def auto_layout(self):
        self._flow(self.app.fixtures, 0.0, 0.0)
        self.fit()

    def arrange(self, shape):
        fixtures = self.app.selected_fixtures()
        if len(fixtures) < 2:
            return
        cx = sum(f.x for f in fixtures) / len(fixtures)
        cy = sum(f.y for f in fixtures) / len(fixtures)
        n = len(fixtures)
        if shape == "row":
            step = max(GAP, max(body_size(f)[0] for f in fixtures) + 24)
            for i, f in enumerate(fixtures):
                f.x, f.y = cx + (i - (n - 1) / 2) * step, cy
        elif shape == "grid":
            cols = math.ceil(math.sqrt(n))
            for i, f in enumerate(fixtures):
                r, c = divmod(i, cols)
                f.x, f.y = cx + (c - (cols - 1) / 2) * GAP, cy + (r - (n - 1) // cols / 2) * GAP
        else:
            radius = max(GAP, n * GAP / (2 * math.pi))
            for i, f in enumerate(fixtures):
                a = 2 * math.pi * i / n - math.pi / 2
                f.x, f.y = cx + radius * math.cos(a), cy + radius * math.sin(a)
        self.redraw()

    # ----- drawing -----

    def redraw(self):
        c = self.canvas
        c.delete("all")
        self._items, self._shapes, self._beams, self._colors = {}, {}, {}, {}
        s = self.scale
        for fixture in self.app.fixtures:
            if fixture.x is None:
                continue
            sx, sy = self.to_screen(fixture.x, fixture.y)
            w, h = body_size(fixture)
            t = fixture.fixture_type
            if t.parts:
                frame = c.create_rectangle(sx - w * s / 2 - 2, sy - h * s / 2 - 2,
                                           sx + w * s / 2 + 2, sy + h * s / 2 + 2,
                                           outline="#666666", fill="#1c1c1c")
                self._items[frame] = (fixture, None)
                self._shapes[(fixture, None)] = frame
                for part, (col, row) in t.part_grid().items():
                    x0 = sx - w * s / 2 + col * CELL * s
                    y0 = sy - h * s / 2 + row * CELL * s
                    cell = c.create_rectangle(x0 + 1, y0 + 1, x0 + CELL * s - 1, y0 + CELL * s - 1,
                                              outline="#444444", fill=OFF_COLOR)
                    self._items[cell] = (fixture, part)
                    self._shapes[(fixture, part)] = cell
            else:
                r = RADIUS * s
                body = c.create_oval(sx - r, sy - r, sx + r, sy + r, outline="#666666",
                                     fill=OFF_COLOR, width=2)
                self._items[body] = (fixture, None)
                self._shapes[(fixture, None)] = body
            if any(ch.attribute in ("Pan", "Tilt") for ch in t.channels):
                beam = c.create_line(sx, sy, sx, sy, fill="#888888", width=max(2, int(3 * s)),
                                     capstyle="round")
                self._beams[fixture] = beam
            if s >= 0.55:
                label = c.create_text(sx, sy + h * s / 2 + 4, text=fixture.name, anchor="n",
                                      fill="#bbbbbb", font=("", max(7, min(10, int(8 * s)))))
                self._items[label] = (fixture, None)
        self.redraw_selection()
        self.refresh()

    def redraw_selection(self):
        selected = set(self.app.selected_targets())
        whole = {f for f, p in selected if p is None}
        for (fixture, part), item in self._shapes.items():
            if part is None:
                on = fixture in whole
                self.canvas.itemconfigure(item, outline=SELECT_COLOR if on else "#666666",
                                          width=3 if on else 2)
            else:
                on = (fixture, part) in selected
                self.canvas.itemconfigure(item, outline=SELECT_COLOR if on else "#444444",
                                          width=2 if on else 1)
        cells = sum(1 for _, p in selected if p)
        fixtures = len({f for f, _ in selected})
        self.info_var.set(f"{fixtures} fixtures" + (f", {cells} cells" if cells else "")
                          if selected else "クリック / 範囲ドラッグで選択")

    def refresh(self):
        sender = self.app.sender
        for (fixture, part), item in self._shapes.items():
            if part is None and fixture.fixture_type.parts:
                continue  # frame of a multi-cell fixture
            color = _hex(preview_color(fixture, sender, part))
            if self._colors.get(item) != color:
                self._colors[item] = color
                self.canvas.itemconfigure(item, fill=color)
        for fixture, beam in self._beams.items():
            self._update_beam(fixture, beam)

    def _update_beam(self, fixture, beam):
        sender = self.app.sender
        pan_deg, tilt_deg = 0.0, 0.0
        for ch in fixture.fixture_type.channels:
            if ch.attribute not in ("Pan", "Tilt"):
                continue
            value = fixture.read(sender, ch)
            function = ch.function_at(value)
            if function is not None and function.unit == "°" and function.has_physical():
                deg = function.physical(value)
            else:
                span = 540.0 if ch.attribute == "Pan" else 270.0
                deg = (value / ch.max_value - 0.5) * span
            if ch.attribute == "Pan":
                pan_deg = deg
            else:
                tilt_deg = deg
        sx, sy = self.to_screen(fixture.x, fixture.y)
        length = (RADIUS + 4 + min(1.0, abs(tilt_deg) / 135.0) * 26) * self.scale
        a = math.radians(pan_deg + (180 if tilt_deg < 0 else 0))
        ex, ey = sx + math.sin(a) * length, sy - math.cos(a) * length
        self.canvas.coords(beam, sx, sy, ex, ey)
        color = _hex(preview_color(fixture, sender))
        self.canvas.itemconfigure(beam, fill=color if color != OFF_COLOR else "#555555")
        self.canvas.tag_lower(beam)

    # ----- interaction -----

    def _target_at(self, x, y):
        for item in reversed(self.canvas.find_overlapping(x - 1, y - 1, x + 1, y + 1)):
            target = self._items.get(item)
            if target:
                fixture, part = target
                if part is not None and not self.cells_var.get():
                    return fixture, None
                return target
        return None

    def _on_hover(self, event):
        target = self._target_at(event.x, event.y)
        if target:
            fixture, part = target
            text = f"{fixture.name}{':' + part if part else ''}  ({fixture.universe}.{fixture.address})"
            self.canvas.configure(cursor="fleur" if self.move_var.get() else "hand2")
            self.info_var.set(text)
        else:
            self.canvas.configure(cursor="")

    def _modifiers(self, event):
        return bool(event.state & 0x0004), bool(event.state & 0x0001)  # ctrl, shift

    def _on_press(self, event):
        target = self._target_at(event.x, event.y)
        ctrl, shift = self._modifiers(event)
        self._press = (event.x, event.y, target, ctrl, shift, False)
        if target and self.move_var.get():
            fixture = target[0]
            if fixture not in self.app.selected_fixtures():
                self.app.set_selection([(fixture, None)])
            return
        if target:
            current = self.app.selected_targets()
            if ctrl:
                new = [t for t in current if t != target] if target in current else current + [target]
            elif shift:
                new = current + [target]
            else:
                new = [target]
            self.app.set_selection(new)

    def _on_drag(self, event):
        if not self._press:
            return
        x0, y0, target, ctrl, shift, _ = self._press
        if target and self.move_var.get():
            dx, dy = (event.x - x0) / self.scale, (event.y - y0) / self.scale
            for fixture in self.app.selected_fixtures():
                fixture.x += dx
                fixture.y += dy
            self._press = (event.x, event.y, target, ctrl, shift, True)
            self.redraw()
            return
        if target:
            return
        if self._band is None:
            self._band = self.canvas.create_rectangle(x0, y0, x0, y0, outline=SELECT_COLOR, dash=(3, 2))
        self.canvas.coords(self._band, x0, y0, event.x, event.y)
        self._press = (x0, y0, target, ctrl, shift, True)

    def _on_release(self, event):
        if not self._press:
            return
        x0, y0, target, ctrl, shift, moved = self._press
        self._press = None
        if target:
            return
        if self._band is not None:
            self.canvas.delete(self._band)
            self._band = None
        if not moved:
            if not (ctrl or shift):
                self.app.set_selection([])
            return
        lo_x, hi_x = sorted((x0, event.x))
        lo_y, hi_y = sorted((y0, event.y))
        hits = []
        for item in self.canvas.find_overlapping(lo_x, lo_y, hi_x, hi_y):
            target = self._items.get(item)
            if not target:
                continue
            bx0, by0, bx1, by1 = self.canvas.bbox(item)
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            if not (lo_x <= cx <= hi_x and lo_y <= cy <= hi_y):
                continue
            fixture, part = target
            if part is not None and not self.cells_var.get():
                target = (fixture, None)
            elif part is None and fixture.fixture_type.parts and self.cells_var.get():
                continue  # in cell mode the cells themselves are picked
            if target not in hits:
                hits.append(target)
        hits.sort(key=lambda t: self.app.fixtures.index(t[0]))
        current = self.app.selected_targets() if (ctrl or shift) else []
        self.app.set_selection(current + hits)

    def _on_wheel(self, event):
        factor = 1.15 if event.delta > 0 else 1 / 1.15
        new_scale = max(0.2, min(4.0, self.scale * factor))
        factor = new_scale / self.scale
        self.ox = event.x - (event.x - self.ox) * factor
        self.oy = event.y - (event.y - self.oy) * factor
        self.scale = new_scale
        self._fitted = True
        self.redraw()

    def _pan_start(self, event):
        self._pan = (event.x, event.y)

    def _pan_move(self, event):
        px, py = self._pan
        self.ox += event.x - px
        self.oy += event.y - py
        self._pan = (event.x, event.y)
        self._fitted = True
        self.redraw()

    def _popup(self, event):
        target = self._target_at(event.x, event.y)
        if target and target not in self.app.selected_targets():
            self.app.set_selection([target])
        self.menu.tk_popup(event.x_root, event.y_root)
