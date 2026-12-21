"""Config flow and options for Yunmu BLE Meter."""
from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .const import (
    CONF_KIND,
    CONF_POLL_INTERVAL,
    CONF_TX_KEY,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    KIND_POWER,
    KINDS,
    MAX_POLL_INTERVAL,
    MIN_POLL_INTERVAL,
)

_MAC_RE = re.compile(r"^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$")
_KEY_RE = re.compile(r"^0[xX][0-9A-Fa-f]{1,2}$")

_KIND_SELECTOR = SelectSelector(
    SelectSelectorConfig(options=list(KINDS), translation_key="kind")
)


def _parse_key(value: Any) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    if not _KEY_RE.fullmatch(text):
        raise ValueError("invalid key")
    key = int(text, 16)
    if not 0 <= key <= 0xFF:
        raise ValueError("invalid key")
    return key


def _schema(
    *,
    address_default: str | None = None,
    kind_default: str = KIND_POWER,
    key_default: str = "",
) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if address_default is None:
        fields[vol.Required(CONF_ADDRESS)] = str
    fields[vol.Required(CONF_KIND, default=kind_default)] = _KIND_SELECTOR
    fields[vol.Optional(CONF_TX_KEY, default=key_default)] = str
    return vol.Schema(fields)


class YunmuMeterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a meter from discovery or by address."""

    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._name: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: bluetooth.BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Start a flow when a connectable YUNM advertisement is received."""
        name = discovery_info.name or discovery_info.device.name or ""
        address = (discovery_info.address or "").upper()
        if (
            not discovery_info.connectable
            or not name.upper().startswith("YUNM")
            or not _MAC_RE.fullmatch(address)
        ):
            return self.async_abort(reason="unsupported_device")
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        self._address = address
        self._name = name
        self.context["title_placeholders"] = {"name": name or address}
        return await self.async_step_discovered()

    async def async_step_discovered(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered meter: choose its type and optional XOR key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                key = _parse_key(user_input.get(CONF_TX_KEY))
            except ValueError:
                errors[CONF_TX_KEY] = "invalid_key"
            else:
                assert self._address is not None
                return self._create_entry(
                    self._address,
                    user_input[CONF_KIND],
                    key,
                    self._name or self._address,
                )
        return self.async_show_form(
            step_id="discovered",
            data_schema=_schema(
                kind_default=(user_input or {}).get(CONF_KIND, KIND_POWER),
                key_default=(user_input or {}).get(CONF_TX_KEY, ""),
            ),
            errors=errors,
            description_placeholders={
                "name": self._name or self._address or "",
                "address": self._address or "",
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a meter by Bluetooth MAC address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = str(user_input[CONF_ADDRESS]).strip().upper()
            if not _MAC_RE.fullmatch(address):
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                try:
                    key = _parse_key(user_input.get(CONF_TX_KEY))
                except ValueError:
                    errors[CONF_TX_KEY] = "invalid_key"
                else:
                    await self.async_set_unique_id(address)
                    self._abort_if_unique_id_configured()
                    return self._create_entry(
                        address,
                        user_input[CONF_KIND],
                        key,
                        f"Yunmu {address}",
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(
                kind_default=(user_input or {}).get(CONF_KIND, KIND_POWER),
                key_default=(user_input or {}).get(CONF_TX_KEY, ""),
            ),
            errors=errors,
        )

    def _create_entry(
        self, address: str, kind: str, key: int | None, title: str
    ) -> ConfigFlowResult:
        data: dict[str, Any] = {CONF_ADDRESS: address, CONF_KIND: kind}
        if key is not None:
            data[CONF_TX_KEY] = key
        return self.async_create_entry(title=title, data=data)

    @staticmethod
    def async_get_options_flow(config_entry: Any) -> YunmuMeterOptionsFlow:
        """Return the options form."""
        return YunmuMeterOptionsFlow()


class YunmuMeterOptionsFlow(OptionsFlowWithReload):
    """Change the polling interval; reloads the entry automatically."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )
        current = self.config_entry.options.get(
            CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_POLL_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_POLL_INTERVAL, max=MAX_POLL_INTERVAL),
                    )
                }
            ),
        )
