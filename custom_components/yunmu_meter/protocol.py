"""Observed read-only frame protocol for Yunmu / Baozupo prepaid meters.

The frame layout is derived from public reverse-engineering notes:
  * Tenqui-Noir/yunmu-ble-ha (YM-M4-BE electricity profile)
  * CivetWyan/baozupo-meter (electricity and water profiles)

This module has no Home Assistant or Bluetooth dependencies. It only builds
the fixed read requests and validates the matching notifications. There is no
recharge, clear, relay-control or raw-write functionality here.
"""
from __future__ import annotations

from dataclasses import dataclass

SERVICE_UUID = "49535343-fe7d-4ae5-8fa9-9fafd205e455"
WRITE_UUID = "49535343-8841-43f4-a8d4-ecbe34729bb3"
NOTIFY_UUID = "49535343-1e4d-4bd9-ba61-23c647249616"

MAX_VALUE = 10_000_000.0


class ProtocolError(ValueError):
    """The received bytes are not a valid meter response."""


@dataclass(frozen=True, slots=True)
class MeterProfile:
    """Protocol and link parameters for one meter family."""

    kind: str
    body: bytes
    tail: int
    response_length: int
    response_len_byte: int
    unit: str
    connect_timeout: float
    request_timeout: float
    attempts: int
    known_keys: tuple[int, ...]
    widen_conn_params: bool = False


# The XOR key is per meter. Keys below are only the first guesses; the
# coordinator falls back to sweeping all 256 values when none of them replies.
PROFILES: dict[str, MeterProfile] = {
    "power": MeterProfile(
        kind="power",
        body=b"",
        tail=0x08,
        response_length=20,
        response_len_byte=0x10,
        unit="kWh",
        connect_timeout=35.0,
        request_timeout=1.0,
        attempts=2,
        known_keys=(0xD5, 0x61),
    ),
    "water": MeterProfile(
        kind="water",
        body=b"\x03\xfc",
        tail=0xF7,
        response_length=19,
        response_len_byte=0x0E,
        unit="m³",
        connect_timeout=90.0,
        request_timeout=2.0,
        attempts=4,
        known_keys=(0x43,),
        widen_conn_params=True,
    ),
}


@dataclass(frozen=True, slots=True)
class MeterReading:
    """Decoded remaining and cumulative meter quantities."""

    remaining: float
    total: float
    seq: int
    tx_key: int


def build_request(profile: MeterProfile, seq: int, tx_key: int) -> bytes:
    """Build the fixed read request and apply the per-meter XOR key."""
    if not 0 <= tx_key <= 0xFF or not 0 <= seq <= 0xFF:
        raise ValueError("seq and tx_key must be 8-bit values")
    plain = [0x01, seq, len(profile.body), *profile.body]
    plain.append((0x10 + sum(plain)) & 0xFF)
    plain.append(seq ^ profile.tail)
    return bytes(value ^ tx_key for value in plain)


def decode_response(
    profile: MeterProfile, payload: bytes, seq: int, tx_key: int
) -> MeterReading:
    """Validate a notification against the request sequence and checksum.

    ``tx_key`` is the request XOR key used for this attempt; it is stored on
    the reading so a key found during a sweep can be persisted.
    """
    wire = bytes(payload)
    if len(wire) != profile.response_length:
        raise ProtocolError(
            f"Expected {profile.response_length} bytes, received {len(wire)}"
        )
    response_key = wire[0] ^ 0x01
    data = bytes(value ^ response_key for value in wire)
    if data[0] != 0x01:
        raise ProtocolError("Unexpected response header")
    if data[1] != seq:
        raise ProtocolError(f"Sequence mismatch: got {data[1]}, expected {seq}")
    if data[2] != profile.response_len_byte:
        raise ProtocolError("Unexpected payload length byte")
    if (0x10 + sum(data[: profile.response_length - 2])) & 0xFF != data[-2]:
        raise ProtocolError("Checksum mismatch")
    remaining = int.from_bytes(data[7:11], "big") / 100
    total = int.from_bytes(data[11:15], "big") / 100
    if not (0 <= remaining <= MAX_VALUE and 0 <= total <= MAX_VALUE):
        raise ProtocolError("Implausible meter value")
    return MeterReading(
        remaining=remaining,
        total=total,
        seq=seq,
        tx_key=tx_key,
    )
