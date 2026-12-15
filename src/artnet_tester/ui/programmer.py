"""Console style programmer.

Select fixtures, pick a feature group (Dimmer / Position / Color / Gobo /
Beam ...), then work on the parameters of *all selected fixtures* at once:
encoder rows with GDTF function names and physical values, a Pan/Tilt pad,
a color picker for mixing fixtures and slot buttons for every wheel.
Only what the selected fixtures actually have is shown.
"""

import base64
import colorsys
import math
import tkinter as tk
from tkinter import ttk

from ..fixture import (
    estimate_rgb,
    group_sort_key,
    highlight_values,
    is_color_mix,
    intensity_values,
    mix_values,
)
from .widgets import VScrollFrame


def _contrast(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "black" if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "white"


# =========================
# Parameter (encoder) row
# =========================

class ParamRow:
    def __init__(self, parent, prog, targets, label=None):
        self.prog = prog
        self.targets = targets  # [(fixture, ChannelDef)]
        self.primary, self.channel = targets[0]
        c = self.channel
        self._dragging = False

        self.frame = ttk.Frame(parent)
        self.frame.pack(fill="x", pady=1)

        ttk.Label(self.frame, text=label or c.name, width=16, anchor="w").pack(side="left")
        fixtures = {f for f, _ in targets}
        if len(fixtures) == 1:
            addrs = self.primary.addresses(c)
            sub = str(addrs[0]) if len(addrs) == 1 else f"{addrs[0]}-{addrs[-1]}"
        else:
            sub = f"×{len(fixtures)}"
        if c.resolution > 1:
            sub += f" {c.resolution * 8}b"
        ttk.Label(self.frame, text=sub, width=7, foreground="gray",
                  font=("", 8)).pack(side="left")

        # Right side first so the slider takes whatever width is left.
        self.info_var = tk.StringVar()
        self.info = ttk.Label(self.frame, textvariable=self.info_var, anchor="w", width=20)
        self.info.pack(side="right", padx=(4, 0))
        menu_button = ttk.Menubutton(self.frame, text="", width=0)
        menu_button["menu"] = self._build_menu(menu_button)
        menu_button.pack(side="right", padx=2)
        self.value_var = tk.StringVar()
        self.entry = ttk.Entry(self.frame, width=6, justify="center", textvariable=self.value_var)
        self.entry.pack(side="right")
        self.entry.bind("<Return>", self._entry_committed)
        self.entry.bind("<FocusOut>", self._entry_committed)

        self.scale = tk.Scale(
            self.frame, from_=0, to=c.max_value, orient="horizontal", showvalue=False,
            length=120, sliderlength=14, width=12, command=self._moved,
        )
        self.scale.pack(side="left", fill="x", expand=True, padx=4)
        self.scale.bind("<ButtonPress-1>", lambda _: setattr(self, "_dragging", True))
        self.scale.bind("<ButtonRelease-1>", lambda _: setattr(self, "_dragging", False))

        for widget in (self.frame, self.scale, self.info):
            widget.bind("<MouseWheel>", self._wheel)
        self.refresh(force=True)

    # ----- menu -----

    def _build_menu(self, owner):
        c = self.channel
        menu = tk.Menu(owner, tearoff=False)
        menu.add_command(label="0", command=lambda: self.set_abs(0))
        menu.add_command(label=f"Default  ({c.default})", command=lambda: self.set_abs(c.default))
        menu.add_command(label=f"Full  ({c.max_value})", command=lambda: self.set_abs(c.max_value))
        if c.functions:
            menu.add_separator()
            for function in c.functions:
                span = f"{function.dmx_from}-{function.dmx_to}"
                if function.sets:
                    sub = tk.Menu(menu, tearoff=False)
                    sub.add_command(label=f"{function.name}   {span}",
                                    command=lambda v=function.default: self.set_abs(v))
                    sub.add_separator()
                    for channel_set in function.sets:
                        label = self._set_label(function, channel_set) or "-"
                        sub.add_command(
                            label=f"{label}   {channel_set.dmx_from}-{channel_set.dmx_to}",
                            command=lambda v=channel_set.center: self.set_abs(v))
                    menu.add_cascade(label=function.name, menu=sub)
                else:
                    menu.add_command(label=f"{function.name}   {span}",
                                     command=lambda v=function.default: self.set_abs(v))
        elif c.presets:
            menu.add_separator()
            for label, value in c.presets:
                menu.add_command(label=f"{label}   {value}",
                                 command=lambda v=value: self.set_abs(v))
        return menu

    def _set_label(self, function, channel_set):
        if channel_set.wheel_slot and function.wheel:
            slots = self.primary.fixture_type.wheels.get(function.wheel, [])
            if 0 < channel_set.wheel_slot <= len(slots):
                slot_name = slots[channel_set.wheel_slot - 1].name
                if slot_name:
                    return slot_name
        return channel_set.name

    # ----- values -----

    def current(self):
        return self.primary.read(self.prog.sender, self.channel)

    def set_abs(self, value):
        self.prog.user_changed(self.targets)
        for fixture, channel in self.targets:
            fixture.write(self.prog.sender, channel, max(0, min(channel.max_value, int(value))))
        self.refresh(force=True)

    def nudge(self, delta):
        self.prog.user_changed(self.targets)
        for fixture, channel in self.targets:
            value = fixture.read(self.prog.sender, channel) + delta
            fixture.write(self.prog.sender, channel, max(0, min(channel.max_value, value)))
        self.refresh(force=True)

    def _wheel(self, event):
        coarse = max(1, self.channel.max_value // 255)
        step = 1 if event.state & 0x0004 else coarse  # Ctrl = fine
        if event.state & 0x0001:  # Shift = x10
            step *= 10
        self.nudge(step if event.delta > 0 else -step)
        return "break"

    def _moved(self, raw):
        value = int(float(raw))
        if value != self.current():
            self.set_abs(value)

    def _entry_committed(self, _=None):
        try:
            value = int(self.value_var.get().strip())
        except ValueError:
            self.refresh(force=True)
            return
        if value != self.current():
            self.set_abs(value)

    def describe(self, value):
        c = self.channel
        function = c.function_at(value)
        if function is not None:
            text = function.name
            channel_set = function.set_at(value)
            label = self._set_label(function, channel_set) if channel_set else ""
            if label:
                text += f" · {label}"
            elif function.has_physical():
                text += f"  {function.physical(value):.1f}{function.unit}"
            return text
        for label, preset in c.presets:
            if preset == value:
                return label
        return f"{value * 100 / c.max_value:.0f}%"

    def refresh(self, force=False):
        value = self.current()
        if (force or not self._dragging) and int(self.scale.get()) != value:
            self.scale.set(value)
        if (force or self.frame.focus_get() is not self.entry) and self.value_var.get() != str(value):
            self.value_var.set(str(value))
        info = self.describe(value)
        if self.info_var.get() != info:
            self.info_var.set(info)


# =========================
# Special panels
# =========================

class PositionPad:
    SIZE = 200

    def __init__(self, parent, prog, pan_targets, tilt_targets):
        self.prog = prog
        self.pan_targets = pan_targets
        self.tilt_targets = tilt_targets
        frame = ttk.LabelFrame(parent, text="Pan / Tilt", padding=6)
        frame.pack(fill="x", pady=(0, 6))
        s = self.SIZE
        self.canvas = tk.Canvas(frame, width=s, height=s, bg="#202020", highlightthickness=0)
        self.canvas.pack()
        for i in range(1, 4):
            p = s * i / 4
            color = "#555555" if i == 2 else "#333333"
            self.canvas.create_line(p, 0, p, s, fill=color)
            self.canvas.create_line(0, p, s, p, fill=color)
        self.dot = self.canvas.create_oval(0, 0, 0, 0, fill="#ffd24a", outline="")
        self.canvas.bind("<ButtonPress-1>", self._drag)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.label_var = tk.StringVar()
        ttk.Label(frame, textvariable=self.label_var, foreground="gray").pack()
        row = ttk.Frame(frame)
        row.pack()
        ttk.Button(row, text="Center", command=lambda: self.set(0.5, 0.5)).pack(side="left")
        ttk.Button(row, text="Home", command=self.home).pack(side="left", padx=2)
        self.refresh()

    def _drag(self, event):
        s = self.SIZE
        self.set(min(1, max(0, event.x / s)), min(1, max(0, 1 - event.y / s)))

    def set(self, pan, tilt):
        self.prog.user_changed(self.pan_targets + self.tilt_targets)
        for fixture, channel in self.pan_targets:
            fixture.write(self.prog.sender, channel, round(channel.max_value * pan))
        for fixture, channel in self.tilt_targets:
            fixture.write(self.prog.sender, channel, round(channel.max_value * tilt))
        self.refresh()

    def home(self):
        self.prog.user_changed(self.pan_targets + self.tilt_targets)
        for fixture, channel in self.pan_targets + self.tilt_targets:
            fixture.write(self.prog.sender, channel, channel.default)
        self.refresh()

    def _ratio(self, targets):
        if not targets:
            return 0.5
        fixture, channel = targets[0]
        return fixture.read(self.prog.sender, channel) / channel.max_value

    def refresh(self):
        pan, tilt = self._ratio(self.pan_targets), self._ratio(self.tilt_targets)
        x, y = pan * self.SIZE, (1 - tilt) * self.SIZE
        self.canvas.coords(self.dot, x - 6, y - 6, x + 6, y + 6)
        self.label_var.set(f"Pan {pan * 100:.1f}%   Tilt {tilt * 100:.1f}%")


class ColorPicker:
    W, H = 240, 110
    _image_cache = None

    def __init__(self, parent, prog, units):
        self.prog = prog
        self.units = units  # [(fixture, [color mixing channels])]
        frame = ttk.LabelFrame(parent, text="Color Mix", padding=6)
        frame.pack(fill="x", pady=(0, 6))
        self.canvas = tk.Canvas(frame, width=self.W, height=self.H, highlightthickness=0)
        self.canvas.pack()
        self.canvas.create_image(0, 0, image=self._image(), anchor="nw")
        self.marker = self.canvas.create_oval(0, 0, 0, 0, outline="black", width=2)
        self.canvas.bind("<ButtonPress-1>", self._pick)
        self.canvas.bind("<B1-Motion>", self._pick)
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(4, 0))
        self.swatch = tk.Canvas(row, width=36, height=20, highlightthickness=1,
                                highlightbackground="#888888")
        self.swatch.pack(side="left")
        ttk.Button(row, text="White", command=lambda: self.set_rgb(1, 1, 1)).pack(side="left", padx=4)
        ttk.Button(row, text="No Color", command=lambda: self.set_rgb(0, 0, 0)).pack(side="left")
        self.refresh()

    @classmethod
    def _image(cls):
        if cls._image_cache is None:
            image = tk.PhotoImage(width=cls.W, height=cls.H)
            rows = []
            for y in range(cls.H):
                sat = 1 - y / (cls.H - 1)
                row = []
                for x in range(cls.W):
                    r, g, b = colorsys.hsv_to_rgb(x / cls.W, sat, 1.0)
                    row.append(f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}")
                rows.append("{" + " ".join(row) + "}")
            image.put(" ".join(rows))
            cls._image_cache = image
        return cls._image_cache

    def _pick(self, event):
        h = min(0.999, max(0.0, event.x / self.W))
        s = min(1.0, max(0.0, 1 - event.y / self.H))
        self.set_rgb(*colorsys.hsv_to_rgb(h, s, 1.0))

    def set_rgb(self, r, g, b):
        for fixture, channels in self.units:
            wanted = set(channels)
            values = {c: v for c, v in mix_values(fixture.fixture_type, r, g, b).items()
                      if c in wanted}
            self.prog.user_changed([(fixture, c) for c in values])
            fixture.write_values(self.prog.sender, values)
        self.refresh()

    def refresh(self):
        fixture, channels = self.units[0]
        r, g, b = estimate_rgb(fixture, self.prog.sender, channels)
        color = f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"
        self.swatch.delete("all")
        self.swatch.create_rectangle(0, 0, 40, 24, fill=color, outline="")
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        if v > 0:
            x, y = h * self.W, (1 - s) * self.H
            self.canvas.coords(self.marker, x - 5, y - 5, x + 5, y + 5)
        else:
            self.canvas.coords(self.marker, 0, 0, 0, 0)


class WheelPanel:
    COLUMNS = 6
    THUMB = 36

    def __init__(self, parent, prog, title, slots, slot_sets, targets):
        self.prog = prog
        self.targets = targets  # [(fixture, ChannelDef)]
        self.images = []
        self.buttons = []  # (button, ChannelSetDef)
        frame = ttk.LabelFrame(parent, text=title, padding=6)
        frame.pack(fill="x", pady=(0, 6))
        for i, (index, channel_set) in enumerate(slot_sets):
            slot = slots[index - 1] if 0 < index <= len(slots) else None
            text = (slot.name if slot and slot.name else channel_set.name) or f"Slot {index}"
            options = dict(text=text, width=8, wraplength=70, relief="raised", bd=1,
                           command=lambda v=channel_set.center: self.set(v))
            image = self._thumbnail(slot.image) if slot and slot.image else None
            if image is not None:
                options.update(image=image, compound="top", width=64)
            if slot and slot.color and image is None:
                options.update(bg=slot.color, activebackground=slot.color,
                               fg=_contrast(slot.color))
            button = tk.Button(frame, **options)
            button.grid(row=i // self.COLUMNS, column=i % self.COLUMNS, padx=1, pady=1,
                        sticky="nsew")
            self.buttons.append((button, channel_set))
        self.refresh()

    def _thumbnail(self, data):
        try:
            image = tk.PhotoImage(data=base64.b64encode(data).decode("ascii"))
        except tk.TclError:
            return None
        factor = max(1, math.ceil(max(image.width(), image.height()) / self.THUMB))
        if factor > 1:
            image = image.subsample(factor, factor)
        self.images.append(image)
        return image

    def set(self, value):
        self.prog.user_changed(self.targets)
        for fixture, channel in self.targets:
            fixture.write(self.prog.sender, channel, value)
        self.refresh()

    def refresh(self):
        fixture, channel = self.targets[0]
        value = fixture.read(self.prog.sender, channel)
        for button, channel_set in self.buttons:
            active = channel_set.dmx_from <= value <= channel_set.dmx_to
            relief = "sunken" if active else "raised"
            if button.cget("relief") != relief:
                button.configure(relief=relief, bd=3 if active else 1)


# =========================
# Programmer
# =========================

class Programmer(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=4)
        self.app = app
        self.sender = app.sender
        self.widgets = []
        self._key = None
        self._groups = []
        self._hl_saved = {}  # fixture -> {channel: value before highlight}

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        fl = app.fixture_list
        for text, command in (("◀ Prev", lambda: fl.step(-1)), ("Next ▶", lambda: fl.step(1)),
                              ("All", fl.select_all), ("Clear", fl.clear)):
            ttk.Button(bar, text=text, width=7, command=command).pack(side="left", padx=(0, 2))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        self.highlight_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Highlight", style="Toolbutton", variable=self.highlight_var,
                        command=self._highlight_toggled, width=10).pack(side="left", padx=(0, 2))
        for text, command in (
                ("Full", lambda: self._apply(lambda t, chs: intensity_values(t, 1.0, chs))),
                ("Off", lambda: self._apply(lambda t, chs: intensity_values(t, 0.0, chs))),
                ("Home", lambda: self._apply(lambda t, chs: {c: c.default for c in chs}))):
            ttk.Button(bar, text=text, width=7, command=command).pack(side="left", padx=(0, 2))

        self.title_var = tk.StringVar()
        ttk.Label(self, textvariable=self.title_var, font=("", 10, "bold")).pack(anchor="w", pady=(6, 2))

        self.group_var = tk.StringVar()
        self.group_bar = ttk.Frame(self)
        self.group_bar.pack(fill="x", pady=(0, 4))

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.special = VScrollFrame(body, width=280)
        self.rows = VScrollFrame(body)
        self.rows.pack(side="right", fill="both", expand=True)
        self.empty = ttk.Label(self.rows.inner, text="灯体を選択してください (Next ▶ で先頭から)",
                               foreground="gray")
        self.empty.pack(anchor="w", pady=20)

    # ----- selection / layout -----

    def selection_changed(self):
        if self.highlight_var.get():
            self._apply_highlight()
        self.rebuild()

    def _collect(self, targets):
        """{group: {(label, attribute): [(fixture, channel)]}} in selection order.

        A selected cell contributes only its own channels, labelled by attribute,
        so the same parameter of several cells/fixtures shares one row.
        """
        groups = {}
        for fixture, part in targets:
            for channel in fixture.fixture_type.part_channels(part):
                label = channel.attribute if part else channel.name
                params = groups.setdefault(channel.group, {})
                params.setdefault((label, channel.attribute), []).append((fixture, channel))
        return dict(sorted(groups.items(), key=lambda kv: group_sort_key(kv[0])))

    def rebuild(self, force=False):
        targets = self.app.selected_targets()
        fixtures = self.app.selected_fixtures()
        groups = self._collect(targets)

        names = list(groups)
        if names != self._groups:
            self._groups = names
            for child in self.group_bar.winfo_children():
                child.destroy()
            for name in names:
                ttk.Radiobutton(self.group_bar, text=name, value=name, variable=self.group_var,
                                style="Toolbutton", width=10,
                                command=lambda: self.rebuild(force=True)).pack(side="left", padx=(0, 2))
        if self.group_var.get() not in groups:
            self.group_var.set(names[0] if names else "")
        group = self.group_var.get()

        key = (tuple((id(f), p) for f, p in targets), group,
               tuple((id(f.fixture_type), f.address, f.universe) for f in fixtures))
        if key == self._key and not force:
            return
        self._key = key

        self.widgets = []
        self.special.clear()
        self.special.pack_forget()
        for child in self.rows.inner.winfo_children():
            if child is not self.empty:
                child.destroy()
        self.rows.canvas.yview_moveto(0)

        if not fixtures:
            self.title_var.set("")
            self.empty.pack(anchor="w", pady=20)
            return
        self.empty.pack_forget()
        self.title_var.set(self._title(targets, fixtures))

        params = groups.get(group, {})
        self._build_specials(targets, group, params)
        for (label, _), pairs in params.items():
            self.widgets.append(ParamRow(self.rows.inner, self, pairs, label))

    def _title(self, targets, fixtures):
        cells = [(f, p) for f, p in targets if p]
        if cells:
            names = ", ".join(f"{f.name}:{p}" for f, p in cells[:4])
            more = f" …(+{len(cells) - 4})" if len(cells) > 4 else ""
            whole = len(targets) - len(cells)
            return f"{len(cells)} cells{f' + {whole} fixtures' if whole else ''}  —  {names}{more}"
        if len(fixtures) == 1:
            f = fixtures[0]
            return f"{f.name}  —  {f.fixture_type.type_id}  ({f.universe}.{f.address})"
        counts = {}
        for f in fixtures:
            counts[f.fixture_type.type_id] = counts.get(f.fixture_type.type_id, 0) + 1
        types = ", ".join(f"{t} ×{n}" for t, n in counts.items())
        return f"{len(fixtures)} fixtures  —  {types}"

    def _build_specials(self, targets, group, params):
        parent = self.special.inner
        built = False
        if group == "Position":
            pan = [t for (n, a), ts in params.items() if a == "Pan" for t in ts]
            tilt = [t for (n, a), ts in params.items() if a == "Tilt" for t in ts]
            if pan or tilt:
                self.widgets.append(PositionPad(parent, self, pan, tilt))
                built = True
        if group == "Color":
            units = []
            for fixture, part in targets:
                mixing = [c for c in fixture.fixture_type.part_channels(part)
                          if is_color_mix(c.attribute)]
                if mixing:
                    units.append((fixture, mixing))
            if units:
                self.widgets.append(ColorPicker(parent, self, units))
                built = True
        # One slot panel per (fixture type, wheel) used by channels of this group.
        panels = {}
        for fixture, part in targets:
            for channel in fixture.fixture_type.part_channels(part):
                if channel.group != group:
                    continue
                for wheel in channel.wheels():
                    slot_sets = channel.wheel_slots(wheel)
                    if not slot_sets:
                        continue
                    k = (fixture.fixture_type, wheel, channel.attribute if part else channel.name)
                    panels.setdefault(k, (slot_sets, []))[1].append((fixture, channel))
        multi_type = len({k[0] for k in panels}) > 1
        for (fixture_type, wheel, _), (slot_sets, targets) in panels.items():
            title = wheel + (f"  ({fixture_type.name})" if multi_type else "")
            self.widgets.append(WheelPanel(parent, self, title, fixture_type.wheels.get(wheel, []),
                                           slot_sets, targets))
            built = True
        if built:
            self.special.pack(side="left", fill="y", padx=(0, 8), before=self.rows)

    def refresh_values(self):
        for widget in self.widgets:
            widget.refresh()

    # ----- edits / quick actions -----

    def user_changed(self, targets):
        """Called before a manual edit: stop patterns, keep edit through Highlight."""
        self.app.stop_pattern(restore=False)
        for fixture, channel in targets:
            saved = self._hl_saved.get(fixture)
            if saved:
                saved.pop(channel, None)

    def _apply(self, builder):
        for fixture, part in self.app.selected_targets():
            values = builder(fixture.fixture_type, fixture.fixture_type.part_channels(part))
            self.user_changed([(fixture, c) for c in values])
            fixture.write_values(self.sender, values)
        self.refresh_values()

    # ----- highlight -----

    def _highlight_toggled(self):
        if self.highlight_var.get():
            self.app.stop_pattern(restore=True)
            self._apply_highlight()
        else:
            self.cancel_highlight(restore=True)
        self.refresh_values()

    def _apply_highlight(self):
        selected = self.app.selected_fixtures()
        for fixture in list(self._hl_saved):
            if fixture not in selected:
                fixture.write_values(self.sender, self._hl_saved.pop(fixture))
        for fixture in selected:
            if fixture not in self._hl_saved:
                self._hl_saved[fixture] = fixture.read_values(self.sender)
                fixture.write_values(self.sender, highlight_values(fixture.fixture_type))

    def cancel_highlight(self, restore=True):
        if restore:
            for fixture, values in self._hl_saved.items():
                if fixture in self.app.fixtures:
                    fixture.write_values(self.sender, values)
        self._hl_saved.clear()
        self.highlight_var.set(False)
