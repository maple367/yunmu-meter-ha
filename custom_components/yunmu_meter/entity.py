"""Shared entity helpers for Yunmu BLE Meter."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, KIND_WATER
from .coordinator import YunmuCoordinator


def meter_device_info(coordinator: YunmuCoordinator) -> DeviceInfo:
    """Return the device description shared by all entities of one meter."""
    kind = "water" if coordinator.kind == KIND_WATER else "electricity"
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.address)},
        name=coordinator.entry.title,
        manufacturer="Yunmu (unofficial)",
        model=f"BLE prepaid {kind} meter",
        connections={("bluetooth", coordinator.address)},
    )
