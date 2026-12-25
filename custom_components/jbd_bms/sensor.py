"""Sensor platform for JBD BMS."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import JbdBmsCoordinator
from .entity import JbdBmsEntity
from .protocol import PROTECT_STAT_NAMES


@dataclass(frozen=True, kw_only=True)
class JbdSensorDescription(SensorEntityDescription):
    """Describes a JBD BMS sensor."""

    value_fn: Callable[[dict[str, Any]], Any]


CORE_SENSORS: tuple[JbdSensorDescription, ...] = (
    JbdSensorDescription(
        key="total_voltage",
        name="Total Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda d: d.get("total_v"),
    ),
    JbdSensorDescription(
        key="current",
        name="Current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda d: d.get("current"),
    ),
    JbdSensorDescription(
        key="power",
        name="Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda d: d.get("power_w"),
    ),
    JbdSensorDescription(
        key="soc",
        name="State of Charge",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("rsoc"),
    ),
    JbdSensorDescription(
        key="remaining_capacity",
        name="Remaining Capacity",
        native_unit_of_measurement="Ah",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:battery-charging",
        value_fn=lambda d: d.get("rem_cap"),
    ),
    JbdSensorDescription(
        key="nominal_capacity",
        name="Nominal Capacity",
        native_unit_of_measurement="Ah",
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        icon="mdi:battery",
        value_fn=lambda d: d.get("nom_cap"),
    ),
    JbdSensorDescription(
        key="cycles",
        name="Cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:counter",
        value_fn=lambda d: d.get("cycles"),
    ),
    JbdSensorDescription(
        key="cell_min_voltage",
        name="Min Cell Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value_fn=lambda d: d.get("cell_min_v"),
    ),
    JbdSensorDescription(
        key="cell_max_voltage",
        name="Max Cell Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value_fn=lambda d: d.get("cell_max_v"),
    ),
    JbdSensorDescription(
        key="cell_delta_mv",
        name="Cell Voltage Delta",
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("cell_delta_mv"),
    ),
    JbdSensorDescription(
        key="balancing_cells",
        name="Balancing Cells",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:scale-balance",
        value_fn=lambda d: ", ".join(f"C{c}" for c in d.get("balancing", [])) or "None",
    ),
    JbdSensorDescription(
        key="protection_status",
        name="Protection Status",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:shield-alert",
        value_fn=lambda d: ", ".join(d.get("protection", [])) or "Normal",
    ),
    JbdSensorDescription(
        key="ble_rssi",
        name="BLE RSSI",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.get("rssi"),
    ),
    JbdSensorDescription(
        key="hardware_version",
        name="Hardware Version",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chip",
        value_fn=lambda d: d.get("hw_version"),
    ),
    JbdSensorDescription(
        key="serial_number",
        name="Serial Number",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:identifier",
        value_fn=lambda d: d.get("sn"),
    ),
)

_PROTECT_STAT_LABELS = {
    "sc_count": "Short Circuit Count",
    "chg_oc_count": "Charge Overcurrent Count",
    "dsg_oc_count": "Discharge Overcurrent Count",
    "cell_ov_count": "Cell Overvoltage Count",
    "cell_uv_count": "Cell Undervoltage Count",
    "chg_ot_count": "Charge Overtemp Count",
    "chg_ut_count": "Charge Undertemp Count",
    "dsg_ot_count": "Discharge Overtemp Count",
    "dsg_ut_count": "Discharge Undertemp Count",
    "pack_ov_count": "Pack Overvoltage Count",
    "pack_uv_count": "Pack Undervoltage Count",
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up JBD BMS sensor entities."""
    coordinator: JbdBmsCoordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data or {}

    entities: list[SensorEntity] = [JbdCoreSensor(coordinator, desc) for desc in CORE_SENSORS]

    for idx in range(len(data.get("cells", []))):
        entities.append(JbdCellVoltageSensor(coordinator, idx))

    for idx in range(len(data.get("temps", []))):
        entities.append(JbdTempSensor(coordinator, idx))

    if data.get("humidity") is not None:
        entities.append(
            JbdCoreSensor(
                coordinator,
                JbdSensorDescription(
                    key="humidity",
                    name="Humidity",
                    native_unit_of_measurement=PERCENTAGE,
                    device_class=SensorDeviceClass.HUMIDITY,
                    state_class=SensorStateClass.MEASUREMENT,
                    value_fn=lambda d: d.get("humidity"),
                ),
            )
        )

    for stat_key in PROTECT_STAT_NAMES:
        entities.append(JbdProtectStatSensor(coordinator, stat_key))

    async_add_entities(entities)


class JbdCoreSensor(JbdBmsEntity, SensorEntity):
    """Static JBD BMS sensor."""

    entity_description: JbdSensorDescription

    def __init__(self, coordinator: JbdBmsCoordinator, description: JbdSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})


class JbdCellVoltageSensor(JbdBmsEntity, SensorEntity):
    """Per-cell voltage sensor (0x04)."""

    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator: JbdBmsCoordinator, index: int) -> None:
        super().__init__(coordinator, f"cell_{index + 1}_voltage")
        self._index = index
        self._attr_name = f"Cell {index + 1} Voltage"

    @property
    def native_value(self) -> float | None:
        cells = (self.coordinator.data or {}).get("cells", [])
        return cells[self._index] if self._index < len(cells) else None


class JbdTempSensor(JbdBmsEntity, SensorEntity):
    """Per-NTC temperature sensor (0x03)."""

    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: JbdBmsCoordinator, index: int) -> None:
        super().__init__(coordinator, f"ntc_{index + 1}_temp")
        self._index = index
        self._attr_name = f"NTC {index + 1} Temperature"

    @property
    def native_value(self) -> float | None:
        temps = (self.coordinator.data or {}).get("temps", [])
        return temps[self._index] if self._index < len(temps) else None


class JbdProtectStatSensor(JbdBmsEntity, SensorEntity):
    """Protection statistics counter sensor (0xAA)."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:counter"

    def __init__(self, coordinator: JbdBmsCoordinator, stat_key: str) -> None:
        super().__init__(coordinator, f"stat_{stat_key}")
        self._stat_key = stat_key
        self._attr_name = _PROTECT_STAT_LABELS.get(stat_key, stat_key)

    @property
    def native_value(self) -> int | None:
        stats = (self.coordinator.data or {}).get("protect_stats", {})
        return stats.get(self._stat_key)
