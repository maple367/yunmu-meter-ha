"""One-connection BLE reader for Yunmu meters."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

from .protocol import (
    NOTIFY_UUID,
    WRITE_UUID,
    MeterProfile,
    MeterReading,
    ProtocolError,
    build_request,
    decode_response,
)

_LOGGER = logging.getLogger(__name__)


class MeterTransportError(Exception):
    """The BLE link could not be established or used."""


async def read_once(
    device: BLEDevice,
    profile: MeterProfile,
    keys: Sequence[int],
    seq_start: int,
) -> MeterReading | None:
    """Connect once, try each candidate XOR key, return a reading or None.

    Each key uses its own rotating sequence id. A notification is accepted only
    when it matches the current sequence and the profile checksum/length.
    """
    loop = asyncio.get_running_loop()
    state: dict[str, Any] = {"seq": 0, "key": 0, "future": None}

    def on_notify(_sender: object, payload: bytearray) -> None:
        future = state["future"]
        if not isinstance(future, asyncio.Future) or future.done():
            return
        raw = bytes(payload)
        try:
            reading = decode_response(
                profile, raw, int(state["seq"]), int(state["key"])
            )
        except ProtocolError as err:
            _LOGGER.debug("Ignoring notification (len=%d): %s", len(raw), err)
            return
        future.set_result(reading)

    client: BleakClient | None = None
    notify_started = False
    try:
        client = await establish_connection(
            BleakClient,
            device,
            device.address,
            max_attempts=1,
            timeout=profile.connect_timeout,
        )
        await client.start_notify(NOTIFY_UUID, on_notify)
        notify_started = True
        await asyncio.sleep(0.8)
        for index, key in enumerate(keys):
            seq = (seq_start + index) & 0xFF
            future = loop.create_future()
            state["seq"] = seq
            state["key"] = key
            state["future"] = future
            await client.write_gatt_char(
                WRITE_UUID, build_request(profile, seq, key), response=False
            )
            try:
                return await asyncio.wait_for(future, timeout=profile.request_timeout)
            except TimeoutError:
                if not future.done():
                    future.cancel()
                continue
        return None
    except MeterTransportError:
        raise
    except (BleakError, TimeoutError, OSError, EOFError) as err:
        raise MeterTransportError(f"{type(err).__name__}: {err}") from err
    finally:
        state["future"] = None
        if client is not None:
            if notify_started and client.is_connected:
                try:
                    await client.stop_notify(NOTIFY_UUID)
                except Exception:  # noqa: BLE001 - best-effort teardown
                    _LOGGER.debug("Could not stop notifications", exc_info=True)
            if client.is_connected:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001 - best-effort teardown
                    _LOGGER.debug("Could not disconnect", exc_info=True)
