"""Aktionen: Pause mit Dauer und vorzeitiges Fortsetzen."""
from __future__ import annotations

from enum import StrEnum

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN


class ShutterService(StrEnum):
    """Registrierte Aktionen."""

    PAUSE = "pause"
    RESUME = "resume"


class ShutterServiceArgument(StrEnum):
    """Felder der Aktionen."""

    DURATION = "duration"


PAUSE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ShutterServiceArgument.DURATION): vol.All(cv.time_period, cv.positive_timedelta),
    }
)
RESUME_SCHEMA = vol.Schema({vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string})


def _target(hass: HomeAssistant, call: ServiceCall):
    entry_id = call.data[ATTR_CONFIG_ENTRY_ID]
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="entry_not_found", translation_placeholders={"entry": entry_id}
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="entry_not_loaded", translation_placeholders={"entry": entry.title}
        )
    return entry.runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Aktionen einmalig registrieren. Ziel ist eine Gruppe oder die Zentrale Steuerung."""

    async def _pause(call: ServiceCall) -> None:
        _target(hass, call).async_pause_for(call.data[ShutterServiceArgument.DURATION])

    async def _resume(call: ServiceCall) -> None:
        _target(hass, call).async_resume()

    hass.services.async_register(DOMAIN, ShutterService.PAUSE, _pause, schema=PAUSE_SCHEMA)
    hass.services.async_register(DOMAIN, ShutterService.RESUME, _resume, schema=RESUME_SCHEMA)
