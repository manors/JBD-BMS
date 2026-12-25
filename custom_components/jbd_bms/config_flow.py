"""Config flow and options flow for JBD BMS."""
from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .ble_client import JbdBleAuthError, JbdBleConnectionError, JbdBmsBleClient
from .const import (
    CONF_APPKEY,
    CONF_CONNECTION_MODE,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONN_MODE_AUTO,
    CONN_MODE_PERSISTENT,
    CONN_MODE_SHORT,
    DEFAULT_APPKEY,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_PASSWORD,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def _is_jbd_service_info(info: BluetoothServiceInfoBleak) -> bool:
    name = (info.name or "").lower()
    if "xiaoxiang" in name or name.startswith("bms-"):
        return True
    return any("0000ff00" in u.lower() for u in (info.service_uuids or []))


def _common_options_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_SCAN_INTERVAL, default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ): NumberSelector(
                NumberSelectorConfig(min=1, max=3600, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="s")
            ),
            vol.Required(
                CONF_CONNECTION_MODE, default=defaults.get(CONF_CONNECTION_MODE, DEFAULT_CONNECTION_MODE)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[CONN_MODE_AUTO, CONN_MODE_PERSISTENT, CONN_MODE_SHORT],
                    mode=SelectSelectorMode.DROPDOWN,
                    translation_key=CONF_CONNECTION_MODE,
                )
            ),
            vol.Optional(
                CONF_APPKEY, default=defaults.get(CONF_APPKEY, DEFAULT_APPKEY)
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Optional(
                CONF_PASSWORD, default=defaults.get(CONF_PASSWORD, DEFAULT_PASSWORD)
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        }
    )


class JbdBmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for JBD BMS."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return JbdBmsOptionsFlow()

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        """Handle Bluetooth discovery via HA / ESPHome Bluetooth Proxy."""
        mac = discovery_info.address.upper()
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {
            "name": discovery_info.name or f"JBD BMS ({mac})",
            "mac": mac,
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._discovery_info is not None
        mac = self._discovery_info.address.upper()
        name = self._discovery_info.name or f"JBD BMS ({mac})"
        errors: dict[str, str] = {}

        if user_input is not None:
            err = await self._test_connection(mac, user_input)
            if err:
                errors["base"] = err
            else:
                return self.async_create_entry(title=name, data={CONF_MAC: mac, **user_input})

        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": name, "mac": mac},
            data_schema=_common_options_schema({}),
            errors=errors,
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        discovered: dict[str, str] = {}
        for info in async_discovered_service_info(self.hass, connectable=True):
            mac = info.address.upper()
            if _is_jbd_service_info(info) and mac not in {
                e.unique_id for e in self._async_current_entries() if e.unique_id
            }:
                discovered[mac] = f"{info.name or 'JBD BMS'} ({mac})"

        if user_input is not None:
            mac = user_input[CONF_MAC].strip().upper()
            if not _MAC_RE.match(mac):
                errors[CONF_MAC] = "invalid_mac"
            else:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured()
                err = await self._test_connection(mac, user_input)
                if err:
                    errors["base"] = err
                else:
                    title = discovered.get(mac, f"JBD BMS ({mac})")
                    return self.async_create_entry(title=title, data={**user_input, CONF_MAC: mac})

        mac_selector = (
            SelectSelector(
                SelectSelectorConfig(
                    options=[{"value": m, "label": lbl} for m, lbl in discovered.items()],
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
            if discovered
            else TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
        )

        schema = vol.Schema({vol.Required(CONF_MAC): mac_selector}).extend(_common_options_schema({}).schema)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def _test_connection(self, mac: str, user_input: dict[str, Any]) -> str | None:
        client = JbdBmsBleClient(
            hass=self.hass,
            mac=mac,
            appkey=user_input.get(CONF_APPKEY, DEFAULT_APPKEY),
            password=user_input.get(CONF_PASSWORD, DEFAULT_PASSWORD),
            persistent=False,
        )
        try:
            await client.async_read_all(read_sn=False)
        except JbdBleAuthError:
            return "invalid_auth"
        except JbdBleConnectionError:
            return "cannot_connect"
        return None


class JbdBmsOptionsFlow(OptionsFlow):
    """Handle options changes in HA UI."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_common_options_schema(current))
