"""Modal dialogs: patching fixtures and defining simple fixture types."""

import tkinter as tk
from tkinter import messagebox, ttk

from ..artnet import DMX_CHANNELS, MAX_UNIVERSE
from ..fixture import Fixture, FixtureType, parse_channel_list
from .widgets import parse_int


class _Dialog(tk.Toplevel):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self.body = ttk.Frame(self, padding=10)
        self.body.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _: self.destroy())

    def _buttons(self, ok_text="OK"):
        row = ttk.Frame(self.body)
        row.grid(column=0, columnspan=4, pady=(10, 0), sticky="e")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text=ok_text, command=self._ok).pack(side="right", padx=4)
        self.bind("<Return>", lambda _: self._ok())

    def show(self):
        self.grab_set()
        self.wait_window()
        return self.result

    def _ok(self):
        raise NotImplementedError


class PatchDialog(_Dialog):
    """Add one or more fixtures (or edit one when `fixture` is given)."""

    def __init__(self, parent, library, existing, fixture=None, preselect=None,
                 next_address=None):
        super().__init__(parent, "Edit Fixture" if fixture else "Add Fixture")
        self.library = library
        self.existing = [f for f in existing if f is not fixture]
        self.fixture = fixture

        self.type_ids = list(library)
        displays = [library[t].display_name() for t in self.type_ids]

        initial_type = fixture.fixture_type.type_id if fixture else (preselect or self.type_ids[0])
        start_universe, start_address = next_address or (0, 1)

        self.type_var = tk.StringVar(value=library[initial_type].display_name())
        self.name_var = tk.StringVar(value=fixture.name if fixture else "")
        self.universe_var = tk.StringVar(value=str(fixture.universe if fixture else start_universe))
        self.address_var = tk.StringVar(value=str(fixture.address if fixture else start_address))
        self.count_var = tk.StringVar(value="1")
        self.step_var = tk.StringVar(value="")

        b = self.body
        b.columnconfigure(1, weight=1)

        ttk.Label(b, text="Type").grid(row=0, column=0, sticky="w")
        self.type_combo = ttk.Combobox(
            b, textvariable=self.type_var, values=displays, state="readonly", width=46
        )
        self.type_combo.grid(row=0, column=1, columnspan=3, sticky="we", pady=2)
        self.type_combo.bind("<<ComboboxSelected>>", self._type_changed)

        ttk.Label(b, text="Name").grid(row=1, column=0, sticky="w")
        ttk.Entry(b, textvariable=self.name_var).grid(
            row=1, column=1, columnspan=3, sticky="we", pady=2)

        ttk.Label(b, text="Universe").grid(row=2, column=0, sticky="w")
        ttk.Entry(b, textvariable=self.universe_var, width=8).grid(row=2, column=1, sticky="w", pady=2)
        ttk.Label(b, text="Address").grid(row=2, column=2, sticky="e", padx=(8, 4))
        ttk.Entry(b, textvariable=self.address_var, width=8).grid(row=2, column=3, sticky="w", pady=2)

        if not fixture:
            ttk.Label(b, text="Count").grid(row=3, column=0, sticky="w")
            ttk.Entry(b, textvariable=self.count_var, width=8).grid(row=3, column=1, sticky="w", pady=2)
            ttk.Label(b, text="Step").grid(row=3, column=2, sticky="e", padx=(8, 4))
            ttk.Entry(b, textvariable=self.step_var, width=8).grid(row=3, column=3, sticky="w", pady=2)

        # Channel list: fixed height with a scrollbar so large GDTF modes
        # never push the buttons off screen.
        self.info_var = tk.StringVar()
        ttk.Label(b, textvariable=self.info_var).grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(8, 2))
        list_frame = ttk.Frame(b)
        list_frame.grid(row=5, column=0, columnspan=4, sticky="nsew")
        self.channel_list = tk.Listbox(list_frame, height=8, activestyle="none",
                                       font=("Consolas", 9))
        bar = ttk.Scrollbar(list_frame, orient="vertical", command=self.channel_list.yview)
        self.channel_list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.channel_list.pack(side="left", fill="both", expand=True)

        self._type_changed()
        self._buttons("Save" if fixture else "Add")

    def _selected_type(self):
        index = self.type_combo.current()
        return self.library[self.type_ids[index]]

    def _type_changed(self, _=None):
        t = self._selected_type()
        hint = "" if self.fixture else "   (Name 空欄で自動命名 / Step 空欄でフットプリント分)"
        self.info_var.set(f"{t.footprint}ch, {len(t.channels)} parameters{hint}")
        self.channel_list.delete(0, "end")
        for c in t.channels:
            offsets = c.offsets[0] if c.resolution == 1 else f"{c.offsets[0]}-{c.offsets[-1]}"
            bits = f" {c.resolution * 8}bit" if c.resolution > 1 else ""
            self.channel_list.insert("end", f"{offsets:>7}  {c.name}{bits}")

    def _ok(self):
        try:
            fixture_type = self._selected_type()
            universe = parse_int(self.universe_var.get(), "Universe", 0, MAX_UNIVERSE)
            address = parse_int(self.address_var.get(), "Start Address", 1, DMX_CHANNELS)
            count = 1
            step = fixture_type.footprint
            if not self.fixture:
                count = parse_int(self.count_var.get(), "Count", 1, DMX_CHANNELS)
                if self.step_var.get().strip():
                    step = parse_int(self.step_var.get(), "Address Step", 1, DMX_CHANNELS)
            base_name = self.name_var.get().strip()

            fixtures = []
            for i in range(count):
                if self.fixture:
                    name = base_name or fixture_type.name
                elif count == 1 and base_name:
                    name = base_name
                else:
                    prefix = base_name or fixture_type.name
                    name = f"{prefix} {self._next_number(prefix) + i}"
                fixture = Fixture(name, fixture_type, universe, address + i * step)
                fixture.validate()
                fixtures.append(fixture)
        except ValueError as exc:
            messagebox.showerror("Invalid Input", str(exc), parent=self)
            return

        overlaps = find_overlaps(fixtures, self.existing)
        if overlaps:
            text = "\n".join(overlaps[:8]) + ("\n..." if len(overlaps) > 8 else "")
            if not messagebox.askyesno(
                "Address Overlap",
                f"アドレスが重複しています:\n{text}\n\nこのまま保存しますか？",
                parent=self,
            ):
                return
        self.result = fixtures
        self.destroy()

    def _next_number(self, prefix):
        highest = 0
        for f in self.existing:
            if f.name.startswith(prefix + " "):
                tail = f.name[len(prefix) + 1:]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        return highest + 1


def find_overlaps(new_fixtures, existing):
    messages = []
    others = list(existing)
    for fixture in new_fixtures:
        for other in others:
            if other.universe == fixture.universe and fixture.occupied() & other.occupied():
                messages.append(
                    f"{fixture.name} (U{fixture.universe} {fixture.address}-{fixture.end_address})"
                    f" ↔ {other.name} ({other.address}-{other.end_address})"
                )
        others.append(fixture)
    return messages


class NewTypeDialog(_Dialog):
    """Define a simple fixture type from a comma separated channel list."""

    def __init__(self, parent, library):
        super().__init__(parent, "New Fixture Type")
        self.library = library
        self.name_var = tk.StringVar()
        self.channels_var = tk.StringVar(value="Dimmer, R, G, B")
        b = self.body
        ttk.Label(b, text="Type Name").grid(row=0, column=0, sticky="w")
        ttk.Entry(b, textvariable=self.name_var, width=40).grid(row=0, column=1, sticky="we", pady=2)
        ttk.Label(b, text="Channels").grid(row=1, column=0, sticky="w")
        ttk.Entry(b, textvariable=self.channels_var, width=40).grid(row=1, column=1, sticky="we", pady=2)
        ttk.Label(
            b,
            text=(
                "カンマ区切りでチャンネル順に入力します。\n"
                "16bit は「Pan/16」のように指定 (粗→細の2chを使用)。\n"
                "Dimmer, R, G, B, W, A, UV, Pan, Tilt, Strobe, Zoom などの名前は\n"
                "属性として認識され、Highlight や色ボタンで使われます。"
            ),
            foreground="gray",
            justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self._buttons("Create")

    def _ok(self):
        name = self.name_var.get().strip()
        try:
            if not name:
                raise ValueError("Type Name must not be empty.")
            if name in self.library:
                raise ValueError(f"Type '{name}' already exists.")
            channels = parse_channel_list(self.channels_var.get())
        except ValueError as exc:
            messagebox.showerror("Invalid Input", str(exc), parent=self)
            return
        self.result = FixtureType(name=name, channels=channels, source="custom")
        self.destroy()
