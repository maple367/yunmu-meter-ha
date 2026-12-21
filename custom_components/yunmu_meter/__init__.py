"""Yunmu BLE Meter integration.

Read-only local BLE reads of Yunmu / Baozupo prepaid electricity and water
meters. Runs inside Home Assistant using the Bluetooth integration; no cloud
account, local timer or helper script is required.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PLATFORMS
from .coordinator import YunmuCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one meter and start a background first refresh."""
    coordinator = YunmuCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await coordinator.async_load_state()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), f"{DOMAIN}_first_refresh"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload one meter."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
