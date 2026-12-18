"""Config flow for Milwaukee ONE-KEY Bluetooth tracking tags."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .card_setup import NOT_NOW, async_dashboard_choices, async_finish_card, pick_default
from .const import (
    CONF_MOTION_CHECK_MINUTES,
    CONF_OWNER_KEY,
    CONF_PRESENCE_TIMEOUT,
    DEFAULT_MOTION_CHECK_MINUTES,
    DEFAULT_PRESENCE_TIMEOUT,
    DOMAIN,
    MAX_MOTION_CHECK_MINUTES,
    MAX_PRESENCE_TIMEOUT,
    MIN_PRESENCE_TIMEOUT,
)
from .frontend import CARD_TYPE, async_register_card
from .protocol import decode_onekey_advertisement, parse_owner_key_hex

_LOGGER = logging.getLogger(__name__)

DEFAULT_TAG_TITLE = "ONE-KEY tag"
SEARCH_TIMEOUT_SECONDS = 90
BLUETOOTH_SETUP_URL = (
    "https://my.home-assistant.io/redirect/config_flow_start/?domain=bluetooth"
)
CONF_DASHBOARD = "dashboard"
# Settings form only, never saved: removes the saved owner key.
CONF_FORGET_OWNER_KEY = "forget_owner_key"


async def _async_load_card(hass: Any) -> None:
    """Make sure dashboards load the card. Never stops the setup dialog."""
    try:
        await async_register_card(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Could not load the card", exc_info=True)


def _is_verified_onekey_tag(
    info: BluetoothServiceInfoBleak, *, allow_proximity: bool = False
) -> bool:
    """Require the verified 01 00 tag header (or the 0x0165 proximity frame when searching)."""
    decoded = decode_onekey_advertisement(info.manufacturer_data, info.service_uuids)
    if decoded is None:
        return False
    allowed = (
        ("unactivated", "telemetry", "proximity")
        if allow_proximity
        else ("unactivated", "telemetry")
    )
    return decoded.frame_type in allowed


def _default_title_from_info(info: BluetoothServiceInfoBleak) -> str:
    """Suggest a short friendly name such as 'ONE-KEY tag 4F2A'."""
    decoded = decode_onekey_advertisement(info.manufacturer_data, info.service_uuids)
    if decoded and decoded.tag_id_hex:
        return f"{DEFAULT_TAG_TITLE} {decoded.tag_id_hex[-4:].upper()}"
    return f"{DEFAULT_TAG_TITLE} {info.address.replace(':', '')[-4:].upper()}"


def _heard_ago(info: BluetoothServiceInfoBleak) -> str:
    """Plain words for how long ago a tag was heard."""
    age = max(0, int(bluetooth.MONOTONIC_TIME() - info.time))
    if age < 10:
        return "heard just now"
    if age < 60:
        return f"heard {age} seconds ago"
    minutes = age // 60
    return f"heard {minutes} minute{'s' if minutes != 1 else ''} ago"


def _settings_schema(timeout: int, check_minutes: int, key_saved: bool) -> vol.Schema:
    """The settings form. The saved owner key is never sent to the browser.

    The key field always starts empty, with no default or suggested value.
    Empty keeps the saved key. Forget shows only when a key is saved.
    """
    fields: dict[Any, Any] = {
        vol.Required(CONF_PRESENCE_TIMEOUT, default=timeout): NumberSelector(
            NumberSelectorConfig(
                min=MIN_PRESENCE_TIMEOUT,
                max=MAX_PRESENCE_TIMEOUT,
                step=1,
                unit_of_measurement="seconds",
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Optional(CONF_OWNER_KEY): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
        ),
    }
    if key_saved:
        fields[vol.Optional(CONF_FORGET_OWNER_KEY, default=False)] = BooleanSelector()
    fields[vol.Required(CONF_MOTION_CHECK_MINUTES, default=check_minutes)] = NumberSelector(
        NumberSelectorConfig(
            min=0,
            max=MAX_MOTION_CHECK_MINUTES,
            step=1,
            unit_of_measurement="minutes",
            mode=NumberSelectorMode.BOX,
        )
    )
    return vol.Schema(fields)


def _saved_owner_key(entry: ConfigEntry) -> str:
    """The saved key, looked up the same way the coordinator does."""
    return str(
        entry.options.get(CONF_OWNER_KEY, entry.data.get(CONF_OWNER_KEY, ""))
    ).strip()


def _validate_settings(
    user_input: dict[str, Any], saved_key: str
) -> tuple[dict[str, Any], dict[str, str]]:
    """Turn the form into options. The forget switch itself is never saved.

    Forget removes the key and ignores the key field. Otherwise a new key
    replaces the saved one, and an empty or missing field keeps it.
    """
    errors: dict[str, str] = {}
    raw_key = str(user_input.get(CONF_OWNER_KEY) or "").strip()
    if user_input.get(CONF_FORGET_OWNER_KEY):
        owner_key = ""
    elif raw_key:
        owner_key = raw_key
        try:
            parse_owner_key_hex(raw_key)
        except ValueError:
            errors[CONF_OWNER_KEY] = "invalid_owner_key"
    else:
        owner_key = saved_key
    timeout = int(user_input.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT))
    timeout = max(MIN_PRESENCE_TIMEOUT, min(MAX_PRESENCE_TIMEOUT, timeout))
    minutes = int(user_input.get(CONF_MOTION_CHECK_MINUTES, DEFAULT_MOTION_CHECK_MINUTES))
    minutes = max(0, min(MAX_MOTION_CHECK_MINUTES, minutes))
    return {
        CONF_PRESENCE_TIMEOUT: timeout,
        CONF_OWNER_KEY: owner_key,
        CONF_MOTION_CHECK_MINUTES: minutes,
    }, errors


def _form_schema(entry: ConfigEntry) -> vol.Schema:
    minutes = entry.options.get(CONF_MOTION_CHECK_MINUTES)
    return _settings_schema(
        int(entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)),
        DEFAULT_MOTION_CHECK_MINUTES if minutes is None else int(minutes),
        bool(_saved_owner_key(entry)),
    )


class MilwaukeeOneKeyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Milwaukee ONE-KEY tags."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}
        self._search_task: asyncio.Task[BluetoothServiceInfoBleak | None] | None = None
        # Dashboards offered for the card, and the one picked.
        self._card_choices: list[tuple[str, str]] | None = None
        self._card_dashboard: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MilwaukeeOneKeyOptionsFlow()

    # Discovery -------------------------------------------------------------

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle automatic Bluetooth discovery."""
        # A tag found at boot starts here before any entry exists, so load the card now.
        await _async_load_card(self.hass)
        if not _is_verified_onekey_tag(discovery_info):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {
            "name": _default_title_from_info(discovery_info)
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One confirm, no fields. The name can be changed later like any device."""
        assert self._discovery_info is not None
        name = _default_title_from_info(self._discovery_info)
        if user_input is not None:
            if self._card_choices is None:
                try:
                    self._card_choices = await async_dashboard_choices(self.hass)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Could not list dashboards for the card", exc_info=True)
                    self._card_choices = []
                if self._card_choices:
                    return await self.async_step_add_card()
            return self._create_entry(self._discovery_info)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": name},
        )

    async def async_step_add_card(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Last, optional step: put the card on a dashboard."""
        assert self._discovery_info is not None and self._card_choices
        if user_input is not None:
            self._card_dashboard = user_input[CONF_DASHBOARD]
            return self._create_entry(self._discovery_info)
        options = [
            SelectOptionDict(value=key, label=title) for key, title in self._card_choices
        ]
        options.append(SelectOptionDict(value=NOT_NOW, label="Not now"))
        return self.async_show_form(
            step_id="add_card",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DASHBOARD, default=pick_default(self._card_choices)
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.LIST,
                            translation_key="add_card",
                        )
                    )
                }
            ),
            last_step=True,
            description_placeholders={
                "name": _default_title_from_info(self._discovery_info)
            },
        )

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """The entry is set up and its device exists: add the card if asked. Never fails setup."""
        try:
            return await async_finish_card(
                self.hass, result, self._card_dashboard, CARD_TYPE
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not add the card", exc_info=True)
            return result

    @callback
    def _create_entry(self, info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        decoded = decode_onekey_advertisement(info.manufacturer_data, info.service_uuids)
        name = _default_title_from_info(info)
        return self.async_create_entry(
            title=name,
            data={
                CONF_ADDRESS: info.address.upper(),
                "tag_id_hex": decoded.tag_id_hex if decoded else None,
            },
            description="ready",
            description_placeholders={"name": name},
        )

    # Manual add ------------------------------------------------------------

    @callback
    def _collect_heard_tags(self) -> None:
        current_ids = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=False):
            addr = info.address.upper()
            if addr in current_ids or addr in self._discovered_devices:
                continue
            if _is_verified_onekey_tag(info, allow_proximity=True):
                self._discovered_devices[addr] = info

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a tag from the Add integration dialog."""
        if user_input is None:
            await _async_load_card(self.hass)
        if bluetooth.async_scanner_count(self.hass, connectable=False) == 0:
            return self.async_abort(
                reason="no_bluetooth",
                description_placeholders={"url": BLUETOOTH_SETUP_URL},
            )
        self._collect_heard_tags()
        if not self._discovered_devices:
            return await self.async_step_searching()
        return await self.async_step_pick()

    async def async_step_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Go straight to confirm for one tag, show a picker for several."""
        if user_input is not None:
            address = str(user_input[CONF_ADDRESS]).upper()
            return await self._async_use(self._discovered_devices[address])
        if len(self._discovered_devices) == 1:
            return await self._async_use(next(iter(self._discovered_devices.values())))
        options = [
            SelectOptionDict(
                value=addr,
                label=f"{_default_title_from_info(info)}, {_heard_ago(info)}",
            )
            for addr, info in sorted(
                self._discovered_devices.items(), key=lambda kv: -kv[1].rssi
            )
        ]
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): SelectSelector(
                        SelectSelectorConfig(
                            options=options, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
        )

    async def _async_use(self, info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(info.address.upper(), raise_on_progress=False)
        self._abort_if_unique_id_configured()
        self._discovery_info = info
        self.context["title_placeholders"] = {"name": _default_title_from_info(info)}
        return await self.async_step_bluetooth_confirm()

    async def _async_wait_for_tag(self) -> BluetoothServiceInfoBleak | None:
        current_ids = self._async_current_ids(include_ignore=False)

        def _matches(info: BluetoothServiceInfoBleak) -> bool:
            return info.address.upper() not in current_ids and _is_verified_onekey_tag(
                info, allow_proximity=True
            )

        try:
            return await bluetooth.async_process_advertisements(
                self.hass,
                _matches,
                BluetoothCallbackMatcher(connectable=False),
                BluetoothScanningMode.PASSIVE,
                SEARCH_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            return None

    async def async_step_searching(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Listen for up to 90 seconds.

        The tag beacons every 3 s, but adapters and proxies miss most packets,
        so a tag can go unheard for a minute while it sits nearby.
        """
        if self._search_task is None:
            self._search_task = self.hass.async_create_task(
                self._async_wait_for_tag(), eager_start=False
            )
        if not self._search_task.done():
            return self.async_show_progress(
                step_id="searching",
                progress_action="searching",
                progress_task=self._search_task,
                description_placeholders={"seconds": str(SEARCH_TIMEOUT_SECONDS)},
            )
        info = self._search_task.result()
        if info is None:
            return self.async_show_progress_done(next_step_id="nothing_heard")
        self._discovered_devices[info.address.upper()] = info
        self._collect_heard_tags()
        return self.async_show_progress_done(next_step_id="pick")

    async def async_step_nothing_heard(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_abort(reason="no_devices_found")

    # Reconfigure -----------------------------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the away time and owner key from the device's menu."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _validate_settings(user_input, _saved_owner_key(entry))
            if not errors:
                # The entry's update listener applies new options in place, so
                # no reload here (a reload would also drop a Find it in progress).
                self.hass.config_entries.async_update_entry(
                    entry, options={**entry.options, **options}
                )
                return self.async_abort(reason="reconfigure_successful")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_form_schema(entry),
            errors=errors,
            description_placeholders={"name": entry.title},
        )


class MilwaukeeOneKeyOptionsFlow(OptionsFlow):
    """Options for Milwaukee ONE-KEY tags."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self.config_entry
        if user_input is not None:
            options, errors = _validate_settings(user_input, _saved_owner_key(entry))
            if not errors:
                return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="init",
            data_schema=_form_schema(entry),
            errors=errors,
            description_placeholders={"name": entry.title},
        )
