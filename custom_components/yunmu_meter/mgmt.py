"""Best-effort BlueZ mgmt helper for wider LE connection parameters.

Weak meters (the water meter sits around -85 dBm) can drop during GATT
discovery under BlueZ's default 420 ms supervision timeout. Kernel connection
parameters are widened per device with MGMT_OP_LOAD_CONN_PARAM (0x0035).

The helper needs CAP_NET_ADMIN in the process/container running Home Assistant.
If that is unavailable it returns None and the caller simply continues with
the adapter defaults.
"""
from __future__ import annotations

import ctypes
import select
import struct

AF_BLUETOOTH = 31
SOCK_RAW = 3
BTPROTO_HCI = 1
HCI_CHANNEL_CONTROL = 3
MGMT_OP_LOAD_CONN_PARAM = 0x0035


class _SockaddrHci(ctypes.Structure):
    _fields_ = [
        ("hci_family", ctypes.c_ushort),
        ("hci_dev", ctypes.c_ushort),
        ("hci_channel", ctypes.c_ushort),
    ]


def load_conn_params(
    address: str,
    *,
    addr_type: int = 0x01,
    min_interval: int = 24,
    max_interval: int = 40,
    latency: int = 0,
    timeout: int = 0x0640,
    reply_timeout: float = 2.0,
) -> int | None:
    """Load connection parameters for one LE address.

    Returns the mgmt status byte (0 means success), or None when the helper is
    unavailable or the reply could not be read.
    """
    parts = address.split(":")
    if len(parts) != 6:
        return None
    try:
        mac = bytes(int(part, 16) for part in reversed(parts))
    except ValueError:
        return None

    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    fd = libc.socket(AF_BLUETOOTH, SOCK_RAW, BTPROTO_HCI)
    if fd < 0:
        return None
    try:
        sockaddr = _SockaddrHci(AF_BLUETOOTH, 0xFFFF, HCI_CHANNEL_CONTROL)
        if libc.bind(fd, ctypes.byref(sockaddr), ctypes.sizeof(sockaddr)) < 0:
            return None
        params = struct.pack("<H", 1) + mac + struct.pack(
            "<BHHHH", addr_type, min_interval, max_interval, latency, timeout
        )
        packet = struct.pack("<HHH", MGMT_OP_LOAD_CONN_PARAM, 0, len(params)) + params
        if libc.send(fd, packet, len(packet), 0) < 0:
            return None
        ready, _, _ = select.select([fd], [], [], reply_timeout)
        if not ready:
            return None
        buffer = ctypes.create_string_buffer(64)
        libc.recv.restype = ctypes.c_ssize_t
        size = libc.recv(fd, buffer, 64, 0)
        data = buffer.raw[: max(size, 0)]
        if len(data) < 9:
            return None
        _opcode, _index, _length = struct.unpack("<HHH", data[:6])
        event = struct.unpack("<H", data[6:8])[0]
        if event != MGMT_OP_LOAD_CONN_PARAM:
            return None
        return data[8]
    finally:
        libc.close(fd)
