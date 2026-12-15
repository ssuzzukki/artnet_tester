import io
import json
import os
import tempfile
import unittest
import zipfile

from artnet_tester.artnet import make_artdmx_packet
from artnet_tester.fixture import (
    Fixture,
    builtin_types,
    color_values,
    highlight_values,
    intensity_values,
    parse_channel_list,
)
from artnet_tester.gdtf import load_gdtf, parse_dmx_value
from artnet_tester.patterns import ChannelChase, FixtureChase, PatternEngine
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
    <Geometries>
      <Geometry Name="Base">
        <Geometry Name="Yoke"><Geometry Name="Head"><Beam Name="Beam"/></Geometry></Geometry>
      </Geometry>
      <Geometry Name="Pixel"><Beam Name="PixelBeam"/></Geometry>
      <Geometry Name="Bar">
        <GeometryReference Name="Pixel1" Geometry="Pixel"><Break DMXOffset="1"/></GeometryReference>
        <GeometryReference Name="Pixel2" Geometry="Pixel"><Break DMXOffset="4"/></GeometryReference>
      </Geometry>
    </Geometries>
    <DMXModes>
      <DMXMode Name="Standard" Geometry="Base">
        <DMXChannels>
          <DMXChannel Offset="1,2" Geometry="Yoke" InitialFunction="Yoke_Pan.Pan.Pan">
            <LogicalChannel Attribute="Pan">
              <ChannelFunction Name="Pan" Attribute="Pan" DMXFrom="0/1" Default="128/1"/>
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
              <ChannelFunction Name="Strobe" Attribute="Shutter1Strobe" DMXFrom="30/1" Default="30/1">
                <ChannelSet Name="Slow" DMXFrom="30/1"/>
                <ChannelSet Name="Fast" DMXFrom="200/1"/>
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


def write_gdtf(directory):
    path = os.path.join(directory, "test.gdtf")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("description.xml", GDTF_XML)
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
        values = {c.name: v for c, v in color_values(rgb, "Red").items()}
        self.assertEqual(values, {"R": 255, "G": 0, "B": 0})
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
        self.assertEqual([c.attribute for c in std.channels], ["Pan", "Dimmer", "Shutter1"])
        pan, dimmer, shutter = std.channels
        self.assertEqual(pan.offsets, [1, 2])
        self.assertEqual(pan.default, 32896)  # 128/1 byte-mirrored to 16 bit
        self.assertEqual(dimmer.highlight, 255)
        self.assertEqual(shutter.highlight, 20)
        self.assertIn(("Strobe / Fast", 200), shutter.presets)
        self.assertEqual(std.footprint, 4)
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
        self.assertEqual(loaded.fixtures[0].fixture_type.channels[0].offsets, [1, 2])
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


if __name__ == "__main__":
    unittest.main()
