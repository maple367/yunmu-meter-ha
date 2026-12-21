"""Offline protocol tests for the Yunmu BLE Meter integration."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "yunmu_meter"
    / "protocol.py"
)
_SPEC = importlib.util.spec_from_file_location("yunmu_protocol", _PATH)
assert _SPEC and _SPEC.loader
protocol = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = protocol
_SPEC.loader.exec_module(protocol)

PROFILES = protocol.PROFILES
ProtocolError = protocol.ProtocolError
build_request = protocol.build_request
decode_response = protocol.decode_response


def make_response(profile, seq: int, remaining: float, total: float, response_key: int) -> bytes:
    """Build a synthetic notification with valid checksum and chosen key."""
    data = bytearray(profile.response_length)
    data[0] = 0x01
    data[1] = seq
    data[2] = profile.response_len_byte
    data[7:11] = int(round(remaining * 100)).to_bytes(4, "big")
    data[11:15] = int(round(total * 100)).to_bytes(4, "big")
    data[-2] = (0x10 + sum(data[:-2])) & 0xFF
    data[-1] = 0x5A
    return bytes(value ^ response_key for value in data)


class ProtocolTests(unittest.TestCase):
    def test_request_layout(self):
        for profile in PROFILES.values():
            key, seq = 0x3C, 0xA7
            wire = build_request(profile, seq, key)
            self.assertEqual(len(wire), 3 + len(profile.body) + 2)
            plain = bytes(value ^ key for value in wire)
            self.assertEqual(plain[0], 0x01)
            self.assertEqual(plain[1], seq)
            self.assertEqual(plain[2], len(profile.body))
            self.assertEqual(plain[-2], (0x10 + sum(plain[:-2])) & 0xFF)
            self.assertEqual(plain[-1], seq ^ profile.tail)

    def test_decode_roundtrip(self):
        for profile in PROFILES.values():
            for remaining, total in ((0.0, 0.0), (10.1, 62.5), (12345.67, 98765.43)):
                key, response_key = 0x52, 0xE7
                wire = make_response(profile, 0x33, remaining, total, response_key)
                reading = decode_response(profile, wire, 0x33, key)
                self.assertEqual(reading.remaining, remaining)
                self.assertEqual(reading.total, total)
                self.assertEqual(reading.seq, 0x33)
                self.assertEqual(reading.tx_key, key)

    def test_rejects_bad_frames(self):
        profile = PROFILES["power"]
        good = make_response(profile, 0x44, 1.25, 2.5, 0xEA)
        with self.assertRaises(ProtocolError):
            decode_response(profile, good[:-1], 0x44, 0x36)
        with self.assertRaises(ProtocolError):
            decode_response(profile, good, 0x45, 0x36)
        damaged = bytearray(good)
        damaged[5] ^= 0x01
        with self.assertRaises(ProtocolError):
            decode_response(profile, bytes(damaged), 0x44, 0x36)
        too_large = make_response(profile, 0x44, 0.0, 0.0, 0xEA)
        data = bytearray(v ^ 0xEA for v in too_large)
        data[7:11] = (1_100_000_000).to_bytes(4, "big")
        data[-2] = (0x10 + sum(data[:-2])) & 0xFF
        with self.assertRaises(ProtocolError):
            decode_response(profile, bytes(v ^ 0xEA for v in data), 0x44, 0x36)

    def test_rejects_wrong_profile(self):
        water_wire = make_response(PROFILES["water"], 0x10, 1.0, 2.0, 0x61)
        with self.assertRaises(ProtocolError):
            decode_response(PROFILES["power"], water_wire, 0x10, 0xC4)


if __name__ == "__main__":
    unittest.main()
