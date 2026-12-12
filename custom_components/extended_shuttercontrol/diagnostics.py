"""Diagnose-Daten fuer Extended ShutterControl."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import ShutterConfigEntry
from .const import CONF_NOTIFY_TARGETS, VERSION

# Geraetenamen der Companion App enthalten oft Personennamen.
TO_REDACT = {CONF_NOTIFY_TARGETS}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ShutterConfigEntry) -> dict[str, Any]:
    """Einstellungen und Laufzeitzustand. Enthaelt keine Zugangsdaten."""
    return {
        "version": VERSION,
        "entry": {"title": entry.title, "version": entry.version, "data": dict(entry.data), "options": async_redact_data(dict(entry.options), TO_REDACT)},
        "controller": entry.runtime_data.diagnostics(),
    }
