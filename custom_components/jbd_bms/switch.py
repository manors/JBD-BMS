"""Switch platform for JBD BMS independent Charge/Discharge MOS control (0xE1)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import JbdBmsCoordinator
from .entity import JbdBmsEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up JBD BMS MOS switches."""
    coordinator: JbdBmsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            JbdMosSwitch(coordinator, "chg_mos", "Charge MOS", "mdi:battery-charging"),
            JbdMosSwitch(coordinator, "dsg_mos", "Discharge MOS", "mdi:battery-arrow-down"),
        ]
    )


class JbdMosSwitch(JbdBmsEntity, SwitchEntity):
    """Switch entity controlling Charge or Discharge MOS independently."""

    def __init__(self, coordinator: JbdBmsCoordinator, field: str, name: str, icon: str) -> None:
        super().__init__(coordinator, f"switch_{field}")
        self._field = field
        self._attr_name = name
        self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        return (self.coordinator.data or {}).get(self._field)

    async def _set_target(self, target_on: bool) -> None:
        data = self.coordinator.data or {}
        chg_on = target_on if self._field == "chg_mos" else bool(data.get("chg_mos", True))
        dsg_on = target_on if self._field == "dsg_mos" else bool(data.get("dsg_mos", True))
        await self.coordinator.async_set_mos(chg_on=chg_on, dsg_on=dsg_on)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_target(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_target(False)
