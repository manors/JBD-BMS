"""Binary sensor platform for JBD BMS."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import JbdBmsCoordinator
from .entity import JbdBmsEntity


@dataclass(frozen=True, kw_only=True)
class JbdBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a JBD BMS binary sensor."""

    is_on_fn: Callable[[dict[str, Any]], bool | None]


BINARY_SENSORS: tuple[JbdBinarySensorDescription, ...] = (
    JbdBinarySensorDescription(
        key="alarm_active",
        name="Protection Alarm",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda d: bool(d.get("protection")),
    ),
    JbdBinarySensorDescription(
        key="balancing_active",
        name="Balancing",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:scale-balance",
        is_on_fn=lambda d: bool(d.get("balancing")),
    ),
    JbdBinarySensorDescription(
        key="chg_mos_state",
        name="Charge MOS State",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda d: d.get("chg_mos"),
    ),
    JbdBinarySensorDescription(
        key="dsg_mos_state",
        name="Discharge MOS State",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda d: d.get("dsg_mos"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up JBD BMS binary sensors."""
    coordinator: JbdBmsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(JbdBinarySensor(coordinator, desc) for desc in BINARY_SENSORS)


class JbdBinarySensor(JbdBmsEntity, BinarySensorEntity):
    """JBD BMS binary sensor entity."""

    entity_description: JbdBinarySensorDescription

    def __init__(self, coordinator: JbdBmsCoordinator, description: JbdBinarySensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.is_on_fn(self.coordinator.data or {})
