"""Buttons: Rolllaeden einer Gruppe oder aller Gruppen sofort schliessen oder oeffnen."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ShutterConfigEntry
from .const import PHASE_EVENING, PHASE_MORNING
from .central import CentralController
from .controller import ShutterController
from .entity import ShutterEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ShutterButtonDescription(ButtonEntityDescription):
    """Beschreibung eines Buttons mit der ausgeloesten Phase."""

    phase: str


BUTTONS: tuple[ShutterButtonDescription, ...] = (
    ShutterButtonDescription(key="close_now", translation_key="close_now", phase=PHASE_EVENING),
    ShutterButtonDescription(key="open_now", translation_key="open_now", phase=PHASE_MORNING),
)


CENTRAL_BUTTONS: tuple[ShutterButtonDescription, ...] = (
    ShutterButtonDescription(key="close_all", translation_key="close_all", phase=PHASE_EVENING),
    ShutterButtonDescription(key="open_all", translation_key="open_all", phase=PHASE_MORNING),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ShutterConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    controller = entry.runtime_data
    descriptions = CENTRAL_BUTTONS if isinstance(controller, CentralController) else BUTTONS
    async_add_entities(RunButton(controller, description) for description in descriptions)


class RunButton(ShutterEntity, ButtonEntity):
    """Startet den Abend- oder Morgenlauf manuell."""

    entity_description: ShutterButtonDescription

    def __init__(self, controller: ShutterController | CentralController, description: ShutterButtonDescription) -> None:
        super().__init__(controller, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        if isinstance(self.controller, CentralController):
            self.controller.async_run_all(self.entity_description.phase)
        else:
            self.controller.async_run_now(self.entity_description.phase)
