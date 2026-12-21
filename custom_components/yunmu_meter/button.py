"""Manual read button."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import YunmuCoordinator
from .entity import meter_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: YunmuCoordinator = entry.runtime_data
    async_add_entities([YunmuReadNowButton(coordinator)])


class YunmuReadNowButton(CoordinatorEntity[YunmuCoordinator], ButtonEntity):
    """Trigger one immediate read (serialised with scheduled reads)."""

    _attr_has_entity_name = True
    _attr_translation_key = "read_now"
    _attr_icon = "mdi:bluetooth-transfer"

    def __init__(self, coordinator: YunmuCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_read_now"
        self._attr_device_info = meter_device_info(coordinator)
        self.entity_id = f"button.yunmu_{coordinator.kind}_read_now"

    async def async_press(self) -> None:
        await self.coordinator.async_manual_read()
