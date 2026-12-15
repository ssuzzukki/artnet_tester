import json
import os
import struct
import tempfile
import unittest
import zipfile
import zlib

from artnet_tester.artnet import make_artdmx_packet
from artnet_tester.fixture import (
    Fixture,
    builtin_types,
    color_steps,
    highlight_values,
    intensity_values,
    mix_values,
    parse_channel_list,
    preview_color,
)
from artnet_tester.gdtf import load_gdtf, parse_dmx_value
from artnet_tester.patterns import ChannelChase, ColorStep, FixtureChase, PatternEngine
from artnet_tester.state import TesterState, build_state_data, parse_state_data


class FakeSender:
    """In-memory stand-in for ArtNetSender (no socket / thread)."""

    def __init__(self):
        self.universes = {}

    def _buf(self, u):
        return self.universes.setdefault(u, bytearray(512))

    def get_value(self, u, ch):
        return self._buf(u)[ch - 1]

    def set_values(self, u, values):
        buf = self._buf(u)
        for ch, v in values.items():
            buf[ch - 1] = v

    def snapshot(self):
        return {u: bytes(b) for u, b in self.universes.items()}

    def restore(self, snap):
        self.universes = {u: bytearray(b) for u, b in snap.items()}


GDTF_XML = """<?xml version="1.0" encoding="UTF-8"?>
<GDTF DataVersion="1.2">
  <FixtureType Name="Test Spot" ShortName="TSpot" Manufacturer="Acme">
    <AttributeDefinitions>
      <FeatureGroups/>
      <Attributes>
        <Attribute Name="Pan" Feature="Position.PanTilt" PhysicalUnit="Angle"/>
        <Attribute Name="Dimmer" Feature="Dimmer.Dimmer" PhysicalUnit="LuminousIntensity"/>
        <Attribute Name="Shutter1" Feature="Beam.Beam"/>
        <Attribute Name="Shutter1Strobe" Feature="Beam.Beam" PhysicalUnit="Frequency"/>
        <Attribute Name="Color1" Feature="Color.Color"/>
        <Attribute Name="Gobo1" Feature="Gobo.Gobo"/>
      </Attributes>
    </AttributeDefinitions>
    <Wheels>
      <Wheel Name="ColorWheel">
        <Slot Name="Open" Color="0.3127,0.3290,100.0"/>
        <Slot Name="Red" Color="0.6400,0.3300,21.3"/>
      </Wheel>
      <Wheel Name="GoboWheel">
        <Slot Name="Open"/>
        <Slot Name="Dots" MediaFileName="dots"/>
      </Wheel>
    </Wheels>
    <Geometries>
      <Geometry Name="Base">
        <Geometry Name="Yoke"><Geometry Name="Head"><Beam Name="Beam"/></Geometry></Geometry>
      </Geometry>
      <Geometry Name="Pixel"><Beam Name="PixelBeam"/></Geometry>
      <Geometry Name="Bar">
        <GeometryReference Name="Pixel1" Geometry="Pixel"
            Position="{1,0,0,-0.1}{0,1,0,0}{0,0,1,0}{0,0,0,1}"><Break DMXOffset="1"/></GeometryReference>
        <GeometryReference Name="Pixel2" Geometry="Pixel"
            Position="{1,0,0,0.1}{0,1,0,0}{0,0,1,0}{0,0,0,1}"><Break DMXOffset="4"/></GeometryReference>
      </Geometry>
    </Geometries>
    <DMXModes>
      <DMXMode Name="Standard" Geometry="Base">
        <DMXChannels>
          <DMXChannel Offset="1,2" Geometry="Yoke" InitialFunction="Yoke_Pan.Pan.Pan">
            <LogicalChannel Attribute="Pan">
              <ChannelFunction Name="Pan" Attribute="Pan" DMXFrom="0/1" Default="128/1"
                               PhysicalFrom="-270" PhysicalTo="270"/>
            </LogicalChannel>
          </DMXChannel>
          <DMXChannel Offset="3" Geometry="Beam" Highlight="255/1">
            <LogicalChannel Attribute="Dimmer">
              <ChannelFunction Name="Dimmer" Attribute="Dimmer" DMXFrom="0/1" Default="0/1"/>
            </LogicalChannel>
          </DMXChannel>
          <DMXChannel Offset="4" Geometry="Beam" Highlight="20/1">
            <LogicalChannel Attribute="Shutter1">
              <ChannelFunction Name="Closed" Attribute="Shutter1" DMXFrom="0/1" Default="0/1"/>
              <ChannelFunction Name="Open" Attribute="Shutter1" DMXFrom="20/1" Default="20/1"/>
              <ChannelFunction Name="Strobe" Attribute="Shutter1Strobe" DMXFrom="30/1" Default="30/1"
                               PhysicalFrom="1" PhysicalTo="20">
                <ChannelSet Name="Slow" DMXFrom="30/1"/>
                <ChannelSet Name="Fast" DMXFrom="200/1"/>
              </ChannelFunction>
            </LogicalChannel>
          </DMXChannel>
          <DMXChannel Offset="5" Geometry="Beam">
            <LogicalChannel Attribute="Color1">
              <ChannelFunction Name="Color" Attribute="Color1" DMXFrom="0/1" Wheel="ColorWheel">
                <ChannelSet Name="" DMXFrom="0/1" WheelSlotIndex="1"/>
                <ChannelSet Name="" DMXFrom="10/1" WheelSlotIndex="2"/>
              </ChannelFunction>
              <ChannelFunction Name="Spin" Attribute="Color1WheelSpin" DMXFrom="128/1"/>
            </LogicalChannel>
          </DMXChannel>
          <DMXChannel Offset="6" Geometry="Beam">
            <LogicalChannel Attribute="Gobo1">
              <ChannelFunction Name="Gobo" Attribute="Gobo1" DMXFrom="0/1" Wheel="GoboWheel">
                <ChannelSet DMXFrom="0/1" WheelSlotIndex="1"/>
                <ChannelSet DMXFrom="20/1" WheelSlotIndex="2"/>
              </ChannelFunction>
            </LogicalChannel>
          </DMXChannel>
          <DMXChannel Offset="None" Geometry="Beam">
            <LogicalChannel Attribute="Virtual"/>
          </DMXChannel>
          <DMXChannel DMXBreak="2" Offset="1" Geometry="Beam">
            <LogicalChannel Attribute="Color1"/>
          </DMXChannel>
        </DMXChannels>
      </DMXMode>
      <DMXMode Name="Pixels" Geometry="Bar">
        <DMXChannels>
          <DMXChannel Offset="1" Geometry="Pixel"><LogicalChannel Attribute="ColorAdd_R"/></DMXChannel>
          <DMXChannel Offset="2" Geometry="Pixel"><LogicalChannel Attribute="ColorAdd_G"/></DMXChannel>
          <DMXChannel Offset="3" Geometry="Pixel"><LogicalChannel Attribute="ColorAdd_B"/></DMXChannel>
        </DMXChannels>
      </DMXMode>
    </DMXModes>
  </FixtureType>
</GDTF>
"""


def tiny_png(size=4):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * size for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_gdtf(directory):
    path = os.path.join(directory, "test.gdtf")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("description.xml", GDTF_XML)
        z.writestr("wheels/dots.png", tiny_png())
    return path


class ArtNetTests(unittest.TestCase):
    def test_packet_header(self):
        packet = make_artdmx_packet(0x1234, bytes(512), sequence=7)
        self.assertEqual(packet[:8], b"Art-Net\x00")
        self.assertEqual(packet[8:10], b"\x00\x50")
        self.assertEqual(packet[12], 7)
        self.assertEqual(packet[14:16], b"\x34\x12")
        self.assertEqual(packet[16:18], b"\x02\x00")
        self.assertEqual(len(packet), 18 + 512)


class FixtureTests(unittest.TestCase):
    def test_channel_list_16bit(self):
        channels = parse_channel_list("Pan/16, Tilt/16, Dimmer, R")
        self.assertEqual([c.offsets for c in channels], [[1, 2], [3, 4], [5], [6]])
        self.assertEqual(channels[0].attribute, "Pan")
        self.assertEqual(channels[3].attribute, "ColorAdd_R")

    def test_write_read_16bit(self):
        t = builtin_types()[-1]  # moving head
        f = Fixture("MH", t, 0, 10)
        sender = FakeSender()
        pan = t.channels[0]
        f.write(sender, pan, 0x1234)
        self.assertEqual(sender.get_value(0, 10), 0x12)
        self.assertEqual(sender.get_value(0, 11), 0x34)
        self.assertEqual(f.read(sender, pan), 0x1234)

    def test_footprint_validation(self):
        f = Fixture("x", builtin_types()[-1], 0, 510)
        with self.assertRaises(ValueError):
            f.validate()

    def test_color_and_intensity(self):
        rgb = next(t for t in builtin_types() if t.name == "Generic RGB")
        values = {c.name: v for c, v in mix_values(rgb, 1, 0, 0).items()}
        self.assertEqual(values, {"R": 255, "G": 0, "B": 0})
        rgbw = next(t for t in builtin_types() if t.name == "Generic RGBW")
        values = {c.name: v for c, v in mix_values(rgbw, 1, 1, 0.5).items()}
        self.assertEqual(values, {"R": 128, "G": 128, "B": 0, "W": 128})
        self.assertEqual([label for label, _ in color_steps(rgbw)], ["R", "G", "B", "W"])
        # Without a Dimmer the color channels act as intensity.
        self.assertEqual(set(intensity_values(rgb, 0).values()), {0})
        drgb = next(t for t in builtin_types() if t.name == "Generic Dimmer RGB")
        self.assertEqual([c.name for c in intensity_values(drgb, 1)], ["Dimmer"])


class GdtfTests(unittest.TestCase):
    def test_dmx_value(self):
        self.assertEqual(parse_dmx_value("255/1", 2), 65535)
        self.assertEqual(parse_dmx_value("255/1s", 2), 65280)
        self.assertEqual(parse_dmx_value("32768/2", 1), 128)
        self.assertIsNone(parse_dmx_value("None", 1))

    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            types, warnings = load_gdtf(write_gdtf(d))
        self.assertEqual([t.mode for t in types], ["Standard", "Pixels"])
        std, pix = types
        self.assertEqual(std.type_id, "Acme TSpot / Standard")
        self.assertEqual([c.attribute for c in std.channels],
                         ["Pan", "Dimmer", "Shutter1", "Color1", "Gobo1"])
        pan, dimmer, shutter, color, gobo = std.channels
        self.assertEqual([c.group for c in std.channels],
                         ["Position", "Dimmer", "Beam", "Color", "Gobo"])
        self.assertEqual(pan.offsets, [1, 2])
        self.assertEqual(pan.default, 32896)  # 128/1 byte-mirrored to 16 bit
        self.assertAlmostEqual(pan.functions[0].physical(0), -270)
        self.assertEqual(pan.functions[0].unit, "°")
        self.assertEqual(dimmer.highlight, 255)
        self.assertEqual(shutter.highlight, 20)
        strobe = shutter.function_at(100)
        self.assertEqual((strobe.name, strobe.dmx_from, strobe.dmx_to), ("Strobe", 30, 255))
        self.assertEqual(strobe.set_at(220).name, "Fast")
        self.assertEqual(shutter.function_at(25).name, "Open")
        self.assertEqual(std.footprint, 6)

        self.assertEqual(color.wheels(), ["ColorWheel"])
        self.assertEqual([(i, s.dmx_from, s.dmx_to) for i, s in color.wheel_slots("ColorWheel")],
                         [(1, 0, 9), (2, 10, 127)])
        slots = std.wheels["ColorWheel"]
        self.assertEqual(slots[0].color, "#ffffff")
        self.assertTrue(slots[1].color.startswith("#ff"))
        self.assertTrue(std.wheels["GoboWheel"][1].image.startswith(b"\x89PNG"))
        self.assertEqual([label for label, _ in color_steps(std)], ["Open", "Red"])
        self.assertTrue(any("break" in w for w in warnings))

        self.assertEqual(pix.footprint, 6)
        self.assertEqual([c.name for c in pix.channels][:3],
                         ["Pixel1 ColorAdd_R", "Pixel1 ColorAdd_G", "Pixel1 ColorAdd_B"])
        self.assertEqual(pix.channels[3].offsets, [4])

        values = {c.attribute: v for c, v in highlight_values(std).items()}
        self.assertEqual(values["Dimmer"], 255)
        self.assertEqual(values["Shutter1"], 20)


class StateTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            types, _ = load_gdtf(write_gdtf(d))
        rgb = next(t for t in builtin_types() if t.name == "Generic RGB")
        state = TesterState(
            target_ip="192.168.1.50",
            fixture_types=types,
            fixtures=[Fixture("Spot 1", types[0], 1, 1), Fixture("Par", rgb, 0, 10)],
            dmx={0: bytes([255] + [0] * 511)},
        )
        data = json.loads(json.dumps(build_state_data(state)))
        loaded = parse_state_data(data)
        self.assertEqual(loaded.target_ip, "192.168.1.50")
        self.assertEqual([f.name for f in loaded.fixtures], ["Spot 1", "Par"])
        loaded_type = loaded.fixtures[0].fixture_type
        self.assertEqual(loaded_type.channels[0].offsets, [1, 2])
        self.assertEqual(loaded_type.channels[0].functions[0].unit, "°")
        self.assertEqual(loaded_type.channels[2].function_at(220).set_at(220).name, "Fast")
        self.assertEqual(loaded_type.wheels["ColorWheel"][1].name, "Red")
        self.assertEqual(loaded_type.channels[3].group, "Color")
        pixel_type = loaded.fixture_types[1]
        self.assertEqual(pixel_type.parts, ["Pixel1", "Pixel2"])
        self.assertEqual(pixel_type.part_positions["Pixel2"], (0.1, 0.0))
        self.assertEqual(loaded.dmx[0][0], 255)
        self.assertEqual(data["dmx"], {"0": {"1": 255}})

    def test_errors(self):
        with self.assertRaises(ValueError):
            parse_state_data({"fixtures": [{"type": "Nope"}]})
        with self.assertRaises(ValueError):
            parse_state_data({"unknown": 1})


class PatternTests(unittest.TestCase):
    def test_channel_chase_and_restore(self):
        sender = FakeSender()
        sender.set_values(0, {5: 99})
        clock = [0.0]
        engine = PatternEngine(sender, clock=lambda: clock[0])
        engine.start(ChannelChase(0, 1, 3, level=200, interval=1.0))
        self.assertEqual([sender.get_value(0, c) for c in (1, 2, 3)], [200, 0, 0])
        clock[0] = 1.5
        engine.tick()
        self.assertEqual([sender.get_value(0, c) for c in (1, 2, 3)], [0, 200, 0])
        engine.stop(restore=True)
        self.assertEqual([sender.get_value(0, c) for c in (1, 2, 3, 5)], [0, 0, 0, 99])

    def test_fixture_chase(self):
        sender = FakeSender()
        dim = builtin_types()[0]
        fixtures = [Fixture(f"D{i}", dim, 0, i) for i in (1, 2)]
        clock = [0.0]
        engine = PatternEngine(sender, clock=lambda: clock[0])
        engine.start(FixtureChase(fixtures, interval=1.0))
        self.assertEqual((sender.get_value(0, 1), sender.get_value(0, 2)), (255, 0))
        clock[0] = 1.1
        engine.tick()
        self.assertEqual((sender.get_value(0, 1), sender.get_value(0, 2)), (0, 255))


class CellTests(unittest.TestCase):
    def test_gdtf_cells(self):
        with tempfile.TemporaryDirectory() as d:
            types, _ = load_gdtf(write_gdtf(d))
        std, pix = types
        self.assertEqual(std.parts, [])
        self.assertEqual(pix.parts, ["Pixel1", "Pixel2"])
        self.assertEqual(pix.part_grid(), {"Pixel1": (0, 0), "Pixel2": (1, 0)})
        self.assertEqual([c.offsets[0] for c in pix.part_channels("Pixel2")], [4, 5, 6])
        self.assertEqual(len(pix.part_channels(None)), 6)

    def test_cell_preview_and_intensity(self):
        with tempfile.TemporaryDirectory() as d:
            _, pix = load_gdtf(write_gdtf(d))[0]
        sender = FakeSender()
        bar = Fixture("Bar", pix, 0, 1)
        bar.write_values(sender, mix_values(pix, 1, 0, 0))
        cell2 = pix.part_channels("Pixel2")
        bar.write_values(sender, intensity_values(pix, 0.0, cell2))
        self.assertEqual(preview_color(bar, sender, "Pixel1"), (1.0, 0.0, 0.0))
        self.assertEqual(preview_color(bar, sender, "Pixel2"), (0.0, 0.0, 0.0))

    def test_positions_saved(self):
        rgb = next(t for t in builtin_types() if t.name == "Generic RGB")
        state = TesterState(fixtures=[Fixture("A", rgb, 0, 1, x=12.0, y=-30.5),
                                      Fixture("B", rgb, 0, 4)])
        data = build_state_data(state)
        self.assertEqual((data["fixtures"][0]["x"], data["fixtures"][0]["y"]), (12.0, -30.5))
        self.assertNotIn("x", data["fixtures"][1])
        loaded = parse_state_data(json.loads(json.dumps(data)))
        self.assertEqual((loaded.fixtures[0].x, loaded.fixtures[0].y), (12.0, -30.5))
        self.assertIsNone(loaded.fixtures[1].x)


class ColorStepTests(unittest.TestCase):
    def test_steps_emitters(self):
        sender = FakeSender()
        t = next(t for t in builtin_types() if t.name == "Generic Dimmer RGB")
        fixture = Fixture("P", t, 0, 1)
        clock = [0.0]
        engine = PatternEngine(sender, clock=lambda: clock[0])
        engine.start(ColorStep([fixture], interval=1.0))
        self.assertEqual([sender.get_value(0, c) for c in (1, 2, 3, 4)], [255, 255, 0, 0])
        clock[0] = 1.2
        engine.tick()
        self.assertEqual([sender.get_value(0, c) for c in (1, 2, 3, 4)], [255, 0, 255, 0])

    def test_no_color(self):
        with self.assertRaises(ValueError):
            ColorStep([Fixture("D", builtin_types()[0], 0, 1)])


if __name__ == "__main__":
    unittest.main()
