"""Sensors for Yunmu BLE Meter."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import KIND_POWER
from .coordinator import YunmuCoordinator
from .entity import meter_device_info

STATUS_OPTIONS = ["ok", "failed", "pending"]


def _descriptions(coordinator: YunmuCoordinator) -> tuple[SensorEntityDescription, ...]:
    if coordinator.kind == KIND_POWER:
        device_class = SensorDeviceClass.ENERGY
        unit = UnitOfEnergy.KILO_WATT_HOUR
    else:
        device_class = SensorDeviceClass.WATER
        unit = UnitOfVolume.CUBIC_METERS
    return (
        SensorEntityDescription(
            key="remaining",
            translation_key="remaining",
            device_class=device_class,
            native_unit_of_measurement=unit,
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
        ),
        SensorEntityDescription(
            key="total",
            translation_key="total",
            device_class=device_class,
            native_unit_of_measurement=unit,
            state_class=SensorStateClass.TOTAL_INCREASING,
            suggested_display_precision=2,
        ),
        SensorEntityDescription(
            key="balance",
            translation_key="balance",
            device_class=SensorDeviceClass.MONETARY,
            native_unit_of_measurement="CNY",
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
            icon="mdi:cash",
        ),
        SensorEntityDescription(
            key="last_read",
            translation_key="last_read",
            device_class=SensorDeviceClass.TIMESTAMP,
            entity_category=EntityCategory.DIAGNOSTIC,
            icon="mdi:clock-check-outline",
        ),
        SensorEntityDescription(
            key="status",
            translation_key="status",
            device_class=SensorDeviceClass.ENUM,
            options=STATUS_OPTIONS,
            entity_category=EntityCategory.DIAGNOSTIC,
            icon="mdi:bluetooth-connect",
        ),
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: YunmuCoordinator = entry.runtime_data
    async_add_entities(
        YunmuSensor(coordinator, description)
        for description in _descriptions(coordinator)
    )


class YunmuSensor(CoordinatorEntity[YunmuCoordinator], SensorEntity):
    """Expose one field of the last successful meter reading."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: YunmuCoordinator,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.address}_{description.key}"
        self._attr_device_info = meter_device_info(coordinator)
        self.entity_id = f"sensor.yunmu_{coordinator.kind}_{description.key}"

    @property
    def available(self) -> bool:
        """Keep last good values during short failures, hide stale quantities."""
        key = self.entity_description.key
        if key in ("status", "last_read"):
            return True
        if not self.coordinator.is_fresh:
            return False
        if key == "balance":
            return self.coordinator.unit_price > 0
        return True

    @property
    def native_value(self) -> float | datetime | str | None:
        coordinator = self.coordinator
        key = self.entity_description.key
        if key == "status":
            return coordinator.status
        if key == "last_read":
            return coordinator.last_success
        if coordinator.data is None:
            return None
        if key == "remaining":
            return coordinator.data.remaining
        if key == "total":
            return coordinator.data.total
        if key == "balance":
            price = coordinator.unit_price
            if price <= 0:
                return None
            return round(coordinator.data.remaining * price, 2)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        if self.entity_description.key != "status":
            return None
        coordinator = self.coordinator
        return {
            "last_attempt": (
                coordinator.last_attempt.isoformat()
                if coordinator.last_attempt is not None
                else None
            ),
            "last_error": coordinator.last_error,
            "consecutive_failures": coordinator.consecutive_failures,
        }
