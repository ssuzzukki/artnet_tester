"""Running test patterns (chases, color cycles, fades, sweeps).

A pattern writes into the sender's DMX buffers on every tick. The engine takes
a snapshot when a pattern starts and restores it on stop, so a test never
leaves the rig in a modified state unless the user wants to keep it.
"""

import math
import time

from .fixture import (
    COLORS,
    color_values,
    has_intensity,
    highlight_values,
    intensity_values,
)


class Pattern:
    label = "Pattern"

    def apply(self, sender, elapsed):
        raise NotImplementedError

    def describe(self):
        return self.label


class ChannelChase(Pattern):
    """Light one DMX channel at a time across a range of a universe."""

    label = "Channel Chase"

    def __init__(self, universe, start, end, level=255, interval=0.5):
        if start > end:
            start, end = end, start
        self.universe, self.start, self.end = universe, start, end
        self.level, self.interval = level, max(0.02, interval)
        self.current = None

    def apply(self, sender, elapsed):
        count = self.end - self.start + 1
        step = int(elapsed / self.interval) % count
        channel = self.start + step
        if channel == self.current:
            return
        values = {ch: 0 for ch in range(self.start, self.end + 1)}
        values[channel] = self.level
        sender.set_values(self.universe, values)
        self.current = channel

    def describe(self):
        return f"{self.label}: U{self.universe} ch{self.current or self.start} ({self.start}-{self.end})"


class FixtureChase(Pattern):
    """Highlight each fixture in turn; the others are set to intensity 0."""

    label = "Fixture Chase"

    def __init__(self, fixtures, interval=1.0):
        self.fixtures = list(fixtures)
        self.interval = max(0.05, interval)
        self.current = None

    def apply(self, sender, elapsed):
        if not self.fixtures:
            return
        index = int(elapsed / self.interval) % len(self.fixtures)
        if index == self.current:
            return
        for i, fixture in enumerate(self.fixtures):
            if i == index:
                fixture.write_values(sender, highlight_values(fixture.fixture_type))
            else:
                fixture.write_values(sender, intensity_values(fixture.fixture_type, 0))
        self.current = index

    def describe(self):
        if self.current is None or not self.fixtures:
            return self.label
        return f"{self.label}: {self.fixtures[self.current].name}"


class ColorCycle(Pattern):
    label = "Color Cycle"

    def __init__(self, fixtures, colors=("Red", "Green", "Blue", "White"), interval=1.0):
        self.fixtures = list(fixtures)
        self.colors = [c for c in colors if c in COLORS] or ["White"]
        self.interval = max(0.05, interval)
        self.current = None

    def apply(self, sender, elapsed):
        index = int(elapsed / self.interval) % len(self.colors)
        if index == self.current:
            return
        color = self.colors[index]
        for fixture in self.fixtures:
            values = color_values(fixture.fixture_type, color)
            if has_intensity(fixture.fixture_type):
                values.update(intensity_values(fixture.fixture_type, 1.0))
            fixture.write_values(sender, values)
        self.current = index

    def describe(self):
        if self.current is None:
            return self.label
        return f"{self.label}: {self.colors[self.current]}"


class DimmerFade(Pattern):
    """Smooth 0 -> full -> 0 intensity fade (checks dimmer curves / flicker)."""

    label = "Dimmer Fade"

    def __init__(self, fixtures, period=4.0):
        self.fixtures = list(fixtures)
        self.period = max(0.2, period)
        self.level = 0.0

    def apply(self, sender, elapsed):
        self.level = (1 - math.cos(2 * math.pi * elapsed / self.period)) / 2
        for fixture in self.fixtures:
            fixture.write_values(sender, intensity_values(fixture.fixture_type, self.level))

    def describe(self):
        return f"{self.label}: {round(self.level * 100):3d}%"


class PanTiltSweep(Pattern):
    """Sweep Pan and Tilt through a range around the center (Lissajous)."""

    label = "Pan/Tilt Sweep"

    def __init__(self, fixtures, period=8.0, amount=0.5):
        self.fixtures = list(fixtures)
        self.period = max(0.5, period)
        self.amount = max(0.0, min(1.0, amount))

    def apply(self, sender, elapsed):
        phase = 2 * math.pi * elapsed / self.period
        pan = 0.5 + 0.5 * self.amount * math.sin(phase)
        tilt = 0.5 + 0.5 * self.amount * math.sin(phase * 2)
        for fixture in self.fixtures:
            values = {}
            for c in fixture.fixture_type.channels:
                if c.attribute == "Pan":
                    values[c] = round(c.max_value * pan)
                elif c.attribute == "Tilt":
                    values[c] = round(c.max_value * tilt)
            fixture.write_values(sender, values)


class PatternEngine:
    def __init__(self, sender, clock=time.monotonic):
        self.sender = sender
        self.clock = clock
        self.pattern = None
        self._snapshot = None
        self._start = 0.0

    @property
    def running(self):
        return self.pattern is not None

    def start(self, pattern):
        self.stop(restore=True)
        self._snapshot = self.sender.snapshot()
        self._start = self.clock()
        self.pattern = pattern
        self.tick()

    def tick(self):
        if self.pattern is not None:
            self.pattern.apply(self.sender, self.clock() - self._start)

    def stop(self, restore=True):
        if self.pattern is None:
            return
        self.pattern = None
        if restore and self._snapshot is not None:
            self.sender.restore(self._snapshot)
        self._snapshot = None

    def status(self):
        return self.pattern.describe() if self.pattern else "No pattern running"
