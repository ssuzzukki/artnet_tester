"""Fixtures tab: patch list + per-fixture channel controls + quick actions."""

import tkinter as tk
from tkinter import messagebox, ttk

from ..fixture import (
    COLOR_SWATCH,
    COLORS,
    color_values,
    has_intensity,
    highlight_values,
    home_values,
    intensity_values,
)
from .widgets import HScrollFrame


class ChannelControl:
    """One vertical fader controlling the same channel on several fixtures."""

    def __init__(self, parent, sender, targets, channel, primary, on_user_change=None):
        self.sender = sender
        self.on_user_change = on_user_change
        self.targets = targets  # [(fixture, ChannelDef)]
        self.channel = channel
        self.primary = primary
        self._dragging = False

        self.frame = ttk.Frame(parent, padding=(4, 2), relief="groove")
        self.frame.pack(side="left", fill="y", padx=2, pady=2)

        addrs = primary.addresses(channel)
        addr_text = f"{addrs[0]}" if len(addrs) == 1 else f"{addrs[0]}-{addrs[-1]}"
        ttk.Label(self.frame, text=channel.name, width=11, anchor="center",
                  font=("", 9, "bold")).pack()
        sub = channel.attribute if channel.attribute != channel.name else ""
        if channel.resolution > 1:
            sub = (sub + " " if sub else "") + f"{channel.resolution * 8}bit"
        ttk.Label(self.frame, text=sub or " ", foreground="gray", font=("", 8)).pack()
        ttk.Label(self.frame, text=f"@{addr_text}", foreground="gray", font=("", 8)).pack()

        self.scale = tk.Scale(
            self.frame, from_=channel.max_value, to=0, orient="vertical",
            length=220, showvalue=False, command=self._scale_moved,
        )
        self.scale.pack(pady=4)
        self.scale.bind("<ButtonPress-1>", lambda _: self._set_drag(True))
        self.scale.bind("<ButtonRelease-1>", lambda _: self._set_drag(False))
        self.scale.bind("<MouseWheel>", self._wheel)

        self.value_var = tk.StringVar()
        self.entry = ttk.Entry(self.frame, width=7, justify="center", textvariable=self.value_var)
        self.entry.pack()
        self.entry.bind("<Return>", self._entry_committed)
        self.entry.bind("<FocusOut>", self._entry_committed)
        self.percent_var = tk.StringVar()
        ttk.Label(self.frame, textvariable=self.percent_var, foreground="gray",
                  font=("", 8)).pack()

        row = ttk.Frame(self.frame)
        row.pack(pady=(2, 0))
        ttk.Button(row, text="0", width=3, command=lambda: self.set(0)).pack(side="left")
        ttk.Button(row, text="D", width=3, command=lambda: self.set(channel.default)).pack(side="left")
        ttk.Button(row, text="F", width=3, command=lambda: self.set(channel.max_value)).pack(side="left")

        if channel.presets:
            menu_button = ttk.Menubutton(self.frame, text="Presets", width=9)
            menu = tk.Menu(menu_button, tearoff=False)
            for label, value in channel.presets:
                menu.add_command(label=f"{value:>5}  {label}",
                                 command=lambda v=value: self.set(v))
            menu_button["menu"] = menu
            menu_button.pack(pady=(2, 0))

        self.refresh(force=True)

    def _set_drag(self, state):
        self._dragging = state

    def _wheel(self, event):
        step = max(1, self.channel.max_value // 255)
        self.set(self.current() + (step if event.delta > 0 else -step))
        return "break"

    def current(self):
        return self.primary.read(self.sender, self.channel)

    def set(self, value):
        value = max(0, min(self.channel.max_value, int(value)))
        if self.on_user_change is not None:
            self.on_user_change()
        for fixture, channel in self.targets:
            fixture.write(self.sender, channel, value)
        self.refresh(force=True)

    def _scale_moved(self, raw):
        value = int(float(raw))
        if value != self.current():
            self.set(value)

    def _entry_committed(self, _=None):
        try:
            value = int(self.value_var.get().strip())
        except ValueError:
            self.refresh(force=True)
            return
        self.set(value)

    def refresh(self, force=False):
        value = self.current()
        if force or not self._dragging:
            if int(self.scale.get()) != value:
                self.scale.set(value)
        if force or self.frame.focus_get() is not self.entry:
            if self.value_var.get() != str(value):
                self.value_var.set(str(value))
        self.percent_var.set(f"{value * 100 / self.channel.max_value:.0f}%")


class FixturesTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.controls = []
        self._control_key = None

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)

        # ----- left: patch list -----
        left = ttk.Frame(paned, padding=4)
        paned.add(left, weight=1)

        buttons = ttk.Frame(left)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="+ Add", command=app.add_fixtures).pack(side="left")
        ttk.Button(buttons, text="Edit", command=app.edit_fixture).pack(side="left", padx=2)
        ttk.Button(buttons, text="Delete", command=app.delete_fixtures).pack(side="left")
        ttk.Button(buttons, text="Import GDTF", command=app.import_gdtf).pack(side="left", padx=(8, 2))
        ttk.Button(buttons, text="New Type", command=app.new_type).pack(side="left")

        columns = ("name", "type", "universe", "address")
        self.tree = ttk.Treeview(left, columns=columns, show="headings", selectmode="extended")
        for col, text, width, anchor in (
            ("name", "Name", 130, "w"),
            ("type", "Type", 170, "w"),
            ("universe", "U", 40, "center"),
            ("address", "Address", 80, "center"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col in ("name", "type")))
        self.tree.tag_configure("conflict", foreground="red")
        ybar = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ybar.set)
        ybar.pack(side="right", fill="y", pady=4)
        self.tree.pack(fill="both", expand=True, pady=4)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.rebuild_controls())
        self.tree.bind("<Double-1>", lambda _: app.edit_fixture())
        self.tree.bind("<Delete>", lambda _: app.delete_fixtures())
        self.tree.bind("<Control-a>", self._select_all)

        ttk.Label(left, text="Ctrl/Shift+クリックで複数選択 → まとめて操作",
                  foreground="gray").pack(anchor="w")

        # ----- right: quick actions + channel controls -----
        right = ttk.Frame(paned, padding=4)
        paned.add(right, weight=3)

        self.title_var = tk.StringVar(value="灯体を選択してください")
        ttk.Label(right, textvariable=self.title_var, font=("", 10, "bold")).pack(anchor="w")

        quick = ttk.Frame(right)
        quick.pack(fill="x", pady=(4, 2))
        ttk.Button(quick, text="Highlight", command=self.highlight).pack(side="left")
        ttk.Button(quick, text="Full", command=lambda: self.intensity(1.0)).pack(side="left", padx=2)
        ttk.Button(quick, text="Off", command=lambda: self.intensity(0.0)).pack(side="left")
        ttk.Button(quick, text="Home", command=self.home).pack(side="left", padx=2)
        ttk.Button(quick, text="Zero", command=self.zero).pack(side="left")

        colors = ttk.Frame(right)
        colors.pack(fill="x", pady=(2, 4))
        ttk.Label(colors, text="Color:").pack(side="left")
        for name in COLORS:
            tk.Button(
                colors, text=name, width=7, bg=COLOR_SWATCH[name],
                fg="white" if name in ("Blue", "UV", "Red", "Magenta") else "black",
                command=lambda n=name: self.color(n),
            ).pack(side="left", padx=1)
        self.color_dimmer_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(colors, text="Dimmer Full", variable=self.color_dimmer_var).pack(side="left", padx=6)

        self.scroll = HScrollFrame(right)
        self.scroll.pack(fill="both", expand=True)

    # ----- patch list -----

    def _select_all(self, _=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def refresh_patch(self, select=None):
        selected = set(select) if select is not None else set(self.selected_fixtures())
        self.tree.delete(*self.tree.get_children())
        conflicts = self.app.conflicting_fixtures()
        to_select = []
        for index, fixture in enumerate(self.app.fixtures):
            iid = str(index)
            self.tree.insert(
                "", "end", iid=iid,
                values=(
                    fixture.name,
                    fixture.fixture_type.type_id,
                    fixture.universe,
                    f"{fixture.address}-{fixture.end_address}",
                ),
                tags=("conflict",) if fixture in conflicts else (),
            )
            if fixture in selected:
                to_select.append(iid)
        self.tree.selection_set(to_select)
        self.rebuild_controls()

    def selected_fixtures(self):
        result = []
        for iid in self.tree.selection():
            index = int(iid)
            if index < len(self.app.fixtures):
                result.append(self.app.fixtures[index])
        return result

    # ----- channel controls -----

    def rebuild_controls(self):
        fixtures = self.selected_fixtures()
        key = tuple(id(f) for f in fixtures) + tuple(
            (f.universe, f.address, id(f.fixture_type)) for f in fixtures
        )
        if key == self._control_key:
            return
        self._control_key = key
        self.scroll.clear()
        self.controls = []
        if not fixtures:
            self.title_var.set("灯体を選択してください")
            return

        primary = fixtures[0]
        if len(fixtures) == 1:
            self.title_var.set(
                f"{primary.name}  —  {primary.fixture_type.type_id}  "
                f"(U{primary.universe} {primary.address}-{primary.end_address})"
            )
        else:
            self.title_var.set(
                f"{len(fixtures)} fixtures  —  表示: {primary.name} の型 / "
                f"同じチャンネルを持つ灯体すべてに反映"
            )

        for channel in primary.fixture_type.channels:
            targets = []
            for fixture in fixtures:
                match = _matching_channel(fixture, primary, channel)
                if match is not None:
                    targets.append((fixture, match))
            self.controls.append(
                ChannelControl(self.scroll.inner, self.app.sender, targets, channel, primary,
                               on_user_change=lambda: self.app.stop_pattern(restore=False))
            )

    def refresh_values(self):
        for control in self.controls:
            control.refresh()

    # ----- quick actions -----

    def _targets(self):
        fixtures = self.selected_fixtures()
        if not fixtures:
            messagebox.showinfo("No Selection", "灯体を選択してください。")
        return fixtures

    def _apply(self, builder):
        self.app.stop_pattern(restore=False)
        for fixture in self._targets():
            fixture.write_values(self.app.sender, builder(fixture.fixture_type))
        self.refresh_values()

    def highlight(self):
        self._apply(highlight_values)

    def intensity(self, level):
        self._apply(lambda t: intensity_values(t, level))

    def home(self):
        self._apply(home_values)

    def zero(self):
        self._apply(lambda t: {c: 0 for c in t.channels})

    def color(self, name):
        def build(fixture_type):
            values = color_values(fixture_type, name)
            if self.color_dimmer_var.get() and has_intensity(fixture_type):
                values.update(intensity_values(fixture_type, 1.0))
            return values
        self._apply(build)


def _matching_channel(fixture, primary, channel):
    if fixture.fixture_type is primary.fixture_type:
        return channel
    for candidate in fixture.fixture_type.channels:
        if candidate.name == channel.name and candidate.attribute == channel.attribute:
            return candidate
    for candidate in fixture.fixture_type.channels:
        if candidate.attribute == channel.attribute:
            return candidate
    return None
