"""Main window."""

import json
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ..artnet import ArtNetSender
from ..fixture import builtin_types
from ..gdtf import load_gdtf
from ..patterns import PatternEngine
from ..state import TesterState, load_state_file, save_state_file
from .dialogs import NewTypeDialog, PatchDialog
from .fixture_list import FixtureList
from .monitor_tab import MonitorTab
from .patterns_tab import PatternsTab
from .preview import Preview
from .programmer import Programmer

TICK_MS = 25
UI_REFRESH_EVERY = 4  # ticks (100 ms)


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("ArtNet Tester")
        self.sender = ArtNetSender()
        self.engine = PatternEngine(self.sender)
        self.library = {t.type_id: t for t in builtin_types()}
        self.fixtures = []
        self.selection = []  # [(fixture, part or None)]
        self._tick_count = 0
        self._tick_job = None

        self._build_ui()
        self._tick()

    # ----- UI -----

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Target IP").pack(side="left")
        self.ip_var = tk.StringVar(value=self.sender.target_ip)
        ip_entry = ttk.Entry(top, width=16, textvariable=self.ip_var)
        ip_entry.pack(side="left", padx=4)
        ip_entry.bind("<Return>", lambda _: self.apply_ip())
        ttk.Button(top, text="Apply", command=self.apply_ip).pack(side="left")

        self.output_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Output", variable=self.output_var,
                        command=self._output_toggled).pack(side="left", padx=(12, 0))
        tk.Button(top, text="BLACKOUT", bg="#c62828", fg="white", font=("", 9, "bold"),
                  command=self.blackout).pack(side="left", padx=8)

        ttk.Button(top, text="Export JSON", command=self.export_json).pack(side="right")
        ttk.Button(top, text="Import JSON", command=self.import_json).pack(side="right", padx=4)

        status = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        status.pack(side="bottom", fill="x")
        self.status_var = tk.StringVar()
        self.status_label = ttk.Label(status, textvariable=self.status_var, anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True)
        self.pattern_var = tk.StringVar()
        ttk.Label(status, textvariable=self.pattern_var, foreground="#1565c0").pack(side="left")
        # Shown only while a pattern runs.
        self.pattern_buttons = ttk.Frame(status)
        ttk.Button(self.pattern_buttons, text="■ Stop",
                   command=lambda: self.stop_pattern(restore=True)).pack(side="left")
        ttk.Button(self.pattern_buttons, text="Keep",
                   command=lambda: self.stop_pattern(restore=False)).pack(side="left", padx=(2, 0))

        # Layout: [preview / patch list | programmer] on top,
        # [monitor / patterns] below. Both dividers can be dragged.
        self.vpane = ttk.PanedWindow(self.root, orient="vertical")
        self.vpane.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        upper = ttk.PanedWindow(self.vpane, orient="horizontal")
        self.vpane.add(upper, weight=3)
        self.left_tabs = ttk.Notebook(upper)
        upper.add(self.left_tabs, weight=2)
        self.preview = Preview(self.left_tabs, self)
        self.fixture_list = FixtureList(self.left_tabs, self)
        self.left_tabs.add(self.preview, text="  Preview  ")
        self.left_tabs.add(self.fixture_list, text="  Patch  ")
        self.programmer = Programmer(upper, self)
        upper.add(self.programmer, weight=3)

        self.notebook = ttk.Notebook(self.vpane)
        self.vpane.add(self.notebook, weight=2)
        self.monitor_tab = MonitorTab(self.notebook, self)
        self.patterns_tab = PatternsTab(self.notebook, self)
        self.notebook.add(self.monitor_tab, text="  Monitor  ")
        self.notebook.add(self.patterns_tab, text="  Patterns  ")
        self.root.after(50, lambda: self.vpane.sashpos(0, int(self.root.winfo_height() * 0.58)))

        self.root.bind_all("<Escape>", lambda _: self.stop_pattern(restore=True))
        self._refresh_status()

    def _tick(self):
        self.engine.tick()
        self._tick_count += 1
        if self._tick_count % UI_REFRESH_EVERY == 0:
            self._refresh_status()
            self.programmer.refresh_values()
            if self.left_tabs.index(self.left_tabs.select()) == 0:
                self.preview.refresh()
            if self.notebook.index(self.notebook.select()) == 0:
                self.monitor_tab.refresh()
        self._tick_job = self.root.after(TICK_MS, self._tick)

    def _refresh_status(self):
        target_ip, error, enabled = self.sender.get_status()
        if error:
            self.status_var.set(error)
            self.status_label.configure(foreground="red")
        elif not enabled:
            self.status_var.set(f"Output OFF  ({target_ip})")
            self.status_label.configure(foreground="#b26a00")
        else:
            universes = self.sender.active_universes()
            u_text = ", ".join(map(str, universes[:8])) + ("…" if len(universes) > 8 else "")
            self.status_var.set(
                f"→ {target_ip}   Universe {u_text or '-'}   {len(self.fixtures)} fixtures"
            )
            self.status_label.configure(foreground="")
        self.pattern_var.set(self.engine.status() if self.engine.running else "")
        if self.engine.running and not self.pattern_buttons.winfo_manager():
            self.pattern_buttons.pack(side="left", padx=(6, 0))
        elif not self.engine.running and self.pattern_buttons.winfo_manager():
            self.pattern_buttons.pack_forget()

    def refresh_all(self, select=None):
        for fixture in self.fixtures:
            self.sender.ensure_universe(fixture.universe)
        if select is not None:
            self.selection = [(f, None) for f in select]
        self.preview.place_unplaced()
        self.preview.redraw()
        self.monitor_tab.rebuild_patch_map()
        self.fixture_list.refresh()
        self.set_selection(self.selected_targets())
        self._refresh_status()

    # ----- output -----

    def apply_ip(self):
        try:
            self.ip_var.set(self.sender.set_ip(self.ip_var.get()))
        except ValueError as exc:
            messagebox.showerror("Invalid IP", str(exc))
        self._refresh_status()

    def _output_toggled(self):
        self.sender.set_output_enabled(self.output_var.get())
        self._refresh_status()

    def blackout(self):
        self.engine.stop(restore=False)
        self.programmer.cancel_highlight(restore=False)
        self.sender.blackout()
        self._refresh_status()

    # ----- patterns -----

    def start_pattern(self, pattern):
        self.programmer.cancel_highlight(restore=True)
        self.engine.start(pattern)
        self._refresh_status()

    def stop_pattern(self, restore=True):
        if self.engine.running:
            self.engine.stop(restore=restore)
            self._refresh_status()

    # ----- selection -----

    def selected_targets(self):
        """[(fixture, part)] - part is a cell name, or None for the whole fixture."""
        alive = set(self.fixtures)
        return [(f, p) for f, p in self.selection if f in alive]

    def selected_fixtures(self):
        result = []
        for fixture, _ in self.selected_targets():
            if fixture not in result:
                result.append(fixture)
        return result

    def set_selection(self, targets, source=None):
        unique = []
        for target in targets:
            if target not in unique:
                unique.append(target)
        self.selection = unique
        if source != "list":
            self.fixture_list.show_selection(self.selected_fixtures())
        self.preview.redraw_selection()
        self.programmer.selection_changed()
        self.monitor_tab.selection_changed()

    # ----- patch -----

    def conflicting_fixtures(self):
        conflicts = set()
        for i, a in enumerate(self.fixtures):
            for b in self.fixtures[i + 1:]:
                if a.universe == b.universe and a.occupied() & b.occupied():
                    conflicts.update((a, b))
        return conflicts

    def _next_free_address(self):
        if not self.fixtures:
            return 0, 1
        last = self.fixtures[-1]
        if last.end_address < 512:
            return last.universe, last.end_address + 1
        return last.universe + 1, 1

    def add_fixtures(self, preselect=None):
        dialog = PatchDialog(self.root, self.library, self.fixtures, preselect=preselect,
                             next_address=self._next_free_address())
        result = dialog.show()
        if result:
            self.fixtures.extend(result)
            self.refresh_all(select=result)

    def edit_fixture(self):
        selected = self.selected_fixtures()
        if len(selected) != 1:
            messagebox.showinfo("Edit Fixture", "編集する灯体を1台だけ選択してください。")
            return
        fixture = selected[0]
        result = PatchDialog(self.root, self.library, self.fixtures, fixture=fixture).show()
        if result:
            new = result[0]
            fixture.name, fixture.fixture_type = new.name, new.fixture_type
            fixture.universe, fixture.address = new.universe, new.address
            self.refresh_all(select=[fixture])

    def delete_fixtures(self):
        selected = self.selected_fixtures()
        if not selected:
            return
        if not messagebox.askyesno("Delete", f"{len(selected)} 台の灯体をパッチから削除しますか？\n"
                                             "(送信中のDMX値はそのまま残ります)"):
            return
        self.fixtures = [f for f in self.fixtures if f not in selected]
        self.refresh_all(select=[])

    def new_type(self):
        fixture_type = NewTypeDialog(self.root, self.library).show()
        if fixture_type:
            self.library[fixture_type.type_id] = fixture_type
            self.add_fixtures(preselect=fixture_type.type_id)

    def import_gdtf(self):
        path = filedialog.askopenfilename(
            title="Import GDTF",
            filetypes=[("GDTF files", "*.gdtf"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            types, warnings = load_gdtf(path)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("GDTF Import Failed", str(exc))
            return

        added, kept = [], []
        for fixture_type in types:
            if fixture_type.type_id in self.library:
                kept.append(fixture_type.type_id)
            else:
                self.library[fixture_type.type_id] = fixture_type
                added.append(fixture_type)

        lines = [f"{len(added)} モードを追加しました:"]
        lines += [f"  • {t.mode} ({t.footprint}ch)" for t in added]
        if kept:
            lines.append(f"既に読み込み済みのためスキップ: {len(kept)} モード")
        if warnings:
            lines.append("")
            lines += [f"⚠ {w}" for w in warnings]
        messagebox.showinfo("GDTF Imported", "\n".join(lines))

        first = added[0].type_id if added else (kept[0] if kept else None)
        if first and messagebox.askyesno("Patch", "続けてこの灯体をパッチしますか？"):
            self.add_fixtures(preselect=first)

    # ----- state files -----

    def import_json(self):
        path = filedialog.askopenfilename(
            title="Import State JSON",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            state = load_state_file(path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            messagebox.showerror("Import Failed", str(exc))
            return

        self.engine.stop(restore=False)
        self.programmer.cancel_highlight(restore=False)
        self.preview._fitted = False
        self.library = {t.type_id: t for t in builtin_types()}
        for fixture_type in state.fixture_types:
            self.library[fixture_type.type_id] = fixture_type
        self.fixtures = list(state.fixtures)
        self.ip_var.set(self.sender.set_ip(state.target_ip))
        self.sender.load_universes(state.dmx)
        self.refresh_all(select=[])

    def export_json(self):
        path = filedialog.asksaveasfilename(
            title="Export State JSON",
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        target_ip, _, _ = self.sender.get_status()
        state = TesterState(
            target_ip=target_ip,
            fixture_types=[t for t in self.library.values() if t.source != "builtin"],
            fixtures=list(self.fixtures),
            dmx=self.sender.snapshot(),
        )
        try:
            save_state_file(path, state)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Export Failed", str(exc))

    def stop(self):
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        self.sender.stop()
