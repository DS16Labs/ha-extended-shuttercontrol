"""Schalter: Automatik, Urlaubsmodus, Aussperrsicherung, Testmodus und die Schalter der Zentrale."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ShutterConfigEntry
from .central import CentralController
from .controller import ShutterController
from .entity import ShutterEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ShutterSwitchDescription(SwitchEntityDescription):
    """Beschreibung eines Schalters mit Lese- und Schreibfunktion."""

    default: bool
    value_fn: Callable[[Any], bool]
    set_fn: Callable[[Any, bool], None]


SWITCHES: tuple[ShutterSwitchDescription, ...] = (
    ShutterSwitchDescription(
        key="enabled",
        translation_key="enabled",
        default=True,
        value_fn=lambda c: c.enabled,
        set_fn=lambda c, v: c.async_set_enabled(v),
    ),
    ShutterSwitchDescription(
        key="vacation",
        translation_key="vacation",
        default=False,
        value_fn=lambda c: c.vacation,
        set_fn=lambda c, v: c.async_set_vacation(v),
    ),
    ShutterSwitchDescription(
        key="lockout",
        translation_key="lockout",
        default=True,
        value_fn=lambda c: c.lockout,
        set_fn=lambda c, v: c.async_set_lockout(v),
    ),
    ShutterSwitchDescription(
        key="test_mode",
        translation_key="test_mode",
        entity_category=EntityCategory.CONFIG,
        default=False,
        value_fn=lambda c: c.test_mode,
        set_fn=lambda c, v: c.async_set_test_mode(v),
    ),
)


CENTRAL_SWITCHES: tuple[ShutterSwitchDescription, ...] = (
    ShutterSwitchDescription(
        key="all_enabled",
        translation_key="all_enabled",
        default=True,
        value_fn=lambda c: c.enabled,
        set_fn=lambda c, v: c.async_set_enabled(v),
    ),
    ShutterSwitchDescription(
        key="all_vacation",
        translation_key="all_vacation",
        default=False,
        value_fn=lambda c: c.vacation,
        set_fn=lambda c, v: c.async_set_vacation(v),
    ),
    ShutterSwitchDescription(
        key="all_pause",
        translation_key="all_pause",
        default=False,
        value_fn=lambda c: c.pause_switch,
        set_fn=lambda c, v: c.async_set_pause(v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ShutterConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    controller = entry.runtime_data
    descriptions = CENTRAL_SWITCHES if isinstance(controller, CentralController) else SWITCHES
    async_add_entities(ShutterSwitch(controller, description) for description in descriptions)


class ShutterSwitch(ShutterEntity, SwitchEntity, RestoreEntity):
    """Schalter, dessen Zustand einen Neustart uebersteht."""

    entity_description: ShutterSwitchDescription

    def __init__(self, controller: ShutterController | CentralController, description: ShutterSwitchDescription) -> None:
        super().__init__(controller, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        return self.entity_description.value_fn(self.controller)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        value = last.state == STATE_ON if last is not None else self.entity_description.default
        self.entity_description.set_fn(self.controller, value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.entity_description.set_fn(self.controller, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.entity_description.set_fn(self.controller, False)
