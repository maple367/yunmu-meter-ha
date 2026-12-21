"""Polling coordinator for one Yunmu BLE meter."""
from __future__ import annotations

import asyncio
import logging
import math
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from bleak import BleakScanner
from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import mgmt
from .const import (
    CONF_POLL_INTERVAL,
    CONF_TX_KEY,
    CONF_UNIT_PRICE,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_UNIT_PRICE,
    DOMAIN,
    MANUAL_READ_COOLDOWN_SECONDS,
    MAX_POLL_INTERVAL,
    MIN_POLL_INTERVAL,
    RETRY_AFTER_SECONDS,
    STALE_AFTER_SECONDS,
    STORAGE_VERSION,
)
from .protocol import PROFILES, MeterReading
from .transport import MeterTransportError, read_once

_LOGGER = logging.getLogger(__name__)

SWEEP_CHUNK = 32


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _key_order(profile, configured: int | None) -> list[int]:
    if configured is not None:
        return [configured]
    ordered = list(profile.known_keys)
    known = set(ordered)
    ordered.extend(key for key in range(256) if key not in known)
    return ordered


class YunmuCoordinator(DataUpdateCoordinator[MeterReading | None]):
    """Read one meter on a schedule, serialising BLE work across meters."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.address: str = entry.data["address"]
        self.kind: str = entry.data["kind"]
        self.profile = PROFILES[self.kind]
        configured = entry.data.get(CONF_TX_KEY)
        self._tx_key: int | None = int(configured) if configured is not None else None
        self._key_order = _key_order(self.profile, self._tx_key)
        self._sweep_cursor = 0
        self._seq = secrets.randbelow(256)
        self._manual_lock = asyncio.Lock()
        self._last_manual = 0.0
        self.last_success: datetime | None = None
        self.last_attempt: datetime | None = None
        self.last_error: str | None = None
        self.status = "pending"
        self.consecutive_failures = 0
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{self.address.replace(':', '').lower()}",
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {self.address}",
            config_entry=entry,
            update_interval=timedelta(minutes=self.poll_interval),
        )

    @property
    def poll_interval(self) -> int:
        """Polling interval in minutes, bounded to the documented range."""
        raw = self.entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = DEFAULT_POLL_INTERVAL
        return min(max(value, MIN_POLL_INTERVAL), MAX_POLL_INTERVAL)

    @property
    def unit_price(self) -> float:
        """User supplied price per unit; 0 means 'not configured'."""
        raw = self.entry.options.get(CONF_UNIT_PRICE, DEFAULT_UNIT_PRICE)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return DEFAULT_UNIT_PRICE
        if not math.isfinite(value) or value < 0:
            return DEFAULT_UNIT_PRICE
        return value

    @property
    def stale_after_seconds(self) -> int:
        """How long a successful reading stays visible without a new one."""
        return max(STALE_AFTER_SECONDS, self.poll_interval * 120)

    @property
    def is_fresh(self) -> bool:
        if self.data is None or self.last_success is None:
            return False
        age = (datetime.now(UTC) - self.last_success).total_seconds()
        return age <= self.stale_after_seconds

    async def async_load_state(self) -> None:
        """Restore the last successful reading so restarts keep the values."""
        try:
            saved = await self._store.async_load()
        except Exception:  # noqa: BLE001 - restore is best effort
            _LOGGER.debug("Could not load saved state", exc_info=True)
            return
        if not isinstance(saved, dict) or saved.get("kind") != self.kind:
            return
        reading = saved.get("reading")
        last_success = _parse_iso(saved.get("last_success"))
        if not isinstance(reading, dict) or last_success is None:
            return
        try:
            remaining = float(reading["remaining"])
            total = float(reading["total"])
            seq = int(reading.get("seq", 0)) & 0xFF
            tx_key = int(reading.get("tx_key", self._tx_key or 0)) & 0xFF
        except (KeyError, TypeError, ValueError):
            return
        if not all(math.isfinite(value) and value >= 0 for value in (remaining, total)):
            return
        self.data = MeterReading(
            remaining=remaining, total=total, seq=seq, tx_key=tx_key
        )
        self.last_success = last_success
        self.last_attempt = _parse_iso(saved.get("last_attempt")) or last_success
        error = saved.get("last_error")
        self.last_error = error if isinstance(error, str) else None
        status = saved.get("status")
        self.status = status if status in ("ok", "failed", "pending") else "ok"
        try:
            failures = int(saved.get("consecutive_failures", 0))
        except (TypeError, ValueError):
            failures = 0
        self.consecutive_failures = max(0, failures)

    async def _async_save_state(self) -> None:
        data: dict[str, Any] = {
            "kind": self.kind,
            "reading": None,
            "last_success": _iso(self.last_success),
            "last_attempt": _iso(self.last_attempt),
            "last_error": self.last_error,
            "status": self.status,
            "consecutive_failures": self.consecutive_failures,
        }
        if self.data is not None:
            data["reading"] = {
                "remaining": self.data.remaining,
                "total": self.data.total,
                "seq": self.data.seq,
                "tx_key": self.data.tx_key,
            }
        try:
            await self._store.async_save(data)
        except Exception:  # noqa: BLE001 - never turn a read into a failure
            _LOGGER.debug("Could not save state", exc_info=True)

    def _candidate_keys(self) -> list[int]:
        if self._tx_key is not None:
            return [self._tx_key]
        keys = self._key_order[self._sweep_cursor : self._sweep_cursor + SWEEP_CHUNK]
        if not keys:
            self._sweep_cursor = 0
            keys = self._key_order[:SWEEP_CHUNK]
        return keys

    def _remember_key(self, key: int) -> None:
        """Persist an auto-detected XOR key in the config entry."""
        self._tx_key = key
        self._key_order = [key]
        self._sweep_cursor = 0
        self.hass.config_entries.async_update_entry(
            self.entry, data={**self.entry.data, CONF_TX_KEY: key}
        )
        _LOGGER.info("Detected and saved XOR key for %s", self.address)

    async def _async_local_scan(self):
        """Fallback active scan on the local adapter when HA has no fresh device."""
        try:
            return await BleakScanner.find_device_by_address(
                self.address, timeout=12.0
            )
        except (BleakError, OSError, TimeoutError) as err:
            _LOGGER.debug("Local scan failed for %s: %s", self.kind, err)
            return None

    async def _async_get_device(self, *, prefer_local_scan: bool):
        if prefer_local_scan:
            device = await self._async_local_scan()
            if device is not None:
                return device
        for _ in range(6):
            if bluetooth.async_scanner_devices_by_address(
                self.hass, self.address, connectable=True
            ):
                device = bluetooth.async_ble_device_from_address(
                    self.hass, self.address, connectable=True
                )
                if device is not None:
                    return device
            await asyncio.sleep(1)
        return await self._async_local_scan()

    async def _async_update_data(self) -> MeterReading | None:
        lock: asyncio.Lock = self.hass.data.setdefault(DOMAIN, {}).setdefault(
            "read_lock", asyncio.Lock()
        )
        async with lock:
            return await self._async_read_locked()

    async def _async_read_locked(self) -> MeterReading | None:
        self.last_attempt = datetime.now(UTC)
        candidate_keys = self._candidate_keys()
        errors: list[str] = []
        for attempt in range(1, self.profile.attempts + 1):
            try:
                if self.profile.widen_conn_params:
                    status = await self.hass.async_add_executor_job(
                        mgmt.load_conn_params, self.address
                    )
                    if status != 0:
                        _LOGGER.debug(
                            "Wider connection parameters unavailable (status=%s); "
                            "continuing with adapter defaults",
                            status,
                        )
                device = await self._async_get_device(prefer_local_scan=attempt > 1)
                if device is None:
                    raise MeterTransportError(
                        "not seen by a connectable Bluetooth adapter"
                    )
                reading = await read_once(
                    device, self.profile, candidate_keys, self._seq
                )
                if reading is None:
                    if self._tx_key is None:
                        self._sweep_cursor += len(candidate_keys)
                    raise MeterTransportError("no matching response")
            except (MeterTransportError, BleakError, TimeoutError, OSError) as err:
                self._seq = (self._seq + 1) & 0xFF
                message = f"{type(err).__name__}: {err}"
                errors.append(message)
                self.last_error = message[:200]
                _LOGGER.debug(
                    "%s read attempt %d/%d failed: %s",
                    self.kind,
                    attempt,
                    self.profile.attempts,
                    err,
                )
                if attempt < self.profile.attempts:
                    await asyncio.sleep(2)
                continue

            self._seq = (reading.seq + 1) & 0xFF
            if self._tx_key is None:
                self._remember_key(reading.tx_key)
            self.data = reading
            self.last_success = datetime.now(UTC)
            self.last_error = None
            self.status = "ok"
            self.consecutive_failures = 0
            await self._async_save_state()
            _LOGGER.info(
                "%s %s: remaining=%.2f %s, total=%.2f %s",
                self.kind,
                self.address,
                reading.remaining,
                self.profile.unit,
                reading.total,
                self.profile.unit,
            )
            return reading

        self.status = "failed"
        self.consecutive_failures += 1
        await self._async_save_state()
        detail = errors[-1] if errors else "unknown error"
        raise UpdateFailed(
            f"Could not read {self.kind} meter {self.address}: {detail}",
            retry_after=RETRY_AFTER_SECONDS,
        )

    async def async_manual_read(self) -> None:
        """Read immediately, rejecting overlapping reads and rapid presses."""
        if self._manual_lock.locked():
            raise HomeAssistantError("A meter read is already in progress")
        async with self._manual_lock:
            now = time.monotonic()
            if now - self._last_manual < MANUAL_READ_COOLDOWN_SECONDS:
                raise HomeAssistantError(
                    "Please wait a few seconds before reading again"
                )
            self._last_manual = now
            await self.async_refresh()
            if not self.last_update_success:
                raise HomeAssistantError(
                    f"Reading failed: {self.last_error or 'unknown error'}"
                )
