"""DataUpdateCoordinator for JBD BMS."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ble_client import JbdBleError, JbdBmsBleClient
from .const import (
    CONF_APPKEY,
    CONF_CONNECTION_MODE,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONN_MODE_AUTO,
    CONN_MODE_PERSISTENT,
    DEFAULT_APPKEY,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_PASSWORD,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    PERSISTENT_THRESHOLD_SECONDS,
)

_LOGGER = logging.getLogger(__name__)
MAX_CONSECUTIVE_FAILURES = 3


def resolve_persistent_mode(connection_mode: str, scan_interval: int) -> bool:
    if connection_mode == CONN_MODE_PERSISTENT:
        return True
    if connection_mode == CONN_MODE_AUTO:
        return scan_interval < PERSISTENT_THRESHOLD_SECONDS
    return False


class JbdBmsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator managing polling and BLE connection lifecycle for a JBD BMS."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        cfg = {**entry.data, **entry.options}
        self.mac: str = cfg[CONF_MAC].upper()
        scan_interval = int(cfg.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        conn_mode = cfg.get(CONF_CONNECTION_MODE, DEFAULT_CONNECTION_MODE)
        persistent = resolve_persistent_mode(conn_mode, scan_interval)

        self.client = JbdBmsBleClient(
            hass=hass,
            mac=self.mac,
            appkey=cfg.get(CONF_APPKEY, DEFAULT_APPKEY),
            password=cfg.get(CONF_PASSWORD, DEFAULT_PASSWORD),
            persistent=persistent,
        )
        self._sn_queried = False
        self._cached_sn: str | None = None
        self._consecutive_failures = 0

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.mac}",
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.async_read_all(read_sn=not self._sn_queried)
            self._consecutive_failures = 0
            if not self._sn_queried:
                self._sn_queried = True
                if data.get("sn"):
                    self._cached_sn = data["sn"]
            if data.get("sn") is None and self._cached_sn is not None:
                data["sn"] = self._cached_sn
            return data
        except JbdBleError as err:
            self._consecutive_failures += 1
            if self.data is not None and self._consecutive_failures < MAX_CONSECUTIVE_FAILURES:
                _LOGGER.warning(
                    "Transient JBD BMS update failure (%d/%d) for %s: %s; keeping last state",
                    self._consecutive_failures,
                    MAX_CONSECUTIVE_FAILURES,
                    self.mac,
                    err,
                )
                return self.data
            raise UpdateFailed(str(err)) from err

    async def async_set_mos(self, chg_on: bool, dsg_on: bool) -> None:
        await self.client.async_set_mos(chg_on=chg_on, dsg_on=dsg_on)
        await self.async_request_refresh()

    async def async_shutdown(self) -> None:
        await self.client.async_disconnect()
        await super().async_shutdown()
