"""Editable per-meter unit price."""
from __future__ import annotations

from math import isfinite

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_UNIT_PRICE,
    KIND_POWER,
    MAX_UNIT_PRICE,
    MIN_UNIT_PRICE,
)
from .coordinator import YunmuCoordinator
from .entity import meter_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: YunmuCoordinator = entry.runtime_data
    async_add_entities([YunmuUnitPriceNumber(coordinator)])


class YunmuUnitPriceNumber(CoordinatorEntity[YunmuCoordinator], NumberEntity):
    """Price per kWh or m³ used only for the estimated balance sensor."""

    _attr_has_entity_name = True
    _attr_translation_key = "unit_price"
    _attr_icon = "mdi:currency-cny"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = MIN_UNIT_PRICE
    _attr_native_max_value = MAX_UNIT_PRICE
    _attr_native_step = 0.001

    def __init__(self, coordinator: YunmuCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_unit_price"
        self._attr_native_unit_of_measurement = (
            "CNY/kWh" if coordinator.kind == KIND_POWER else "CNY/m³"
        )
        self._attr_device_info = meter_device_info(coordinator)
        self.entity_id = f"number.yunmu_{coordinator.kind}_unit_price"

    @property
    def native_value(self) -> float:
        return round(self.coordinator.unit_price, 4)

    async def async_set_native_value(self, value: float) -> None:
        if not isfinite(value) or not MIN_UNIT_PRICE <= value <= MAX_UNIT_PRICE:
            raise ValueError(
                f"Unit price must be between {MIN_UNIT_PRICE} and {MAX_UNIT_PRICE}"
            )
        new_price = float(value)
        if abs(new_price - self.coordinator.unit_price) < 1e-9:
            return
        self.hass.config_entries.async_update_entry(
            self.coordinator.entry,
            options={**self.coordinator.entry.options, CONF_UNIT_PRICE: new_price},
        )
        self.coordinator.async_update_listeners()
