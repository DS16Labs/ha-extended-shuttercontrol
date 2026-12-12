"""Sensoren: Status, letzter Lauf, naechstes Schliessen und Oeffnen, Pause und Fahrten je Rollladen."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ShutterConfigEntry
from . import const as k
from .central import CentralController
from .controller import ShutterController
from .entity import ShutterEntity

PARALLEL_UPDATES = 0

# Werte des Attributs "trigger" (in den Uebersetzungen beschriftet)
TRIGGERS = [
    "fixed_time", "time_helper", "schedule", "schedule_end", "sunset", "elevation", "sunrise", "latest",
]


def _status_attrs(c: ShutterController) -> dict[str, Any]:
    return {
        "last_phase": c.last_phase,
        "last_reason": c.last_reason,
        "last_result": c.last_result,
        "night_active": c.night_active,
        "vacation_mode": c.vacation_mode(),
        "paused": c.paused,
        "pause_until": c.effective_pause_until,
        "manual_override": c.manual_overrides(),
        "storm_active": c.storm_active,
        "lockout_waiting": c.lockout_waiting,
        "unavailable_contacts": c.unavailable_contacts(),
        "test_mode": c.test_mode,
        "covers": c.covers(),
        "window_sensors": c.windows(),
    }


def _next_attrs(phase: str) -> Callable[[ShutterController], dict[str, Any]]:
    def attrs(c: ShutterController) -> dict[str, Any]:
        event = c.next_events[phase] if c.automation_on else None
        day_type = None
        if event is not None and c.uses_daytypes:
            day_type = "free" if event.free else "workday"
        return {
            "trigger": event.reason if event else None,
            "day_type": day_type,
            "unpredictable_triggers": c.unpredictable[phase],
        }

    return attrs


@dataclass(frozen=True, kw_only=True)
class ShutterSensorDescription(SensorEntityDescription):
    """Beschreibung eines Sensors mit Wert- und Attributfunktion."""

    value_fn: Callable[[Any], str | datetime | None]
    attrs_fn: Callable[[Any], dict[str, Any]] | None = None


SENSORS: tuple[ShutterSensorDescription, ...] = (
    ShutterSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=k.STATUSES,
        value_fn=lambda c: c.display_status,
        attrs_fn=_status_attrs,
    ),
    ShutterSensorDescription(
        key="next_close",
        translation_key="next_close",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.next_time(k.PHASE_EVENING),
        attrs_fn=_next_attrs(k.PHASE_EVENING),
    ),
    ShutterSensorDescription(
        key="next_open",
        translation_key="next_open",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.next_time(k.PHASE_MORNING),
        attrs_fn=_next_attrs(k.PHASE_MORNING),
    ),
    ShutterSensorDescription(
        key="pause_until",
        translation_key="pause_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.effective_pause_until,
    ),
    ShutterSensorDescription(
        key="last_run",
        translation_key="last_run",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.last_run,
    ),
)


CENTRAL_SENSORS: tuple[ShutterSensorDescription, ...] = (
    ShutterSensorDescription(
        key="pause_until",
        translation_key="pause_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.pause_until if c.pause_active else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ShutterConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    controller = entry.runtime_data
    if isinstance(controller, CentralController):
        async_add_entities(ShutterSensor(controller, description) for description in CENTRAL_SENSORS)
        return
    entities: list[SensorEntity] = [ShutterSensor(controller, description) for description in SENSORS]
    entities.extend(MovesSensor(controller, cover_id) for cover_id in controller.covers())
    _remove_stale_move_sensors(hass, entry, controller.covers())
    async_add_entities(entities)


def _remove_stale_move_sensors(hass: HomeAssistant, entry: ShutterConfigEntry, covers: list[str]) -> None:
    """Fahrten-Sensoren von Rolllaeden entfernen, die nicht mehr zur Gruppe gehoeren."""
    registry = er.async_get(hass)
    prefix = f"{entry.entry_id}_moves_"
    keep = {f"{prefix}{cover}" for cover in covers}
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.domain == "sensor" and reg_entry.unique_id.startswith(prefix) and reg_entry.unique_id not in keep:
            registry.async_remove(reg_entry.entity_id)


class ShutterSensor(ShutterEntity, SensorEntity):
    """Sensor, der den Zustand des Controllers anzeigt."""

    entity_description: ShutterSensorDescription

    def __init__(self, controller: ShutterController, description: ShutterSensorDescription) -> None:
        super().__init__(controller, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | datetime | None:
        return self.entity_description.value_fn(self.controller)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.controller)


class MovesSensor(ShutterEntity, SensorEntity):
    """Anzahl der Fahrten, die die Integration bei einem Rollladen ausgeloest hat."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, controller: ShutterController, cover_id: str) -> None:
        super().__init__(controller, "moves")
        self.cover_id = cover_id
        self._attr_unique_id = f"{controller.entry.entry_id}_moves_{cover_id}"
        state = controller.hass.states.get(cover_id)
        self._attr_translation_placeholders = {"cover": state.name if state is not None else cover_id}

    @property
    def native_value(self) -> int:
        return self.controller.count_value(self.cover_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"cover": self.cover_id, **self.controller.count_attrs(self.cover_id)}
