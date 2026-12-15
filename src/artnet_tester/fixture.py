"""Fixture type definitions, patched fixture instances and attribute helpers.

A FixtureType is a list of ChannelDefs. A ChannelDef can carry GDTF style
channel functions (DMX ranges with names, physical values and channel sets,
optionally linked to a wheel) so the UI can show what a value *means*.
"""

import colorsys
from dataclasses import dataclass, field

from .artnet import DMX_CHANNELS, MAX_UNIVERSE

MAX_OFFSET_BYTES = 4

GROUP_ORDER = ["Dimmer", "Position", "Gobo", "Color", "Beam", "Focus",
               "Shapers", "Control", "Video", "Other"]


def validate_int_range(value, name, min_value, max_value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if not (min_value <= value <= max_value):
        raise ValueError(f"{name} must be between {min_value} and {max_value}.")
    return value


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    return float(value)


def _require_str(value, name, allow_empty=False):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string.")
    value = value.strip()
    if not value and not allow_empty:
        raise ValueError(f"{name} must not be empty.")
    return value


def _check_keys(data, allowed, where):
    unknown = set(data) - set(allowed)
    if unknown:
        raise ValueError(f"{where} has unknown key(s): {', '.join(sorted(unknown))}")


# =========================
# Attribute helpers
# =========================

_GROUP_PREFIXES = [
    ("Dimmer", ("Dimmer",)),
    ("Position", ("Pan", "Tilt", "Position", "XYZ_", "Rot_", "Scale_")),
    ("Color", ("Color", "CTO", "CTC", "CTB", "Tint", "HSB_", "CIE_")),
    ("Gobo", ("Gobo", "Animation", "Media")),
    ("Beam", ("Shutter", "Strobe", "Iris", "Prism", "Frost", "Effects", "Beam")),
    ("Focus", ("Zoom", "Focus")),
    ("Shapers", ("Blade", "Shaper", "KeyStone")),
    ("Control", ("Control", "Fan", "Lamp", "Reset", "Function", "Dummy",
                 "Fixture", "Display", "Fog", "Haze", "Pump", "DMXInput", "Mode")),
    ("Video", ("Video",)),
]


def attribute_group(attribute):
    for group, prefixes in _GROUP_PREFIXES:
        if attribute.startswith(prefixes):
            return group
    return "Other"


def group_sort_key(group):
    if group in GROUP_ORDER:
        return GROUP_ORDER.index(group)
    return GROUP_ORDER.index("Other") - 0.5  # unknown GDTF groups before "Other"


def is_intensity(attr):
    return attr == "Dimmer"


def is_color_add(attr):
    return attr.startswith("ColorAdd_") or attr.startswith("ColorRGB_")


def is_color_sub(attr):
    return attr.startswith("ColorSub_")


def is_color_mix(attr):
    return is_color_add(attr) or is_color_sub(attr)


# =========================
# Channel functions / wheels
# =========================

@dataclass(eq=False)
class ChannelSetDef:
    name: str
    dmx_from: int
    dmx_to: int
    wheel_slot: int | None = None

    @property
    def center(self):
        return (self.dmx_from + self.dmx_to) // 2

    def to_dict(self):
        data = {"name": self.name, "from": self.dmx_from, "to": self.dmx_to}
        if self.wheel_slot is not None:
            data["slot"] = self.wheel_slot
        return data

    @classmethod
    def from_dict(cls, data, where, max_value):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(data, {"name", "from", "to", "slot"}, where)
        name = _require_str(data.get("name", ""), f"{where}.name", allow_empty=True)
        lo = validate_int_range(data.get("from"), f"{where}.from", 0, max_value)
        hi = validate_int_range(data.get("to", lo), f"{where}.to", lo, max_value)
        slot = data.get("slot")
        if slot is not None:
            slot = validate_int_range(slot, f"{where}.slot", 1, 65535)
        return cls(name, lo, hi, slot)


@dataclass(eq=False)
class ChannelFunction:
    name: str
    attribute: str
    dmx_from: int
    dmx_to: int
    default: int
    physical_from: float = 0.0
    physical_to: float = 1.0
    unit: str = ""
    wheel: str | None = None
    sets: list = field(default_factory=list)  # [ChannelSetDef]

    def physical(self, value):
        span = self.dmx_to - self.dmx_from
        ratio = 0.0 if span <= 0 else (value - self.dmx_from) / span
        return self.physical_from + ratio * (self.physical_to - self.physical_from)

    def has_physical(self):
        return self.unit != "" and self.physical_from != self.physical_to

    def set_at(self, value):
        for channel_set in self.sets:
            if channel_set.dmx_from <= value <= channel_set.dmx_to:
                return channel_set
        return None

    def to_dict(self):
        data = {
            "name": self.name,
            "attribute": self.attribute,
            "from": self.dmx_from,
            "to": self.dmx_to,
            "default": self.default,
        }
        if self.unit:
            data.update(unit=self.unit, physical_from=self.physical_from,
                        physical_to=self.physical_to)
        if self.wheel:
            data["wheel"] = self.wheel
        if self.sets:
            data["sets"] = [s.to_dict() for s in self.sets]
        return data

    @classmethod
    def from_dict(cls, data, where, max_value):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(data, {"name", "attribute", "from", "to", "default", "unit",
                           "physical_from", "physical_to", "wheel", "sets"}, where)
        name = _require_str(data.get("name", ""), f"{where}.name")
        attribute = _require_str(data.get("attribute", name), f"{where}.attribute")
        lo = validate_int_range(data.get("from", 0), f"{where}.from", 0, max_value)
        hi = validate_int_range(data.get("to", max_value), f"{where}.to", lo, max_value)
        default = validate_int_range(data.get("default", lo), f"{where}.default", 0, max_value)
        unit = _require_str(data.get("unit", ""), f"{where}.unit", allow_empty=True)
        pf = _number(data.get("physical_from", 0), f"{where}.physical_from")
        pt = _number(data.get("physical_to", 1), f"{where}.physical_to")
        wheel = data.get("wheel")
        if wheel is not None:
            wheel = _require_str(wheel, f"{where}.wheel")
        sets = data.get("sets", [])
        if not isinstance(sets, list):
            raise ValueError(f"{where}.sets must be a list.")
        parsed = [ChannelSetDef.from_dict(s, f"{where}.sets[{i}]", max_value)
                  for i, s in enumerate(sets)]
        return cls(name, attribute, lo, hi, default, pf, pt, unit, wheel, parsed)


@dataclass(eq=False)
class WheelSlot:
    name: str
    color: str | None = None  # "#rrggbb" swatch
    image: bytes | None = None  # PNG data (session only, not saved to JSON)


# =========================
# Channel / Fixture type
# =========================

@dataclass(eq=False)
class ChannelDef:
    name: str
    attribute: str
    offsets: list  # relative addresses (1-based), most significant byte first
    default: int = 0
    highlight: int | None = None
    presets: list = field(default_factory=list)  # [(label, value)] for simple types
    functions: list = field(default_factory=list)  # [ChannelFunction]
    group: str = ""  # feature group; derived from attribute when empty
    part: str = ""  # cell (GDTF GeometryReference) this channel belongs to; "" = whole fixture

    def __post_init__(self):
        if not self.group:
            self.group = attribute_group(self.attribute)

    @property
    def resolution(self):
        return len(self.offsets)

    @property
    def max_value(self):
        return 256 ** len(self.offsets) - 1

    def function_at(self, value):
        for function in self.functions:
            if function.dmx_from <= value <= function.dmx_to:
                return function
        return None

    def wheel_slots(self, wheel):
        """[(slot index, ChannelSetDef)] selecting slots of `wheel` (first index function)."""
        for function in self.functions:
            if function.wheel != wheel:
                continue
            slots = [(s.wheel_slot, s) for s in function.sets if s.wheel_slot]
            if slots:
                seen, result = set(), []
                for index, channel_set in slots:
                    if index not in seen:
                        seen.add(index)
                        result.append((index, channel_set))
                return result
        return []

    def wheels(self):
        names = []
        for function in self.functions:
            if function.wheel and function.wheel not in names:
                names.append(function.wheel)
        return names

    def to_dict(self):
        data = {
            "name": self.name,
            "attribute": self.attribute,
            "offsets": list(self.offsets),
            "default": self.default,
        }
        if self.group != attribute_group(self.attribute):
            data["group"] = self.group
        if self.part:
            data["part"] = self.part
        if self.highlight is not None:
            data["highlight"] = self.highlight
        if self.presets:
            data["presets"] = [{"name": n, "value": v} for n, v in self.presets]
        if self.functions:
            data["functions"] = [f.to_dict() for f in self.functions]
        return data

    @classmethod
    def from_dict(cls, data, where="channel"):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(
            data,
            {"name", "attribute", "offsets", "default", "highlight", "presets",
             "functions", "group", "part"},
            where,
        )
        if "name" not in data or "offsets" not in data:
            raise ValueError(f"{where}: 'name' and 'offsets' are required.")
        name = _require_str(data["name"], f"{where}.name")
        attribute = _require_str(
            data.get("attribute", guess_attribute(name)), f"{where}.attribute"
        )
        offsets = data["offsets"]
        if not isinstance(offsets, list) or not (1 <= len(offsets) <= MAX_OFFSET_BYTES):
            raise ValueError(
                f"{where}.offsets must be a list of 1 to {MAX_OFFSET_BYTES} integers."
            )
        offsets = [
            validate_int_range(o, f"{where}.offsets[{i}]", 1, DMX_CHANNELS)
            for i, o in enumerate(offsets)
        ]
        group = _require_str(data.get("group", ""), f"{where}.group", allow_empty=True)
        part = _require_str(data.get("part", ""), f"{where}.part", allow_empty=True)
        channel = cls(name=name, attribute=attribute, offsets=offsets, group=group, part=part)
        channel.default = validate_int_range(
            data.get("default", 0), f"{where}.default", 0, channel.max_value
        )
        if data.get("highlight") is not None:
            channel.highlight = validate_int_range(
                data["highlight"], f"{where}.highlight", 0, channel.max_value
            )
        presets = data.get("presets", [])
        if not isinstance(presets, list):
            raise ValueError(f"{where}.presets must be a list.")
        for i, preset in enumerate(presets):
            pw = f"{where}.presets[{i}]"
            if not isinstance(preset, dict):
                raise ValueError(f"{pw} must be an object.")
            _check_keys(preset, {"name", "value"}, pw)
            label = _require_str(preset.get("name", ""), f"{pw}.name")
            value = validate_int_range(
                preset.get("value"), f"{pw}.value", 0, channel.max_value
            )
            channel.presets.append((label, value))
        functions = data.get("functions", [])
        if not isinstance(functions, list):
            raise ValueError(f"{where}.functions must be a list.")
        channel.functions = [
            ChannelFunction.from_dict(f, f"{where}.functions[{i}]", channel.max_value)
            for i, f in enumerate(functions)
        ]
        return channel


@dataclass(eq=False)
class FixtureType:
    name: str
    channels: list
    manufacturer: str = ""
    mode: str = ""
    source: str = "custom"  # builtin / custom / gdtf
    wheels: dict = field(default_factory=dict)  # name -> [WheelSlot]
    part_positions: dict = field(default_factory=dict)  # part -> (x, y) from GDTF

    @property
    def parts(self):
        """Cells of a multi-cell fixture (pixel bar, matrix ...), in patch order."""
        names = []
        for c in self.channels:
            if c.part and c.part not in names:
                names.append(c.part)
        return names

    def part_channels(self, part):
        """Channels of one cell, or all channels when part is None."""
        if part is None:
            return list(self.channels)
        return [c for c in self.channels if c.part == part]

    def part_grid(self):
        """{part: (column, row)} layout of the cells (from GDTF positions if any)."""
        parts = self.parts
        positions = {p: self.part_positions[p] for p in parts if p in self.part_positions}
        if len(positions) == len(parts) and parts:
            xs = sorted({round(x, 4) for x, _ in positions.values()})
            ys = sorted({round(y, 4) for _, y in positions.values()}, reverse=True)
            if len(xs) * len(ys) >= len(parts):
                return {p: (xs.index(round(positions[p][0], 4)), ys.index(round(positions[p][1], 4)))
                        for p in parts}
        return {p: (i, 0) for i, p in enumerate(parts)}

    @property
    def type_id(self):
        parts = [p for p in (self.manufacturer, self.name) if p]
        base = " ".join(parts)
        return f"{base} / {self.mode}" if self.mode else base

    @property
    def footprint(self):
        return max((max(c.offsets) for c in self.channels), default=0)

    def display_name(self):
        return f"{self.type_id} ({self.footprint}ch)"

    def to_dict(self):
        data = {"name": self.name}
        if self.manufacturer:
            data["manufacturer"] = self.manufacturer
        if self.mode:
            data["mode"] = self.mode
        data["source"] = self.source
        data["channels"] = [c.to_dict() for c in self.channels]
        if self.part_positions:
            data["part_positions"] = {k: list(v) for k, v in self.part_positions.items()}
        if self.wheels:
            data["wheels"] = {
                name: [{"name": s.name, **({"color": s.color} if s.color else {})}
                       for s in slots]
                for name, slots in self.wheels.items()
            }
        return data

    @classmethod
    def from_dict(cls, data, where="fixture_type"):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(data, {"name", "manufacturer", "mode", "source", "channels", "wheels",
                           "part_positions"}, where)
        name = _require_str(data.get("name", ""), f"{where}.name")
        manufacturer = _require_str(
            data.get("manufacturer", ""), f"{where}.manufacturer", allow_empty=True
        )
        mode = _require_str(data.get("mode", ""), f"{where}.mode", allow_empty=True)
        source = data.get("source", "custom")
        if source not in ("custom", "gdtf", "builtin"):
            raise ValueError(f"{where}.source must be 'custom', 'gdtf' or 'builtin'.")
        channels = data.get("channels")
        if not isinstance(channels, list) or not channels:
            raise ValueError(f"{where}.channels must be a non-empty list.")
        parsed = [
            ChannelDef.from_dict(c, f"{where}.channels[{i}]")
            for i, c in enumerate(channels)
        ]
        wheels = {}
        raw_wheels = data.get("wheels", {})
        if not isinstance(raw_wheels, dict):
            raise ValueError(f"{where}.wheels must be an object.")
        for wheel_name, slots in raw_wheels.items():
            ww = f"{where}.wheels[{wheel_name}]"
            if not isinstance(slots, list):
                raise ValueError(f"{ww} must be a list.")
            wheels[wheel_name] = []
            for i, slot in enumerate(slots):
                if not isinstance(slot, dict):
                    raise ValueError(f"{ww}[{i}] must be an object.")
                _check_keys(slot, {"name", "color"}, f"{ww}[{i}]")
                color = slot.get("color")
                if color is not None and not (isinstance(color, str) and len(color) == 7
                                              and color.startswith("#")):
                    raise ValueError(f"{ww}[{i}].color must be '#rrggbb'.")
                wheels[wheel_name].append(
                    WheelSlot(_require_str(slot.get("name", ""), f"{ww}[{i}].name", True), color)
                )
        positions = {}
        raw_positions = data.get("part_positions", {})
        if not isinstance(raw_positions, dict):
            raise ValueError(f"{where}.part_positions must be an object.")
        for part, pos in raw_positions.items():
            if not (isinstance(pos, list) and len(pos) == 2):
                raise ValueError(f"{where}.part_positions[{part}] must be [x, y].")
            positions[part] = (_number(pos[0], f"{where}.part_positions[{part}][0]"),
                               _number(pos[1], f"{where}.part_positions[{part}][1]"))
        return cls(name=name, channels=parsed, manufacturer=manufacturer, mode=mode,
                   source=source, wheels=wheels, part_positions=positions)


@dataclass(eq=False)
class Fixture:
    """A patched fixture instance."""

    name: str
    fixture_type: FixtureType
    universe: int = 0
    address: int = 1
    x: float | None = None  # 2D preview position (None = not placed yet)
    y: float | None = None

    @property
    def end_address(self):
        return self.address + self.fixture_type.footprint - 1

    def addresses(self, channel):
        return [self.address + o - 1 for o in channel.offsets]

    def occupied(self):
        return set(range(self.address, self.end_address + 1))

    def validate(self):
        validate_int_range(self.universe, "Universe", 0, MAX_UNIVERSE)
        validate_int_range(self.address, "Address", 1, DMX_CHANNELS)
        if self.end_address > DMX_CHANNELS:
            raise ValueError(
                f"'{self.name}' needs {self.fixture_type.footprint}ch: address "
                f"{self.address} would end at {self.end_address} (> {DMX_CHANNELS})."
            )

    # ----- value access through the sender's DMX buffers -----

    def read(self, sender, channel):
        value = 0
        for addr in self.addresses(channel):
            value = (value << 8) | sender.get_value(self.universe, addr)
        return value

    def read_values(self, sender, channels=None):
        return {c: self.read(sender, c) for c in (channels or self.fixture_type.channels)}

    def write_values(self, sender, values):
        """Write {ChannelDef: value} into the sender's buffer."""
        dmx = {}
        for channel, value in values.items():
            value = max(0, min(channel.max_value, int(value)))
            addrs = self.addresses(channel)
            for i, addr in enumerate(addrs):
                shift = 8 * (len(addrs) - 1 - i)
                dmx[addr] = (value >> shift) & 0xFF
        sender.set_values(self.universe, dmx)

    def write(self, sender, channel, value):
        self.write_values(sender, {channel: value})


# =========================
# Simple channel lists
# =========================

_NAME_TO_ATTRIBUTE = {
    "dimmer": "Dimmer", "dim": "Dimmer", "intensity": "Dimmer", "master": "Dimmer",
    "r": "ColorAdd_R", "red": "ColorAdd_R",
    "g": "ColorAdd_G", "green": "ColorAdd_G",
    "b": "ColorAdd_B", "blue": "ColorAdd_B",
    "w": "ColorAdd_W", "white": "ColorAdd_W",
    "a": "ColorAdd_A", "amber": "ColorAdd_A",
    "uv": "ColorAdd_UV", "lime": "ColorAdd_L",
    "ww": "ColorAdd_WW", "warm white": "ColorAdd_WW",
    "cw": "ColorAdd_CW", "cool white": "ColorAdd_CW",
    "c": "ColorSub_C", "cyan": "ColorSub_C",
    "m": "ColorSub_M", "magenta": "ColorSub_M",
    "y": "ColorSub_Y", "yellow": "ColorSub_Y",
    "cto": "CTO",
    "pan": "Pan", "tilt": "Tilt",
    "strobe": "Shutter1", "shutter": "Shutter1",
    "zoom": "Zoom", "focus": "Focus1", "iris": "Iris",
    "gobo": "Gobo1", "color wheel": "Color1", "color": "Color1",
    "prism": "Prism1", "frost": "Frost1",
    "speed": "PanTiltSpeed", "control": "Control1",
}


def guess_attribute(name):
    return _NAME_TO_ATTRIBUTE.get(name.strip().lower(), name.strip())


def parse_channel_list(text):
    """Parse 'Dimmer, R, G, B, Pan/16' into ChannelDefs laid out sequentially.

    A '/16' suffix makes a 16-bit channel (two addresses, coarse first).
    """
    channels = []
    offset = 1
    for raw in text.split(","):
        token = raw.strip()
        if not token:
            continue
        size = 1
        if "/" in token:
            token, bits = (t.strip() for t in token.rsplit("/", 1))
            if bits not in ("8", "16", "24", "32"):
                raise ValueError(f"Invalid resolution '/{bits}' (use /8, /16, /24 or /32).")
            size = int(bits) // 8
        if not token:
            raise ValueError("Channel name must not be empty.")
        channels.append(
            ChannelDef(
                name=token,
                attribute=guess_attribute(token),
                offsets=list(range(offset, offset + size)),
            )
        )
        offset += size
    if not channels:
        raise ValueError("Enter at least one channel name.")
    if offset - 1 > DMX_CHANNELS:
        raise ValueError(f"Footprint exceeds {DMX_CHANNELS} channels.")
    return channels


# =========================
# Value builders
# =========================

def home_values(fixture_type):
    return {c: c.default for c in fixture_type.channels}


def highlight_values(fixture_type):
    """Values that make the fixture clearly visible (GDTF Highlight if given)."""
    values = {}
    for c in fixture_type.channels:
        if c.highlight is not None:
            values[c] = c.highlight
        elif is_intensity(c.attribute) or is_color_add(c.attribute):
            values[c] = c.max_value
        elif is_color_sub(c.attribute):
            values[c] = 0
        else:
            values[c] = c.default
    return values


def has_intensity(fixture_type):
    return any(is_intensity(c.attribute) for c in fixture_type.channels)


def has_color_mix(fixture_type):
    return any(is_color_mix(c.attribute) for c in fixture_type.channels)


def intensity_values(fixture_type, level, channels=None):
    """Set intensity to level (0.0-1.0).

    Fixtures (or cells) without a Dimmer channel use their additive color
    channels as intensity (white at the given level). `channels` limits the
    result to a subset (one cell).
    """
    values = {}
    pool = fixture_type.channels if channels is None else channels
    dimmers = [c for c in pool if is_intensity(c.attribute)]
    targets = dimmers or [c for c in pool if is_color_add(c.attribute)]
    for c in targets:
        values[c] = round(c.max_value * level)
    return values


_WHITE_EMITTERS = ("ColorAdd_W", "ColorAdd_WW", "ColorAdd_CW")


def mix_values(fixture_type, r, g, b):
    """Translate an RGB color (0.0-1.0) into the fixture's color mixing channels.

    RGB(W) emitters, RGB virtual channels and CMY are supported. When the
    fixture has a white emitter, the common white part is moved to it.
    Other emitters (amber, UV, lime, ...) are switched off.
    """
    attrs = {c.attribute for c in fixture_type.channels}
    has_white = any(a in attrs for a in _WHITE_EMITTERS)
    w = min(r, g, b) if has_white and {"ColorAdd_R", "ColorAdd_G", "ColorAdd_B"} <= attrs else 0
    mapping = {
        "ColorAdd_R": r - w, "ColorAdd_G": g - w, "ColorAdd_B": b - w,
        "ColorRGB_Red": r, "ColorRGB_Green": g, "ColorRGB_Blue": b,
        "ColorAdd_W": w, "ColorAdd_WW": w, "ColorAdd_CW": w,
        "ColorAdd_C": min(g, b) * (1 - r),
        "ColorAdd_M": min(r, b) * (1 - g),
        "ColorAdd_Y": min(r, g) * (1 - b),
        "ColorSub_C": 1 - r, "ColorSub_M": 1 - g, "ColorSub_Y": 1 - b,
    }
    values = {}
    for c in fixture_type.channels:
        if c.attribute in mapping:
            values[c] = round(c.max_value * max(0.0, min(1.0, mapping[c.attribute])))
        elif is_color_add(c.attribute):
            values[c] = 0
    return values


def estimate_rgb(fixture, sender, channels=None):
    """Rough RGB (0.0-1.0) of what the color mixing channels currently produce."""
    totals = {"r": [], "g": [], "b": [], "w": [], "c": [], "m": [], "y": []}
    keys = {
        "ColorAdd_R": "r", "ColorRGB_Red": "r", "ColorAdd_G": "g", "ColorRGB_Green": "g",
        "ColorAdd_B": "b", "ColorRGB_Blue": "b", "ColorAdd_W": "w", "ColorAdd_WW": "w",
        "ColorAdd_CW": "w", "ColorSub_C": "c", "ColorSub_M": "m", "ColorSub_Y": "y",
    }
    for c in (channels if channels is not None else fixture.fixture_type.channels):
        key = keys.get(c.attribute)
        if key:
            totals[key].append(fixture.read(sender, c) / c.max_value)
    avg = {k: (sum(v) / len(v) if v else None) for k, v in totals.items()}
    if any(avg[k] is not None for k in "cmy"):
        return tuple(1 - (avg[k] or 0) for k in "cmy")
    w = avg["w"] or 0
    return tuple(min(1.0, (avg[k] or 0) + w) for k in "rgb")


def preview_color(fixture, sender, part=None):
    """Approximate output color (r, g, b in 0.0-1.0, intensity applied) for the preview.

    `part` limits the look-up to one cell; the fixture's own (non-cell)
    channels act as master for cells that have no dimmer/color of their own.
    """
    t = fixture.fixture_type
    own = t.part_channels(part) if part else [c for c in t.channels if not c.part]
    master = [c for c in t.channels if not c.part]

    def pick(pred):
        found = [c for c in own if pred(c.attribute)]
        return found or [c for c in master if pred(c.attribute)]

    dimmers = pick(is_intensity)
    level = 1.0
    if dimmers:
        level = sum(fixture.read(sender, c) / c.max_value for c in dimmers) / len(dimmers)

    mix = pick(is_color_mix)
    if mix:
        r, g, b = estimate_rgb(fixture, sender, mix)
        if not dimmers and not any(is_color_sub(c.attribute) for c in mix):
            level = 1.0  # additive emitters carry the intensity themselves
    else:
        r = g = b = 1.0
        for c in (own or master):
            if c.group != "Color":
                continue
            value = fixture.read(sender, c)
            function = c.function_at(value)
            channel_set = function.set_at(value) if function else None
            if function and function.wheel and channel_set and channel_set.wheel_slot:
                slots = t.wheels.get(function.wheel, [])
                if 0 < channel_set.wheel_slot <= len(slots) and slots[channel_set.wheel_slot - 1].color:
                    hex_color = slots[channel_set.wheel_slot - 1].color
                    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
                    break
    return (r * level, g * level, b * level)


def color_steps(fixture_type):
    """Steps that show each color source of a fixture one by one.

    Mixing fixtures: one emitter (R, G, B, W, A, UV, ...) or CMY flag at a time.
    Wheel fixtures: each slot of the color wheel.
    """
    steps = []
    mix = [c for c in fixture_type.channels if is_color_mix(c.attribute)]
    attrs = []
    for c in mix:
        if c.attribute not in attrs:
            attrs.append(c.attribute)
    for attr in attrs:
        values = {}
        for c in mix:
            on = c.attribute == attr
            if is_color_sub(c.attribute):
                values[c] = c.max_value if on else 0
            else:
                values[c] = c.max_value if on else 0
        steps.append((attr.split("_", 1)[-1], values))
    if steps:
        return steps
    for c in fixture_type.channels:
        if c.group != "Color":
            continue
        for wheel in c.wheels():
            slots = fixture_type.wheels.get(wheel, [])
            for index, channel_set in c.wheel_slots(wheel):
                label = slots[index - 1].name if 0 < index <= len(slots) else channel_set.name
                steps.append((label, {c: channel_set.center}))
            if steps:
                return steps
    return steps


def cie_to_hex(x, y, Y=100.0):
    """CIE 1931 xyY -> '#rrggbb' (normalised brightness, for swatches)."""
    if y <= 0:
        return "#ffffff"
    X = x / y
    Z = (1 - x - y) / y
    r = 3.2406 * X - 1.5372 - 0.4986 * Z
    g = -0.9689 * X + 1.8758 + 0.0415 * Z
    b = 0.0557 * X - 0.2040 + 1.0570 * Z
    rgb = [max(0.0, v) for v in (r, g, b)]
    peak = max(rgb) or 1.0
    out = []
    for v in rgb:
        v /= peak
        v = 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
        out.append(round(max(0.0, min(1.0, v)) * 255))
    return "#{:02x}{:02x}{:02x}".format(*out)


def hsv_to_rgb(h, s, v=1.0):
    return colorsys.hsv_to_rgb(h, s, v)


# =========================
# Built-in library
# =========================

def _simple(name, spec):
    return FixtureType(name=name, channels=parse_channel_list(spec), source="builtin")


def builtin_types():
    return [
        _simple("Generic Dimmer", "Dimmer"),
        _simple("Generic RGB", "R, G, B"),
        _simple("Generic RGBW", "R, G, B, W"),
        _simple("Generic Dimmer RGB", "Dimmer, R, G, B"),
        _simple("Generic Dimmer RGBW", "Dimmer, R, G, B, W"),
        _simple("Generic RGBWAUV", "R, G, B, W, A, UV"),
        _simple("Generic Moving Head", "Pan/16, Tilt/16, Dimmer, Strobe, R, G, B, W"),
    ]
