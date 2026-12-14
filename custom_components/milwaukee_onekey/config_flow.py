"""Config flow for Milwaukee ONE-KEY BLE tracking tags."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback

from .const import (
    CONF_OWNER_KEY,
    CONF_PRESENCE_TIMEOUT,
    DEFAULT_PRESENCE_TIMEOUT,
    DOMAIN,
    MAX_PRESENCE_TIMEOUT,
    MIN_PRESENCE_TIMEOUT,
)
from .protocol import decode_onekey_advertisement, parse_owner_key_hex

DEFAULT_TAG_TITLE = "Milwaukee ONE-KEY Tag"


def _is_verified_onekey_tag(
    info: BluetoothServiceInfoBleak, *, allow_proximity: bool = False
) -> bool:
    """Require the verified 01 00 tag product header (or 0x0165 proximity frame in manual picker)."""
    decoded = decode_onekey_advertisement(info.manufacturer_data, info.service_uuids)
    if decoded is None:
        return False
    allowed = ("unactivated", "telemetry", "proximity") if allow_proximity else ("unactivated", "telemetry")
    return decoded.frame_type in allowed


def _default_title_from_info(info: BluetoothServiceInfoBleak) -> str:
    decoded = decode_onekey_advertisement(info.manufacturer_data, info.service_uuids)
    if decoded and decoded.tag_id_hex:
        return f"{DEFAULT_TAG_TITLE} {decoded.tag_id_hex[-4:].upper()}"
    return DEFAULT_TAG_TITLE


class MilwaukeeOneKeyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Milwaukee ONE-KEY BLE."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MilwaukeeOneKeyOptionsFlow(config_entry)

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle automatic Bluetooth discovery."""
        if not _is_verified_onekey_tag(discovery_info):
            return self.async_abort(reason="not_supported")

        address = discovery_info.address.upper()
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {
            "name": _default_title_from_info(discovery_info)
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm Bluetooth discovery and optionally customize the tag name."""
        assert self._discovery_info is not None
        address = self._discovery_info.address.upper()
        default_name = _default_title_from_info(self._discovery_info)
        decoded = decode_onekey_advertisement(
            self._discovery_info.manufacturer_data, self._discovery_info.service_uuids
        )

        if user_input is not None:
            title = str(user_input.get(CONF_NAME, "")).strip() or default_name
            return self.async_create_entry(
                title=title,
                data={
                    CONF_ADDRESS: address,
                    "tag_id_hex": decoded.tag_id_hex if decoded else None,
                },
            )

        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema(
                {vol.Optional(CONF_NAME, default=default_name): str}
            ),
            description_placeholders={"name": default_name},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup by selecting a discovered ONE-KEY tag."""
        if user_input is not None:
            address = str(user_input[CONF_ADDRESS]).upper()
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()

            info = self._discovered_devices[address]
            decoded = decode_onekey_advertisement(
                info.manufacturer_data, info.service_uuids
            )
            default_name = _default_title_from_info(info)
            title = str(user_input.get(CONF_NAME, "")).strip() or default_name
            return self.async_create_entry(
                title=title,
                data={
                    CONF_ADDRESS: address,
                    "tag_id_hex": decoded.tag_id_hex if decoded else None,
                },
            )

        current_ids = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=False):
            addr = info.address.upper()
            if addr in current_ids or addr in self._discovered_devices:
                continue
            if _is_verified_onekey_tag(info, allow_proximity=True):
                self._discovered_devices[addr] = info

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        choices = {
            addr: f"{_default_title_from_info(info)} ({info.rssi} dBm)"
            for addr, info in self._discovered_devices.items()
        }
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(choices),
                    vol.Optional(CONF_NAME, default=""): str,
                }
            ),
        )


class MilwaukeeOneKeyOptionsFlow(OptionsFlow):
    """Options flow for Milwaukee ONE-KEY BLE."""

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_key = str(user_input.get(CONF_OWNER_KEY, "")).strip()
            if raw_key:
                try:
                    parse_owner_key_hex(raw_key)
                except ValueError:
                    errors[CONF_OWNER_KEY] = "invalid_owner_key"
            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_PRESENCE_TIMEOUT: int(user_input[CONF_PRESENCE_TIMEOUT]),
                        CONF_OWNER_KEY: raw_key,
                    },
                )

        cur_timeout = int(
            self._entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)
        )
        cur_key = str(self._entry.options.get(CONF_OWNER_KEY, ""))
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PRESENCE_TIMEOUT, default=cur_timeout): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_PRESENCE_TIMEOUT, max=MAX_PRESENCE_TIMEOUT),
                    ),
                    vol.Optional(
                        CONF_OWNER_KEY,
                        description={"suggested_value": cur_key},
                    ): str,
                }
            ),
            errors=errors,
        )
