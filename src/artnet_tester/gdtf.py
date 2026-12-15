"""Import fixture types from GDTF files (.gdtf = zip with description.xml).

Every DMX mode of the file becomes one FixtureType. Supported:
- 8/16/24/32-bit channels (Offset="1,2")
- default values (ChannelFunction Default via InitialFunction, or the
  GDTF 1.0 DMXChannel Default)
- Highlight values
- channel functions / channel sets as value presets
- GeometryReference expansion (pixel bars, multi-cell fixtures)

Channels on a DMX break other than 1 are skipped (reported as warnings).
"""

import xml.etree.ElementTree as ET
import zipfile

from .fixture import ChannelDef, FixtureType

MAX_PRESETS_PER_CHANNEL = 128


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


def _strip_namespaces(root):
    for elem in root.iter():
        if isinstance(elem.tag, str) and "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]
    return root


def read_description(path):
    with zipfile.ZipFile(path) as archive:
        names = {n.lower(): n for n in archive.namelist()}
        if "description.xml" not in names:
            raise ValueError("description.xml was not found in the GDTF file.")
        data = archive.read(names["description.xml"])
    return _strip_namespaces(ET.fromstring(data))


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
    return [e for e in top_elem.iter("GeometryReference")]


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


def _channel_functions(dmx_channel):
    functions = []
    for logical in dmx_channel.findall("LogicalChannel"):
        for function in logical.findall("ChannelFunction"):
            functions.append((logical, function))
    return functions


def _channel_info(dmx_channel, nbytes):
    """Return (attribute, default, highlight, presets) for a DMXChannel."""
    logicals = dmx_channel.findall("LogicalChannel")
    attribute = logicals[0].get("Attribute", "NoFeature") if logicals else "NoFeature"
    functions = _channel_functions(dmx_channel)

    initial = dmx_channel.get("InitialFunction")
    initial_function = None
    if initial:
        target = initial.split(".")[-1]
        for _, function in functions:
            if function.get("Name") == target:
                initial_function = function
                break
    if initial_function is None and functions:
        initial_function = functions[0][1]

    default = None
    if initial_function is not None:
        default = parse_dmx_value(initial_function.get("Default"), nbytes)
    if default is None:
        default = parse_dmx_value(dmx_channel.get("Default"), nbytes)  # GDTF 1.0
    if default is None:
        default = 0

    highlight = parse_dmx_value(dmx_channel.get("Highlight"), nbytes)

    presets = []
    seen = set()
    for logical, function in functions:
        fname = function.get("Name") or function.get("Attribute") or logical.get("Attribute", "")
        start = parse_dmx_value(function.get("DMXFrom", "0/1"), nbytes) or 0
        sets = [s for s in function.findall("ChannelSet") if s.get("Name")]
        candidates = [(fname, start)] if not sets else []
        for channel_set in sets:
            value = parse_dmx_value(channel_set.get("DMXFrom", "0/1"), nbytes) or 0
            candidates.append((f"{fname} / {channel_set.get('Name')}", value))
        for label, value in candidates:
            key = (label, value)
            if key in seen:
                continue
            seen.add(key)
            presets.append((label, value))
    if len(presets) <= 1:
        presets = []  # a single "0" preset is noise
    return attribute, default, highlight, presets[:MAX_PRESETS_PER_CHANNEL]


def parse_gdtf_root(root):
    """Parse an already loaded description.xml root. Returns (types, warnings)."""
    fixture_type = root.find("FixtureType") if root.tag != "FixtureType" else root
    if fixture_type is None:
        raise ValueError("FixtureType element was not found.")

    name = fixture_type.get("ShortName") or fixture_type.get("Name") or "GDTF Fixture"
    manufacturer = fixture_type.get("Manufacturer", "")
    tops, subtree_names = _geometry_index(fixture_type)

    modes_elem = fixture_type.find("DMXModes")
    if modes_elem is None or not modes_elem.findall("DMXMode"):
        raise ValueError("No DMXMode found in the GDTF file.")

    types = []
    warnings = []
    for mode in modes_elem.findall("DMXMode"):
        mode_name = mode.get("Name", "Mode")
        references = _references_in(tops.get(mode.get("Geometry")))
        raw_channels = []  # (geometry label, attribute, offsets, default, highlight, presets)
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
            nbytes = len(offsets)
            attribute, default, highlight, presets = _channel_info(dmx_channel, nbytes)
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
                    raw_channels.append((
                        ref.get("Name", geometry), attribute,
                        [o + shift - 1 for o in offsets], default, highlight, presets,
                    ))
            else:
                if dmx_break != "1":
                    skipped_breaks += 1
                    continue
                raw_channels.append((geometry, attribute, offsets, default, highlight, presets))

        if skipped_breaks:
            warnings.append(
                f"{mode_name}: {skipped_breaks} channel(s) on DMX break 2+ were skipped."
            )
        if not raw_channels:
            warnings.append(f"{mode_name}: no DMX channels, mode skipped.")
            continue

        raw_channels.sort(key=lambda c: c[2][0])
        attr_count = {}
        for _, attribute, *_ in raw_channels:
            attr_count[attribute] = attr_count.get(attribute, 0) + 1

        channels = []
        for geometry, attribute, offsets, default, highlight, presets in raw_channels:
            label = attribute
            if attr_count[attribute] > 1 and geometry:
                label = f"{geometry} {attribute}"
            channels.append(ChannelDef(
                name=label, attribute=attribute, offsets=offsets,
                default=default, highlight=highlight, presets=list(presets),
            ))

        types.append(FixtureType(
            name=name, manufacturer=manufacturer, mode=mode_name,
            channels=channels, source="gdtf",
        ))

    if not types:
        raise ValueError("No usable DMX mode found in the GDTF file.")
    return types, warnings


def load_gdtf(path):
    try:
        root = read_description(path)
    except zipfile.BadZipFile as exc:
        raise ValueError("Not a valid GDTF (zip) file.") from exc
    except ET.ParseError as exc:
        raise ValueError(f"description.xml is not valid XML: {exc}") from exc
    return parse_gdtf_root(root)
