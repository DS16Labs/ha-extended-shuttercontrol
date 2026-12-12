"""Extended ShutterControl: zentrale Abend- und Morgensteuerung fuer Rolllaeden."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .central import CentralController
from .const import DATA_CENTRAL, DOMAIN
from .controller import STORE_VERSION, ShutterController, contact_issue_id, issue_id, store_key
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BUTTON, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ShutterConfigEntry = ConfigEntry[ShutterController | CentralController]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Aktionen registrieren (unabhaengig von einzelnen Eintraegen)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ShutterConfigEntry) -> bool:
    """Gruppe oder Zentrale Steuerung starten und Plattformen laden."""
    if entry.data.get(DATA_CENTRAL):
        controller: ShutterController | CentralController = CentralController(hass, entry)
    else:
        controller = ShutterController(hass, entry)
    entry.runtime_data = controller
    entry.async_on_unload(controller.async_stop)  # vor dem Start, damit Listener sicher wieder abgemeldet werden
    await controller.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ShutterConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ShutterConfigEntry) -> None:
    """Gespeicherten Zustand und Reparaturhinweise eines geloeschten Eintrags entfernen."""
    await Store(hass, STORE_VERSION, store_key(entry.entry_id)).async_remove()
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, contact_issue_id(entry.entry_id))


async def _async_reload(hass: HomeAssistant, entry: ShutterConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Eintraege aus Vorabversionen werden nicht migriert."""
    if entry.version == 3:
        return True
    _LOGGER.error(
        "Der Eintrag '%s' stammt aus einer nicht unterstuetzten Version (%s). "
        "Bitte den Eintrag loeschen und neu einrichten.",
        entry.title,
        entry.version,
    )
    return False
