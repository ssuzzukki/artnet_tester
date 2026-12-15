"""Art-Net (ArtDMX) output engine.

The DMX buffers held here are the single source of truth for every output
value: fixture controls, the monitor and test patterns all read and write
through this class.
"""

import ipaddress
import socket
import threading
import time

ARTNET_PORT = 6454
MAX_UNIVERSE = 32767
DMX_CHANNELS = 512
SEND_INTERVAL = 0.025  # 40 Hz


def validate_ipv4(ip):
    cleaned = ip.strip()
    try:
        return str(ipaddress.IPv4Address(cleaned))
    except ipaddress.AddressValueError as exc:
        raise ValueError(f"Invalid IPv4 address: {cleaned or '(empty)'}") from exc


def make_artdmx_packet(universe, dmx, sequence=0):
    """Build an ArtDMX packet (protocol version 14) for a 15-bit port address."""
    if not (0 <= universe <= MAX_UNIVERSE):
        raise ValueError(f"Universe must be between 0 and {MAX_UNIVERSE}.")
    length = len(dmx)
    packet = bytearray(b"Art-Net\x00")
    packet += b"\x00\x50"  # OpDmx (little endian 0x5000)
    packet += b"\x00\x0e"  # Protocol version 14
    packet.append(sequence & 0xFF)
    packet.append(0)  # Physical
    packet += bytes((universe & 0xFF, (universe >> 8) & 0x7F))
    packet += bytes(((length >> 8) & 0xFF, length & 0xFF))
    packet += bytes(dmx)
    return bytes(packet)


class ArtNetSender:
    PORT = ARTNET_PORT

    def __init__(self, target_ip="127.0.0.1"):
        self.target_ip = validate_ipv4(target_ip)
        self.last_error = None
        self.output_enabled = True
        self.universes = {}
        self._sequence = {}
        self.lock = threading.Lock()

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Allow sending to broadcast addresses such as 2.255.255.255.
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        self.running = True
        self.thread = threading.Thread(target=self._send_loop, daemon=True)
        self.thread.start()

    # ----- configuration -----

    def set_ip(self, ip):
        validated = validate_ipv4(ip)
        with self.lock:
            self.target_ip = validated
            self.last_error = None
        return validated

    def set_output_enabled(self, enabled):
        with self.lock:
            self.output_enabled = bool(enabled)

    def get_status(self):
        with self.lock:
            return self.target_ip, self.last_error, self.output_enabled

    # ----- DMX buffer access -----

    def _buffer(self, universe):
        buf = self.universes.get(universe)
        if buf is None:
            buf = bytearray(DMX_CHANNELS)
            self.universes[universe] = buf
        return buf

    def ensure_universe(self, universe):
        if 0 <= universe <= MAX_UNIVERSE:
            with self.lock:
                self._buffer(universe)

    def get_value(self, universe, channel):
        with self.lock:
            buf = self.universes.get(universe)
            if buf is None or not (1 <= channel <= DMX_CHANNELS):
                return 0
            return buf[channel - 1]

    def get_universe(self, universe):
        """Return a copy (bytes) of a universe, zeros if it does not exist."""
        with self.lock:
            buf = self.universes.get(universe)
            return bytes(buf) if buf is not None else bytes(DMX_CHANNELS)

    def active_universes(self):
        with self.lock:
            return sorted(self.universes)

    def set_value(self, universe, channel, value):
        self.set_values(universe, {channel: value})

    def set_values(self, universe, values):
        """Set several channels of one universe at once ({channel: value})."""
        if not (0 <= universe <= MAX_UNIVERSE):
            return
        with self.lock:
            buf = self._buffer(universe)
            for channel, value in values.items():
                if 1 <= channel <= DMX_CHANNELS:
                    buf[channel - 1] = max(0, min(255, int(value)))

    def fill_universe(self, universe, value):
        if not (0 <= universe <= MAX_UNIVERSE):
            return
        value = max(0, min(255, int(value)))
        with self.lock:
            self.universes[universe] = bytearray([value] * DMX_CHANNELS)

    def blackout(self):
        with self.lock:
            for universe in self.universes:
                self.universes[universe] = bytearray(DMX_CHANNELS)

    def snapshot(self):
        with self.lock:
            return {u: bytes(buf) for u, buf in self.universes.items()}

    def restore(self, snapshot):
        with self.lock:
            for universe in list(self.universes):
                if universe not in snapshot:
                    self.universes[universe] = bytearray(DMX_CHANNELS)
            for universe, data in snapshot.items():
                self.universes[universe] = bytearray(data)

    def load_universes(self, universes):
        """Replace all buffers ({universe: iterable of 512 values})."""
        new = {}
        for universe, data in universes.items():
            buf = bytearray(DMX_CHANNELS)
            for index, value in enumerate(list(data)[:DMX_CHANNELS]):
                buf[index] = max(0, min(255, int(value)))
            new[universe] = buf
        with self.lock:
            self.universes = new

    # ----- sending -----

    def _next_sequence(self, universe):
        seq = self._sequence.get(universe, 0) % 255 + 1  # 1..255, 0 = disabled
        self._sequence[universe] = seq
        return seq

    def _send_loop(self):
        while self.running:
            with self.lock:
                target_ip = self.target_ip
                enabled = self.output_enabled
                frames = {u: bytes(b) for u, b in self.universes.items()}

            if enabled and frames:
                send_error = None
                for universe in sorted(frames):
                    packet = make_artdmx_packet(
                        universe, frames[universe], self._next_sequence(universe)
                    )
                    try:
                        self.sock.sendto(packet, (target_ip, self.PORT))
                    except OSError as exc:
                        send_error = f"Send failed ({target_ip}:{self.PORT}): {exc}"
                        break
                with self.lock:
                    if self.target_ip == target_ip:
                        self.last_error = send_error

            time.sleep(SEND_INTERVAL)

    def stop(self):
        self.running = False
        self.thread.join(timeout=0.5)
        self.sock.close()
