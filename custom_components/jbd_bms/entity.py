"""Base entity for JBD BMS."""
from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import JbdBmsCoordinator


class JbdBmsEntity(CoordinatorEntity[JbdBmsCoordinator]):
    """Base class for JBD BMS entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: JbdBmsCoordinator, unique_suffix: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.mac}_{unique_suffix}"

    @property
    def device_info(self) -> DeviceInfo:
        data = self.coordinator.data or {}
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.mac)},
            connections={(CONNECTION_BLUETOOTH, self.coordinator.mac)},
            name=f"JBD BMS ({self.coordinator.mac})",
            manufacturer="JBD (Jiabaida)",
            model=data.get("ver_str") or data.get("hw_version") or "JBD Smart BMS",
            hw_version=data.get("hw_version"),
            sw_version=data.get("sw_ver"),
            serial_number=data.get("sn"),
        )
