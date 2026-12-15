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
        if channel.resolution > 1:
            addr_text += f"  {channel.resolution * 8}bit"
        ttk.Label(self.frame, text=channel.name, width=10, anchor="center",
                  font=("", 9, "bold")).pack()
        ttk.Label(self.frame, text=addr_text, foreground="gray", font=("", 8)).pack()

        self.scale = tk.Scale(
            self.frame, from_=channel.max_value, to=0, orient="vertical",
            length=240, showvalue=False, command=self._scale_moved,
        )
        self.scale.pack(pady=4)
        self.scale.bind("<ButtonPress-1>", lambda _: self._set_drag(True))
        self.scale.bind("<ButtonRelease-1>", lambda _: self._set_drag(False))
        self.scale.bind("<MouseWheel>", self._wheel)

        row = ttk.Frame(self.frame)
        row.pack()
        self.value_var = tk.StringVar()
        self.entry = ttk.Entry(row, width=6, justify="center", textvariable=self.value_var)
        self.entry.pack(side="left")
        self.entry.bind("<Return>", self._entry_committed)
        self.entry.bind("<FocusOut>", self._entry_committed)

        # 0 / Default / Full and GDTF presets live in one small menu.
        menu_button = ttk.Menubutton(row, text="★" if channel.presets else "", width=1 if channel.presets else 0)
        menu = tk.Menu(menu_button, tearoff=False)
        menu.add_command(label="0", command=lambda: self.set(0))
        menu.add_command(label=f"Default ({channel.default})",
                         command=lambda: self.set(channel.default))
        menu.add_command(label=f"Full ({channel.max_value})",
                         command=lambda: self.set(channel.max_value))
        if channel.presets:
            menu.add_separator()
            for label, value in channel.presets:
                menu.add_command(label=f"{value:>5}  {label}",
                                 command=lambda v=value: self.set(v))
        menu_button["menu"] = menu
        menu_button.pack(side="left", padx=(2, 0))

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
        ttk.Button(buttons, text="GDTF...", command=app.import_gdtf).pack(side="left", padx=2)
        ttk.Button(buttons, text="New Type", command=app.new_type).pack(side="left")

        columns = ("name", "type", "address")
        self.tree = ttk.Treeview(left, columns=columns, show="headings", selectmode="extended")
        for col, text, width, anchor in (
            ("name", "Name", 120, "w"),
            ("type", "Type", 160, "w"),
            ("address", "U.Addr", 80, "center"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col != "address"))
        self.tree.tag_configure("conflict", foreground="red")
        ybar = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ybar.set)
        ybar.pack(side="right", fill="y", pady=4)
        self.tree.pack(fill="both", expand=True, pady=4)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.rebuild_controls())
        self.tree.bind("<Double-1>", lambda _: app.edit_fixture())
        self.tree.bind("<Delete>", lambda _: app.delete_fixtures())
        self.tree.bind("<Control-a>", self._select_all)

        self.context_menu = tk.Menu(self.tree, tearoff=False)
        self.context_menu.add_command(label="Edit...", command=app.edit_fixture)
        self.context_menu.add_command(label="Delete", command=app.delete_fixtures)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Select All", command=self._select_all)
        self.tree.bind("<Button-3>", self._show_context_menu)

        # ----- right: quick actions + channel controls -----
        right = ttk.Frame(paned, padding=4)
        paned.add(right, weight=3)

        self.title_var = tk.StringVar(value="灯体を選択してください")
        ttk.Label(right, textvariable=self.title_var, font=("", 10, "bold")).pack(anchor="w")

        quick = ttk.Frame(right)
        quick.pack(fill="x", pady=4)
        for text, command in (
            ("Highlight", self.highlight),
            ("Full", lambda: self.intensity(1.0)),
            ("Off", lambda: self.intensity(0.0)),
            ("Home", self.home),
            ("Zero", self.zero),
        ):
            ttk.Button(quick, text=text, width=9, command=command).pack(side="left", padx=(0, 2))
        ttk.Separator(quick, orient="vertical").pack(side="left", fill="y", padx=8)
        for name, short in zip(COLORS, ("R", "G", "B", "W", "C", "M", "Y", "A", "UV")):
            tk.Button(
                quick, text=short, width=3, relief="flat", bg=COLOR_SWATCH[name],
                activebackground=COLOR_SWATCH[name],
                fg="white" if name in ("Blue", "UV", "Red", "Magenta") else "black",
                command=lambda n=name: self.color(n),
            ).pack(side="left", padx=1)

        self.scroll = HScrollFrame(right)
        self.scroll.pack(fill="both", expand=True)

    def _show_context_menu(self, event):
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        self.context_menu.tk_popup(event.x_root, event.y_root)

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
                    f"{fixture.universe}.{fixture.address}-{fixture.end_address}",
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
            self.title_var.set(f"{primary.name}  —  {primary.fixture_type.type_id}")
        else:
            self.title_var.set(f"{len(fixtures)} fixtures を同時操作  —  {primary.fixture_type.type_id}")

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
            if has_intensity(fixture_type):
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
