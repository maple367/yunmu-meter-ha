"""Constants for the Yunmu BLE Meter integration."""
from __future__ import annotations

from typing import Final

DOMAIN: Final = "yunmu_meter"
PLATFORMS: Final = ["sensor", "number", "button"]

CONF_ADDRESS: Final = "address"
CONF_KIND: Final = "kind"
CONF_TX_KEY: Final = "tx_key"
CONF_POLL_INTERVAL: Final = "poll_interval"
CONF_UNIT_PRICE: Final = "unit_price"

KIND_POWER: Final = "power"
KIND_WATER: Final = "water"
KINDS: Final = (KIND_POWER, KIND_WATER)

DEFAULT_POLL_INTERVAL: Final = 15
MIN_POLL_INTERVAL: Final = 5
MAX_POLL_INTERVAL: Final = 120

DEFAULT_UNIT_PRICE: Final = 0.0
MIN_UNIT_PRICE: Final = 0.0
MAX_UNIT_PRICE: Final = 100.0

STALE_AFTER_SECONDS: Final = 3600
RETRY_AFTER_SECONDS: Final = 180
MANUAL_READ_COOLDOWN_SECONDS: Final = 10.0

STORAGE_VERSION: Final = 1
