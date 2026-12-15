"""Save / load the tester state (target, fixture library, patch, DMX values) as JSON."""

import json
from dataclasses import dataclass, field

from .artnet import DMX_CHANNELS, MAX_UNIVERSE, validate_ipv4
from .fixture import Fixture, FixtureType, _check_keys, builtin_types, validate_int_range

STATE_VERSION = 1


@dataclass
class TesterState:
    target_ip: str = "127.0.0.1"
    fixture_types: list = field(default_factory=list)  # non-builtin FixtureTypes
    fixtures: list = field(default_factory=list)  # Fixture
    dmx: dict = field(default_factory=dict)  # {universe: bytes(512)}


def parse_state_data(data):
    if not isinstance(data, dict):
        raise ValueError("JSON root must be an object.")
    _check_keys(data, {"version", "target_ip", "fixture_types", "fixtures", "dmx"}, "root")

    version = data.get("version", STATE_VERSION)
    if version != STATE_VERSION:
        raise ValueError(f"Unsupported version: {version!r} (expected {STATE_VERSION}).")

    raw_ip = data.get("target_ip", "127.0.0.1")
    if not isinstance(raw_ip, str):
        raise ValueError("target_ip must be a string.")
    state = TesterState(target_ip=validate_ipv4(raw_ip))

    raw_types = data.get("fixture_types", [])
    if not isinstance(raw_types, list):
        raise ValueError("'fixture_types' must be a list.")
    library = {t.type_id: t for t in builtin_types()}
    for i, raw in enumerate(raw_types):
        fixture_type = FixtureType.from_dict(raw, f"fixture_types[{i}]")
        if fixture_type.source == "builtin":
            fixture_type.source = "custom"
        if fixture_type.type_id in library:
            raise ValueError(
                f"fixture_types[{i}]: type '{fixture_type.type_id}' is defined twice "
                "(or clashes with a built-in type)."
            )
        library[fixture_type.type_id] = fixture_type
        state.fixture_types.append(fixture_type)

    raw_fixtures = data.get("fixtures", [])
    if not isinstance(raw_fixtures, list):
        raise ValueError("'fixtures' must be a list.")
    for i, raw in enumerate(raw_fixtures):
        where = f"fixtures[{i}]"
        if not isinstance(raw, dict):
            raise ValueError(f"{where} must be an object.")
        _check_keys(raw, {"name", "type", "universe", "address", "x", "y"}, where)
        type_id = raw.get("type")
        if not isinstance(type_id, str) or type_id not in library:
            raise ValueError(f"{where}.type: unknown fixture type {type_id!r}.")
        name = raw.get("name", type_id)
        if not isinstance(name, str):
            raise ValueError(f"{where}.name must be a string.")
        fixture = Fixture(
            name=name.strip() or type_id,
            fixture_type=library[type_id],
            universe=validate_int_range(raw.get("universe", 0), f"{where}.universe", 0, MAX_UNIVERSE),
            address=validate_int_range(raw.get("address", 1), f"{where}.address", 1, DMX_CHANNELS),
        )
        for axis in ("x", "y"):
            if axis in raw:
                value = raw[axis]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"{where}.{axis} must be a number.")
                setattr(fixture, axis, float(value))
        try:
            fixture.validate()
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        state.fixtures.append(fixture)

    raw_dmx = data.get("dmx", {})
    if not isinstance(raw_dmx, dict):
        raise ValueError("'dmx' must be an object.")
    for key, channels in raw_dmx.items():
        try:
            universe = int(key)
        except ValueError as exc:
            raise ValueError(f"dmx: universe key {key!r} must be an integer string.") from exc
        validate_int_range(universe, f"dmx[{key}] universe", 0, MAX_UNIVERSE)
        if not isinstance(channels, dict):
            raise ValueError(f"dmx[{key}] must be an object of channel: value.")
        buf = bytearray(DMX_CHANNELS)
        for ch_key, value in channels.items():
            try:
                channel = int(ch_key)
            except ValueError as exc:
                raise ValueError(f"dmx[{key}]: channel key {ch_key!r} must be an integer string.") from exc
            validate_int_range(channel, f"dmx[{key}] channel", 1, DMX_CHANNELS)
            buf[channel - 1] = validate_int_range(value, f"dmx[{key}][{ch_key}]", 0, 255)
        state.dmx[universe] = bytes(buf)
    return state


def build_state_data(state):
    used_types = []
    for fixture_type in state.fixture_types:
        if fixture_type.source != "builtin" and fixture_type not in used_types:
            used_types.append(fixture_type)
    for fixture in state.fixtures:
        t = fixture.fixture_type
        if t.source != "builtin" and t not in used_types:
            used_types.append(t)

    dmx = {}
    for universe in sorted(state.dmx):
        values = {str(i + 1): v for i, v in enumerate(state.dmx[universe]) if v}
        dmx[str(universe)] = values

    return {
        "version": STATE_VERSION,
        "target_ip": validate_ipv4(state.target_ip),
        "fixture_types": [t.to_dict() for t in used_types],
        "fixtures": [
            {
                "name": f.name,
                "type": f.fixture_type.type_id,
                "universe": f.universe,
                "address": f.address,
                **({"x": round(f.x, 1), "y": round(f.y, 1)} if f.x is not None and f.y is not None else {}),
            }
            for f in state.fixtures
        ],
        "dmx": dmx,
    }


def load_state_file(path):
    with open(path, "r", encoding="utf-8") as file:
        return parse_state_data(json.load(file))


def save_state_file(path, state):
    data = build_state_data(state)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")
