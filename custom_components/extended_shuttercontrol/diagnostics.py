"""Diagnose-Daten fuer Extended ShutterControl."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import ShutterConfigEntry
from .const import VERSION


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ShutterConfigEntry) -> dict[str, Any]:
    """Einstellungen und Laufzeitzustand. Enthaelt keine Zugangsdaten."""
    return {
        "version": VERSION,
        "entry": {"title": entry.title, "version": entry.version, "data": dict(entry.data), "options": dict(entry.options)},
        "controller": entry.runtime_data.diagnostics(),
    }
