"""Fixture type definitions, patched fixture instances and attribute helpers."""

from dataclasses import dataclass, field

from .artnet import DMX_CHANNELS, MAX_UNIVERSE

MAX_OFFSET_BYTES = 4


def validate_int_range(value, name, min_value, max_value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if not (min_value <= value <= max_value):
        raise ValueError(f"{name} must be between {min_value} and {max_value}.")
    return value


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
# Channel / Fixture type
# =========================

@dataclass(eq=False)
class ChannelDef:
    name: str
    attribute: str
    offsets: list  # relative addresses (1-based), most significant byte first
    default: int = 0
    highlight: int | None = None
    presets: list = field(default_factory=list)  # [(label, value)]

    @property
    def resolution(self):
        return len(self.offsets)

    @property
    def max_value(self):
        return 256 ** len(self.offsets) - 1

    def to_dict(self):
        data = {
            "name": self.name,
            "attribute": self.attribute,
            "offsets": list(self.offsets),
            "default": self.default,
        }
        if self.highlight is not None:
            data["highlight"] = self.highlight
        if self.presets:
            data["presets"] = [{"name": n, "value": v} for n, v in self.presets]
        return data

    @classmethod
    def from_dict(cls, data, where="channel"):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(
            data,
            {"name", "attribute", "offsets", "default", "highlight", "presets"},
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
        channel = cls(name=name, attribute=attribute, offsets=offsets)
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
        return channel


@dataclass(eq=False)
class FixtureType:
    name: str
    channels: list
    manufacturer: str = ""
    mode: str = ""
    source: str = "custom"  # builtin / custom / gdtf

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
        return data

    @classmethod
    def from_dict(cls, data, where="fixture_type"):
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(data, {"name", "manufacturer", "mode", "source", "channels"}, where)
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
        return cls(
            name=name,
            channels=parsed,
            manufacturer=manufacturer,
            mode=mode,
            source=source,
        )


@dataclass(eq=False)
class Fixture:
    """A patched fixture instance."""

    name: str
    fixture_type: FixtureType
    universe: int = 0
    address: int = 1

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
# Attribute helpers
# =========================

_NAME_TO_ATTRIBUTE = {
    "dimmer": "Dimmer", "dim": "Dimmer", "intensity": "Dimmer", "master": "Dimmer",
    "r": "ColorAdd_R", "red": "ColorAdd_R",
    "g": "ColorAdd_G", "green": "ColorAdd_G",
    "b": "ColorAdd_B", "blue": "ColorAdd_B",
    "w": "ColorAdd_W", "white": "ColorAdd_W",
    "a": "ColorAdd_A", "amber": "ColorAdd_A",
    "uv": "ColorAdd_UV",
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


def is_intensity(attr):
    return attr == "Dimmer"


def is_color_add(attr):
    return attr.startswith("ColorAdd_") or attr.startswith("ColorRGB_")


def is_color_sub(attr):
    return attr.startswith("ColorSub_")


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


def intensity_values(fixture_type, level):
    """Set intensity to level (0.0-1.0).

    Fixtures without a Dimmer channel use their additive color channels as
    intensity (white at the given level).
    """
    values = {}
    dimmers = [c for c in fixture_type.channels if is_intensity(c.attribute)]
    targets = dimmers or [c for c in fixture_type.channels if is_color_add(c.attribute)]
    for c in targets:
        values[c] = round(c.max_value * level)
    return values


COLORS = {
    # name: (r, g, b, white, amber, uv)
    "Red": (1, 0, 0, 0, 0, 0),
    "Green": (0, 1, 0, 0, 0, 0),
    "Blue": (0, 0, 1, 0, 0, 0),
    "White": (1, 1, 1, 1, 0, 0),
    "Cyan": (0, 1, 1, 0, 0, 0),
    "Magenta": (1, 0, 1, 0, 0, 0),
    "Yellow": (1, 1, 0, 0, 0, 0),
    "Amber": (1, 0.5, 0, 0, 1, 0),
    "UV": (0, 0, 0, 0, 0, 1),
}

COLOR_SWATCH = {
    "Red": "#ff3030", "Green": "#30d040", "Blue": "#3060ff", "White": "#ffffff",
    "Cyan": "#30e0e0", "Magenta": "#e040e0", "Yellow": "#f0e030",
    "Amber": "#ffa020", "UV": "#8030ff",
}


def color_values(fixture_type, color):
    r, g, b, w, a, uv = COLORS[color]
    mapping = {
        "ColorAdd_R": r, "ColorRGB_Red": r,
        "ColorAdd_G": g, "ColorRGB_Green": g,
        "ColorAdd_B": b, "ColorRGB_Blue": b,
        "ColorAdd_W": w, "ColorAdd_WW": w, "ColorAdd_CW": w,
        "ColorAdd_A": a, "ColorAdd_UV": uv,
        "ColorAdd_C": min(g, b) * (1 - r),
        "ColorAdd_M": min(r, b) * (1 - g),
        "ColorAdd_Y": min(r, g) * (1 - b),
        "ColorSub_C": 1 - r, "ColorSub_M": 1 - g, "ColorSub_Y": 1 - b,
    }
    values = {}
    for c in fixture_type.channels:
        if c.attribute in mapping:
            values[c] = round(c.max_value * mapping[c.attribute])
        elif is_color_add(c.attribute):
            values[c] = 0  # other emitters (lime, RY, ...) off
    return values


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
