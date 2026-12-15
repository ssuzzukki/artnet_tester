"""Patterns tab: start/stop running test patterns."""

import tkinter as tk
from tkinter import messagebox, ttk

from ..artnet import DMX_CHANNELS, MAX_UNIVERSE
from ..fixture import COLORS
from ..patterns import ChannelChase, ColorCycle, DimmerFade, FixtureChase, PanTiltSweep
from .widgets import parse_float, parse_int


class PatternsTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=8)
        self.app = app

        target = ttk.LabelFrame(self, text="対象 (Fixture系パターン)", padding=6)
        target.pack(fill="x")
        self.target_var = tk.StringVar(value="selected")
        ttk.Radiobutton(target, text="選択中の灯体", value="selected",
                        variable=self.target_var).pack(side="left")
        ttk.Radiobutton(target, text="全灯体", value="all",
                        variable=self.target_var).pack(side="left", padx=10)

        grid = ttk.Frame(self)
        grid.pack(fill="x", pady=8)

        def row(r, title, desc):
            ttk.Label(grid, text=title, font=("", 10, "bold")).grid(row=r, column=0, sticky="w", pady=4)
            ttk.Label(grid, text=desc, foreground="gray").grid(row=r, column=3, sticky="w", padx=8)
            cell = ttk.Frame(grid)
            cell.grid(row=r, column=1, sticky="w", padx=8)
            return cell

        def field(cell, label, default, width=6):
            ttk.Label(cell, text=label).pack(side="left")
            var = tk.StringVar(value=default)
            ttk.Entry(cell, textvariable=var, width=width).pack(side="left", padx=(2, 8))
            return var

        def start_button(r, command):
            ttk.Button(grid, text="▶ Start", command=command).grid(row=r, column=2, padx=4)

        cell = row(0, "Fixture Chase", "1台ずつ Highlight、他は消灯 (パッチ/結線の確認)")
        self.fc_interval = field(cell, "間隔[s]", "1.0")
        start_button(0, self.start_fixture_chase)

        cell = row(1, "Color Cycle", "選んだ色を順番に表示 (LED各色の確認)")
        self.cc_interval = field(cell, "間隔[s]", "1.0")
        self.cc_colors = {}
        for name in COLORS:
            var = tk.BooleanVar(value=name in ("Red", "Green", "Blue", "White"))
            ttk.Checkbutton(cell, text=name, variable=var).pack(side="left")
            self.cc_colors[name] = var
        start_button(1, self.start_color_cycle)

        cell = row(2, "Dimmer Fade", "0→Full→0 を繰り返す (調光カーブ/ちらつき確認)")
        self.df_period = field(cell, "周期[s]", "4.0")
        start_button(2, self.start_dimmer_fade)

        cell = row(3, "Pan/Tilt Sweep", "中心から Pan/Tilt を揺らす (可動範囲/モーター確認)")
        self.pt_period = field(cell, "周期[s]", "8.0")
        self.pt_amount = field(cell, "振幅[%]", "50")
        start_button(3, self.start_pan_tilt)

        cell = row(4, "Channel Chase", "DMXチャンネルを1chずつ点灯 (未知の機器の割当調査)")
        self.ch_universe = field(cell, "U", "0", 5)
        self.ch_from = field(cell, "From", "1", 5)
        self.ch_to = field(cell, "To", "512", 5)
        self.ch_level = field(cell, "Level", "255", 5)
        self.ch_interval = field(cell, "間隔[s]", "0.5", 5)
        start_button(4, self.start_channel_chase)

        stop_row = ttk.Frame(self)
        stop_row.pack(fill="x", pady=(8, 0))
        ttk.Button(stop_row, text="■ Stop (元に戻す)",
                   command=lambda: app.stop_pattern(restore=True)).pack(side="left")
        ttk.Button(stop_row, text="■ Stop (値を保持)",
                   command=lambda: app.stop_pattern(restore=False)).pack(side="left", padx=4)
        ttk.Label(
            self,
            text="パターン開始時の出力を記憶し、「元に戻す」で停止すると開始前の状態に復元します。\n"
                 "パターン実行中にフェーダやモニタを手動操作すると、値を保持したまま停止します。",
            foreground="gray", justify="left",
        ).pack(anchor="w", pady=(8, 0))

    # ----- helpers -----

    def _fixtures(self, require_attr=None):
        if self.target_var.get() == "all":
            fixtures = list(self.app.fixtures)
        else:
            fixtures = self.app.fixtures_tab.selected_fixtures()
        if require_attr:
            fixtures = [
                f for f in fixtures
                if any(c.attribute in require_attr for c in f.fixture_type.channels)
            ]
        if not fixtures:
            raise ValueError(
                "対象の灯体がありません。"
                + ("灯体を選択するか「全灯体」を選んでください。" if not require_attr
                   else f"({' / '.join(require_attr)} を持つ灯体が必要です)")
            )
        return fixtures

    def _start(self, build):
        try:
            pattern = build()
        except ValueError as exc:
            messagebox.showerror("Cannot Start", str(exc))
            return
        self.app.start_pattern(pattern)

    # ----- starters -----

    def start_fixture_chase(self):
        self._start(lambda: FixtureChase(
            self._fixtures(), parse_float(self.fc_interval.get(), "間隔", 0.05, 60)))

    def start_color_cycle(self):
        def build():
            colors = [n for n, v in self.cc_colors.items() if v.get()]
            if not colors:
                raise ValueError("色を1つ以上選んでください。")
            return ColorCycle(self._fixtures(), colors,
                              parse_float(self.cc_interval.get(), "間隔", 0.05, 60))
        self._start(build)

    def start_dimmer_fade(self):
        self._start(lambda: DimmerFade(
            self._fixtures(), parse_float(self.df_period.get(), "周期", 0.2, 120)))

    def start_pan_tilt(self):
        self._start(lambda: PanTiltSweep(
            self._fixtures(require_attr=("Pan", "Tilt")),
            parse_float(self.pt_period.get(), "周期", 0.5, 120),
            parse_float(self.pt_amount.get(), "振幅", 0, 100) / 100,
        ))

    def start_channel_chase(self):
        self._start(lambda: ChannelChase(
            parse_int(self.ch_universe.get(), "Universe", 0, MAX_UNIVERSE),
            parse_int(self.ch_from.get(), "From", 1, DMX_CHANNELS),
            parse_int(self.ch_to.get(), "To", 1, DMX_CHANNELS),
            parse_int(self.ch_level.get(), "Level", 0, 255),
            parse_float(self.ch_interval.get(), "間隔", 0.02, 60),
        ))
