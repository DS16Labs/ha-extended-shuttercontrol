"""Zentrale Steuerung: Automatik, Urlaub und Pause fuer alle Rollladengruppen."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.logbook import async_log_entry
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DATA_CENTRAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1


def central_store_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}"


class CentralController:
    """Gemeinsame Schalter fuer alle Gruppen. Gruppen fragen die Werte selbst ab."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.enabled = True
        self.vacation = False
        self.pause_switch = False
        self.pause_until: datetime | None = None
        self._pause_unsub: CALLBACK_TYPE | None = None
        self._listeners: set[CALLBACK_TYPE] = set()
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, central_store_key(entry.entry_id))

    # ------------------------------------------------------------- Zustand
    @property
    def pause_active(self) -> bool:
        return self.pause_until is not None and dt_util.utcnow() < self.pause_until

    @property
    def paused(self) -> bool:
        return self.pause_switch or self.pause_active

    def groups(self) -> list[Any]:
        return list(self.hass.data.get(DOMAIN, {}).get("groups", {}).values())

    def diagnostics(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "vacation": self.vacation,
            "pause_switch": self.pause_switch,
            "pause_until": self.pause_until.isoformat() if self.pause_until else None,
            "groups": sorted(g.entry.title for g in self.groups()),
        }

    # --------------------------------------------------------- Lebenszyklus
    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        if (raw := data.get("pause_until")) and (parsed := dt_util.parse_datetime(raw)) and parsed > dt_util.utcnow():
            self.pause_until = parsed
        self.hass.data.setdefault(DOMAIN, {})[DATA_CENTRAL] = self
        self._schedule_pause_end()
        self._changed()

    @callback
    def async_stop(self) -> None:
        if self._pause_unsub is not None:
            self._pause_unsub()
            self._pause_unsub = None
        data = self.hass.data.get(DOMAIN, {})
        if data.get(DATA_CENTRAL) is self:
            data.pop(DATA_CENTRAL)
        for group in self.groups():  # Gruppen arbeiten ab jetzt wieder ohne Zentrale
            group.on_central_changed()

    @callback
    def async_add_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def _changed(self) -> None:
        for cb in list(self._listeners):
            cb()
        for group in self.groups():
            group.on_central_changed()

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"pause_until": self.pause_until.isoformat() if self.pause_until else None}, 1
        )

    def _log(self, message: str) -> None:
        entity_id = er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{self.entry.entry_id}_pause_until")
        async_log_entry(self.hass, self.entry.title, message, DOMAIN, entity_id)

    # ------------------------------------------------------------ Bedienung
    @callback
    def async_set_enabled(self, value: bool) -> None:
        self.enabled = value
        self._changed()

    @callback
    def async_set_vacation(self, value: bool) -> None:
        self.vacation = value
        self._changed()

    @callback
    def async_set_pause(self, value: bool) -> None:
        self.pause_switch = value
        self._changed()

    @callback
    def async_pause_for(self, duration: timedelta) -> None:
        self.pause_until = dt_util.utcnow() + duration
        self._log(f"Alle Gruppen pausiert bis {dt_util.as_local(self.pause_until):%d.%m. %H:%M} Uhr.")
        self._schedule_pause_end()
        self._save()
        self._changed()

    @callback
    def async_resume(self) -> None:
        if self.pause_until is None:
            return
        self.pause_until = None
        self._schedule_pause_end()
        self._log("Pause aller Gruppen beendet.")
        self._save()
        self._changed()

    @callback
    def _schedule_pause_end(self) -> None:
        if self._pause_unsub is not None:
            self._pause_unsub()
            self._pause_unsub = None
        if self.pause_until is None:
            return

        @callback
        def _end(_now: datetime) -> None:
            self._pause_unsub = None
            self.pause_until = None
            self._log("Pause aller Gruppen abgelaufen.")
            self._save()
            self._changed()

        self._pause_unsub = async_track_point_in_time(self.hass, _end, self.pause_until)

    @callback
    def async_run_all(self, phase: str) -> None:
        """Alle Gruppen sofort schliessen oder oeffnen (wie ihre eigenen Buttons)."""
        for group in self.groups():
            group.async_run_now(phase)
