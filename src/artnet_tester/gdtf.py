"""Import fixture types from GDTF files (.gdtf = zip with description.xml).

Every DMX mode of the file becomes one FixtureType. Read from the file:
- 8/16/24/32-bit channels (Offset="1,2")
- feature group (Dimmer / Position / Color / Gobo / Beam ...) and physical
  unit of every attribute
- channel functions with DMX ranges, defaults, physical ranges and channel
  sets, wheel links (WheelSlotIndex)
- wheels with slot names, slot colors (CIE xyY) and slot images (PNG)
- Highlight values
- GeometryReference expansion (pixel bars, multi-cell fixtures)

Channels on a DMX break other than 1 are skipped (reported as warnings).
"""

import xml.etree.ElementTree as ET
import zipfile

from .fixture import (
    ChannelDef,
    ChannelFunction,
    ChannelSetDef,
    FixtureType,
    WheelSlot,
    attribute_group,
    cie_to_hex,
)

UNIT_SYMBOLS = {
    "Percent": "%", "Length": "m", "Mass": "kg", "Time": "s", "Temperature": "K",
    "LuminousIntensity": "cd", "Angle": "°", "Force": "N", "Frequency": "Hz",
    "Current": "A", "Voltage": "V", "Power": "W", "Energy": "J", "Area": "m²",
    "Volume": "m³", "Speed": "m/s", "Acceleration": "m/s²", "AngularSpeed": "°/s",
    "AngularAccc": "°/s²", "WaveLength": "nm",
}


def parse_dmx_value(text, nbytes):
    """Convert a GDTF DMXValue ('128/1', '255/1s') to an nbytes-wide integer."""
    if text is None:
        return None
    text = text.strip()
    if not text or text == "None":
        return None
    shifting = text.endswith("s")
    if shifting:
        text = text[:-1]
    if "/" in text:
        raw, size = text.split("/", 1)
        value, src_bytes = int(raw), int(size)
    else:
        value, src_bytes = int(text), 1
    src_bytes = max(1, src_bytes)
    value = max(0, min(256 ** src_bytes - 1, value))
    if src_bytes == nbytes:
        return value
    if src_bytes > nbytes:
        return value >> (8 * (src_bytes - nbytes))
    if shifting:
        return value << (8 * (nbytes - src_bytes))
    # Byte mirroring: 255/1 -> 65535 in a 16-bit channel.
    return value * (256 ** nbytes - 1) // (256 ** src_bytes - 1)


def _float(text, default):
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def _strip_namespaces(root):
    for elem in root.iter():
        if isinstance(elem.tag, str) and "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]
    return root


# ----- attribute definitions / wheels -----

def _attribute_info(fixture_type_elem):
    """{attribute name: (feature group, unit symbol)}"""
    info = {}
    defs = fixture_type_elem.find("AttributeDefinitions")
    attributes = defs.find("Attributes") if defs is not None else None
    for attr in (attributes if attributes is not None else []):
        name = attr.get("Name")
        if not name:
            continue
        feature = attr.get("Feature", "")
        group = feature.split(".")[0] if feature else attribute_group(name)
        unit = UNIT_SYMBOLS.get(attr.get("PhysicalUnit", "None"), "")
        info[name] = (group or attribute_group(name), unit)
    return info


def _parse_wheels(fixture_type_elem, resources):
    wheels = {}
    wheels_elem = fixture_type_elem.find("Wheels")
    for wheel in (wheels_elem if wheels_elem is not None else []):
        if wheel.tag != "Wheel" or not wheel.get("Name"):
            continue
        slots = []
        for slot in wheel.findall("Slot"):
            color = None
            raw = slot.get("Color")
            if raw:
                try:
                    x, y, Y = (float(v) for v in raw.replace("{", "").replace("}", "").split(","))
                    color = cie_to_hex(x, y, Y)
                except ValueError:
                    color = None
            image = None
            media = slot.get("MediaFileName")
            if media and resources is not None:
                image = resources(f"wheels/{media}.png") or resources(f"wheels/{media}")
            slots.append(WheelSlot(slot.get("Name", ""), color, image))
        wheels[wheel.get("Name")] = slots
    return wheels


def _geometry_index(fixture_type_elem):
    """Return (top-level geometries by name, all geometry names under each top)."""
    geometries = fixture_type_elem.find("Geometries")
    tops = {}
    subtree_names = {}
    if geometries is None:
        return tops, subtree_names
    for top in geometries:
        name = top.get("Name")
        if not name:
            continue
        tops[name] = top
        subtree_names[name] = {e.get("Name") for e in top.iter() if e.get("Name")}
    return tops, subtree_names


def _references_in(top_elem):
    if top_elem is None:
        return []
    return list(top_elem.iter("GeometryReference"))


def _matrix_xy(text):
    """Translation (x, y) of a GDTF Matrix '{..}{..}{..}{..}'."""
    try:
        rows = [[float(v) for v in row.split(",")]
                for row in text.replace(" ", "").strip("{}").split("}{")]
        return rows[0][3], rows[1][3]
    except (AttributeError, ValueError, IndexError):
        return None


def _break_offset(reference, dmx_break):
    breaks = reference.findall("Break")
    if not breaks:
        return 1, 1
    if dmx_break == "Overwrite":
        last = breaks[-1]
        return int(last.get("DMXBreak", "1")), int(last.get("DMXOffset", "1"))
    for brk in breaks:
        if brk.get("DMXBreak", "1") == dmx_break:
            return int(dmx_break), int(brk.get("DMXOffset", "1"))
    return int(dmx_break), 1


# ----- DMX channels -----

def _parse_functions(dmx_channel, nbytes, attr_info):
    max_value = 256 ** nbytes - 1
    raw = []
    for logical in dmx_channel.findall("LogicalChannel"):
        for function in logical.findall("ChannelFunction"):
            attribute = function.get("Attribute") or logical.get("Attribute", "NoFeature")
            start = parse_dmx_value(function.get("DMXFrom", "0/1"), nbytes) or 0
            raw.append((start, function, attribute))
    raw.sort(key=lambda item: item[0])

    functions = []
    for i, (start, elem, attribute) in enumerate(raw):
        end = max_value
        for later_start, _, _ in raw[i + 1:]:
            if later_start > start:
                end = later_start - 1
                break
        default = parse_dmx_value(elem.get("Default"), nbytes)
        if default is None or not (start <= default <= end):
            default = start
        unit = attr_info.get(attribute, ("", ""))[1]
        set_elems = elem.findall("ChannelSet")
        set_starts = [parse_dmx_value(s.get("DMXFrom", "0/1"), nbytes) or 0 for s in set_elems]
        sets = []
        for j, set_elem in enumerate(set_elems):
            s_from = max(start, min(end, set_starts[j]))
            s_to = end
            for later in set_starts[j + 1:]:
                if later > set_starts[j]:
                    s_to = min(end, later - 1)
                    break
            slot = set_elem.get("WheelSlotIndex")
            slot = int(slot) if slot and slot.lstrip("-").isdigit() and int(slot) > 0 else None
            name = set_elem.get("Name", "")
            if not name and slot is None:
                continue
            sets.append(ChannelSetDef(name, s_from, max(s_from, s_to), slot))
        functions.append(ChannelFunction(
            name=elem.get("Name") or attribute,
            attribute=attribute,
            dmx_from=start,
            dmx_to=end,
            default=default,
            physical_from=_float(elem.get("PhysicalFrom"), 0.0),
            physical_to=_float(elem.get("PhysicalTo"), 1.0),
            unit=unit,
            wheel=elem.get("Wheel") or None,
            sets=sets,
        ))
    return functions


def _channel_info(dmx_channel, nbytes, attr_info):
    """Return (attribute, group, default, highlight, functions) for a DMXChannel."""
    logicals = dmx_channel.findall("LogicalChannel")
    attribute = logicals[0].get("Attribute", "NoFeature") if logicals else "NoFeature"
    group = attr_info.get(attribute, (attribute_group(attribute), ""))[0]
    functions = _parse_functions(dmx_channel, nbytes, attr_info)

    default = None
    initial = dmx_channel.get("InitialFunction")
    if initial:
        target = initial.split(".")[-1]
        for logical in logicals:
            for function in logical.findall("ChannelFunction"):
                if function.get("Name") == target:
                    default = parse_dmx_value(function.get("Default"), nbytes)
    if default is None and logicals:
        first = logicals[0].find("ChannelFunction")
        if first is not None:
            default = parse_dmx_value(first.get("Default"), nbytes)
    if default is None:
        default = parse_dmx_value(dmx_channel.get("Default"), nbytes)  # GDTF 1.0
    if default is None:
        default = 0

    highlight = parse_dmx_value(dmx_channel.get("Highlight"), nbytes)
    return attribute, group, default, highlight, functions


def parse_gdtf_root(root, resources=None):
    """Parse an already loaded description.xml root. Returns (types, warnings).

    `resources(path)` returns the bytes of a file in the archive (or None).
    """
    fixture_type = root.find("FixtureType") if root.tag != "FixtureType" else root
    if fixture_type is None:
        raise ValueError("FixtureType element was not found.")

    name = fixture_type.get("ShortName") or fixture_type.get("Name") or "GDTF Fixture"
    manufacturer = fixture_type.get("Manufacturer", "")
    attr_info = _attribute_info(fixture_type)
    wheels = _parse_wheels(fixture_type, resources)
    tops, subtree_names = _geometry_index(fixture_type)

    modes_elem = fixture_type.find("DMXModes")
    if modes_elem is None or not modes_elem.findall("DMXMode"):
        raise ValueError("No DMXMode found in the GDTF file.")

    types = []
    warnings = []
    for mode in modes_elem.findall("DMXMode"):
        mode_name = mode.get("Name", "Mode")
        references = _references_in(tops.get(mode.get("Geometry")))
        raw_channels = []  # (geometry label, offsets, info tuple, part)
        part_positions = {}
        skipped_breaks = 0

        channels_elem = mode.find("DMXChannels")
        for dmx_channel in (channels_elem if channels_elem is not None else []):
            if dmx_channel.tag != "DMXChannel":
                continue
            offset_text = (dmx_channel.get("Offset") or "").strip()
            if not offset_text or offset_text == "None":
                continue  # virtual channel without DMX address
            offsets = [int(o) for o in offset_text.split(",") if o.strip()]
            if not offsets:
                continue
            info = _channel_info(dmx_channel, len(offsets), attr_info)
            geometry = dmx_channel.get("Geometry", "")
            dmx_break = dmx_channel.get("DMXBreak", "1")

            matching_refs = [
                r for r in references
                if geometry in subtree_names.get(r.get("Geometry"), set())
            ]
            if matching_refs:
                for ref in matching_refs:
                    brk, shift = _break_offset(ref, dmx_break)
                    if brk != 1:
                        skipped_breaks += 1
                        continue
                    part = ref.get("Name", geometry)
                    raw_channels.append((part, [o + shift - 1 for o in offsets], info, part))
                    xy = _matrix_xy(ref.get("Position", ""))
                    if xy is not None:
                        part_positions[part] = xy
            else:
                if dmx_break != "1":
                    skipped_breaks += 1
                    continue
                raw_channels.append((geometry, offsets, info, ""))

        if skipped_breaks:
            warnings.append(
                f"{mode_name}: {skipped_breaks} channel(s) on DMX break 2+ were skipped."
            )
        if not raw_channels:
            warnings.append(f"{mode_name}: no DMX channels, mode skipped.")
            continue

        raw_channels.sort(key=lambda c: c[1][0])
        attr_count = {}
        for _, _, info, _ in raw_channels:
            attr_count[info[0]] = attr_count.get(info[0], 0) + 1

        channels = []
        for geometry, offsets, (attribute, group, default, highlight, functions), part in raw_channels:
            label = attribute
            if attr_count[attribute] > 1 and geometry:
                label = f"{geometry} {attribute}"
            channels.append(ChannelDef(
                name=label, attribute=attribute, offsets=offsets, default=default,
                highlight=highlight, functions=functions, group=group, part=part,
            ))

        used_wheels = {w for c in channels for w in c.wheels()}
        types.append(FixtureType(
            name=name, manufacturer=manufacturer, mode=mode_name, channels=channels,
            source="gdtf", wheels={k: v for k, v in wheels.items() if k in used_wheels},
            part_positions=part_positions,
        ))

    if not types:
        raise ValueError("No usable DMX mode found in the GDTF file.")
    return types, warnings


def load_gdtf(path):
    try:
        with zipfile.ZipFile(path) as archive:
            names = {n.lower(): n for n in archive.namelist()}
            if "description.xml" not in names:
                raise ValueError("description.xml was not found in the GDTF file.")
            root = _strip_namespaces(ET.fromstring(archive.read(names["description.xml"])))

            def resources(member):
                real = names.get(member.lower())
                return archive.read(real) if real else None

            return parse_gdtf_root(root, resources)
    except zipfile.BadZipFile as exc:
        raise ValueError("Not a valid GDTF (zip) file.") from exc
    except ET.ParseError as exc:
        raise ValueError(f"description.xml is not valid XML: {exc}") from exc
