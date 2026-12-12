"""Steuerlogik von Extended ShutterControl."""
from __future__ import annotations

import asyncio
import logging
import random
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.logbook import async_log_entry
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_HOME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    SUN_EVENT_SUNRISE,
    SUN_EVENT_SUNSET,
)
from homeassistant.core import CALLBACK_TYPE, Context, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_sunrise,
    async_track_sunset,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date, get_astral_location
from homeassistant.util import dt as dt_util

from . import const as k
from .const import DEFAULTS, DOMAIN

_LOGGER = logging.getLogger(__name__)

SUN = "sun.sun"
ATTR_CURRENT_POSITION = "current_position"
ATTR_POSITION = "position"
ATTR_NEXT_EVENT = "next_event"
RECENT_RUN_HOURS = 12
TOL = 2  # Positionstoleranz in Prozent
MANUAL_TOL = 5  # Abweichung, ab der von einem manuellen Eingriff ausgegangen wird
STORE_VERSION = 1

_CLOSED = {"off", "closed", "false"}
_TILTED = {"tilted", "tilt", "gekippt", "kipp"}
_INVALID = (STATE_UNAVAILABLE, STATE_UNKNOWN)
_RANK = {"closed": 0, "tilted": 1, "open": 2}
DAYTYPE_DAYS = 4  # so viele Tage ab heute wird die Tagesart vorab abgefragt
CONTACT_GRACE_SECONDS = 120  # so lange darf ein Fensterkontakt ausfallen, bevor ein Reparaturhinweis erscheint
EXPECT_SECONDS = 180  # so lange gelten Positionsaenderungen nach einem eigenen Fahrbefehl als eigene Fahrt

# Texte fuer das Logbuch
_REASONS = {
    "sunset": "Sonnenuntergang", "elevation": "Sonnenhöhe", "lux": "Helligkeit", "fixed_time": "feste Uhrzeit",
    "time_helper": "Zeit-Helfer", "schedule": "Zeitplan", "schedule_end": "Ende des Zeitplans",
    "helper": "Nachtmodus-Helfer", "helper_off": "Nachtmodus-Helfer aus", "latest": "Spätestens",
    "sunrise": "Sonnenaufgang", "manual": "Button", "resume": "Ende der Pause", "central": "Zentrale Steuerung",
}

# Felder je Phase und Tagesart: (Arbeitstag, freier Tag)
_FIELDS = {
    (k.PHASE_EVENING, "time"): (k.CONF_EVENING_TIME, k.CONF_EVENING_TIME_FREE),
    (k.PHASE_EVENING, "helper"): (k.CONF_EVENING_TIME_HELPER, k.CONF_EVENING_TIME_HELPER_FREE),
    (k.PHASE_EVENING, "earliest"): (k.CONF_EARLIEST, k.CONF_EARLIEST_FREE),
    (k.PHASE_EVENING, "latest"): (k.CONF_LATEST, k.CONF_LATEST_FREE),
    (k.PHASE_MORNING, "time"): (k.CONF_MORNING_TIME, k.CONF_MORNING_TIME_FREE),
    (k.PHASE_MORNING, "helper"): (k.CONF_MORNING_TIME_HELPER, k.CONF_MORNING_TIME_HELPER_FREE),
    (k.PHASE_MORNING, "earliest"): (k.CONF_MORNING_EARLIEST, k.CONF_MORNING_EARLIEST_FREE),
}


@dataclass
class _Info:
    supports: bool
    current: int | None
    state: str


@dataclass
class _Plan:
    target: int | None
    reason: str
    ventilation: bool = False
    supports: bool = True


@dataclass(frozen=True)
class _Event:
    """Ein vorhersehbarer Ausloesezeitpunkt."""

    when: datetime
    phase: str
    reason: str
    scheduled: bool  # vom internen Planer auszuloesen (feste Uhrzeit, Zeit-Helfer, Spaetestens)
    dynamic: bool
    free: bool = False  # Zeiten fuer freie Tage (Wochenende oder Feiertag) gelten


def parse_time(raw: Any) -> time | None:
    """Uhrzeit aus 'HH:MM[:SS]' oder 'YYYY-MM-DD HH:MM:SS'."""
    if raw is None:
        return None
    try:
        return time.fromisoformat(str(raw).strip().split(" ")[-1])
    except ValueError:
        return None


def store_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}"


def issue_id(entry_id: str) -> str:
    return f"missing_entities_{entry_id}"


def contact_issue_id(entry_id: str) -> str:
    return f"contact_unavailable_{entry_id}"


def reason_text(reason: str) -> str:
    base = reason.removesuffix("_postponed")
    text = _REASONS.get(base, base)
    return f"{text}, verschoben" if reason.endswith("_postponed") else text


class ShutterController:
    """Verwaltet Ausloeser, Laeufe, Fensterlogik, Aussperrsicherung, Pause und Sturmschutz."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.enabled = True
        self.vacation = False
        self.lockout = True
        self.test_mode = False
        self.status = k.STATUS_IDLE
        self.last_run: datetime | None = None
        self.last_reason: str | None = None
        self.last_phase: str | None = None
        self.last_result: dict[str, Any] = {}
        self.night_active = False
        self.next_events: dict[str, _Event | None] = {k.PHASE_EVENING: None, k.PHASE_MORNING: None}
        self.unpredictable: dict[str, list[str]] = {k.PHASE_EVENING: [], k.PHASE_MORNING: []}
        self._last: dict[str, datetime] = {}
        # Rollladen -> (Ausgangsposition oder None, Zeitpunkt, gesetzte Position)
        self._restore: dict[str, tuple[int | None, datetime, int]] = {}
        # Aussperrsicherung: Rolllaeden, deren Schliessen auf das Fenster wartet
        self._pending: set[str] = set()
        self._pending_force = False
        self._lockout_unsub: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._postponed: dict[str, CALLBACK_TYPE] = {}
        self._timer_unsub: CALLBACK_TYPE | None = None
        self._listeners: set[CALLBACK_TYPE] = set()
        self._notice_unsub: CALLBACK_TYPE | None = None
        self._notice_sent = False
        self._free: dict[date, bool] = {}  # Tagesart-Zwischenspeicher: True = freier Tag
        self._daytype_warned: date | None = None
        self._contact_unsub: CALLBACK_TYPE | None = None
        # Pause mit Dauer
        self.pause_until: datetime | None = None
        self._pause_unsub: CALLBACK_TYPE | None = None
        self._was_paused = False
        # Handbetrieb: eigene Befehle erkennen, Sperre je Rollladen, Zaehler
        # Kontexte eigener Fahrbefehle, gemeinsam fuer alle Gruppen: Fahrten einer anderen Gruppe sind
        # kein Handbetrieb (falls ein Rollladen aus aelteren Einstellungen in zwei Gruppen steht).
        self._contexts: deque[str] = hass.data.setdefault(DOMAIN, {}).setdefault("contexts", deque(maxlen=500))
        self._expect: dict[str, tuple[int, datetime]] = {}
        self._manual: dict[str, datetime] = {}
        self._manual_unsub: CALLBACK_TYPE | None = None
        self.counts: dict[str, dict[str, Any]] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, store_key(entry.entry_id))

    # ------------------------------------------------------------------ Basis
    @property
    def options(self) -> dict[str, Any]:
        return {**DEFAULTS, **self.entry.options}

    def covers(self) -> list[str]:
        return list(self.options.get(k.CONF_COVERS) or [])

    def windows(self) -> list[str]:
        return list(self.options.get(k.CONF_WINDOW_SENSORS) or [])

    @property
    def central(self) -> Any:
        """Zentrale Steuerung, falls eingerichtet und geladen."""
        return self.hass.data.get(DOMAIN, {}).get(k.DATA_CENTRAL)

    @property
    def automation_on(self) -> bool:
        """Eigener Schalter Automatik und der Schalter der Zentrale."""
        central = self.central
        return self.enabled and (central is None or central.enabled)

    @property
    def pause_active(self) -> bool:
        return self.pause_until is not None and dt_util.utcnow() < self.pause_until

    @property
    def effective_pause_until(self) -> datetime | None:
        """Ende der Pause mit Dauer (eigene oder die der Zentrale, das spaetere)."""
        central = self.central
        ends = [t for t in (self.pause_until, central.pause_until if central is not None else None)
                if t is not None and t > dt_util.utcnow()]
        return max(ends) if ends else None

    @property
    def _helper_paused(self) -> bool:
        o = self.options
        entities = o.get(k.CONF_PAUSE_ENTITIES) or []
        if not entities:
            return False
        want = STATE_ON if o[k.CONF_PAUSE_MODE] == "on" else STATE_OFF
        return all((st := self.hass.states.get(e)) is not None and st.state == want for e in entities)

    @property
    def paused(self) -> bool:
        """Pause per Helfer, per Aktion mit Dauer oder ueber die Zentrale."""
        central = self.central
        return self._helper_paused or self.pause_active or bool(central is not None and central.paused)

    def _wind_of(self, state: Any) -> float:
        if state is None or state.state in _INVALID:
            return 0.0  # Sensor ausgefallen zaehlt als windstill
        try:
            if state.entity_id.startswith("weather."):
                return float(state.attributes.get("wind_speed", 0) or 0)
            return float(state.state)
        except (TypeError, ValueError):
            return 0.0

    @property
    def storm_active(self) -> bool:
        o = self.options
        entity = o.get(k.CONF_WIND_ENTITY)
        if not entity:
            return False
        return self._wind_of(self.hass.states.get(entity)) >= float(o[k.CONF_WIND_THRESHOLD])

    @property
    def lockout_waiting(self) -> list[str]:
        return sorted(self._pending)

    @property
    def display_status(self) -> str:
        if self.storm_active:
            return k.STATUS_STORM
        if self.paused:
            return k.STATUS_PAUSED
        if self.status == k.STATUS_IDLE and self._pending:
            return k.STATUS_LOCKOUT
        if self.status == k.STATUS_IDLE and not self.automation_on:
            return k.STATUS_INACTIVE
        return self.status

    @property
    def anyone_home(self) -> bool:
        entities = self.options.get(k.CONF_PRESENCE_ENTITIES) or []
        if not entities:
            return True
        return any((st := self.hass.states.get(e)) is not None and st.state == STATE_HOME for e in entities)

    def vacation_mode(self) -> bool:
        central = self.central
        if self.vacation or (central is not None and central.vacation):
            return True
        o = self.options
        return bool(o[k.CONF_AWAY_AS_VACATION] and o.get(k.CONF_PRESENCE_ENTITIES) and not self.anyone_home)

    def next_time(self, phase: str) -> datetime | None:
        """Naechster vorhersehbarer Zeitpunkt fuer Schliessen oder Oeffnen (fuer die Sensoren)."""
        if not self.automation_on:
            return None
        event = self.next_events[phase]
        return event.when if event else None

    @callback
    def async_add_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @callback
    def _set_status(self, status: str) -> None:
        self.status = status
        self._notify()

    def _spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> None:
        self.entry.async_create_background_task(self.hass, coro, f"{DOMAIN}_{name}")

    # -------------------------------------------------------------- Lebenszyklus
    async def async_start(self) -> None:
        await self._async_load()
        o = self.options
        h = self.hass
        h.data.setdefault(DOMAIN, {}).setdefault("groups", {})[self.entry.entry_id] = self
        self._track(self.covers(), self._handle_cover)
        self._schedule_pause_end()
        self._schedule_manual_end()
        self._was_paused = self.paused

        if o[k.CONF_TRIGGER_SUNSET]:
            self._unsubs.append(
                async_track_sunset(h, self._sunset_cb, timedelta(minutes=float(o[k.CONF_SUNSET_OFFSET])))
            )
        if o[k.CONF_MORNING_ENABLED] and o[k.CONF_MORNING_SUNRISE]:
            self._unsubs.append(
                async_track_sunrise(h, self._sunrise_cb, timedelta(minutes=float(o[k.CONF_SUNRISE_OFFSET])))
            )
        self._track([SUN], self._handle_sun)
        if o[k.CONF_TRIGGER_LUX] and o.get(k.CONF_LUX_ENTITY):
            self._track([o[k.CONF_LUX_ENTITY]], self._handle_lux)
        if o.get(k.CONF_EVENING_SCHEDULE):
            self._track([o[k.CONF_EVENING_SCHEDULE]], self._edge(k.PHASE_EVENING, "schedule", STATE_ON))
        if o.get(k.CONF_EVENING_HELPER):
            self._track([o[k.CONF_EVENING_HELPER]], self._edge(k.PHASE_EVENING, "helper", STATE_ON))
            if o[k.CONF_MORNING_ENABLED] and o[k.CONF_MORNING_HELPER_OFF]:
                self._track([o[k.CONF_EVENING_HELPER]], self._edge(k.PHASE_MORNING, "helper_off", STATE_OFF))
        if o[k.CONF_MORNING_ENABLED] and o.get(k.CONF_MORNING_SCHEDULE):
            self._track([o[k.CONF_MORNING_SCHEDULE]], self._edge(k.PHASE_MORNING, "schedule_end", STATE_OFF))
        planning = [
            o.get(key)
            for key in (k.CONF_EVENING_TIME_HELPER, k.CONF_EVENING_SCHEDULE, k.CONF_MORNING_TIME_HELPER, k.CONF_MORNING_SCHEDULE)
            if o.get(key)
        ]
        if planning:  # Aenderungen an Zeit-Helfern und Zeitplaenen verschieben die Planung
            self._track(sorted(set(planning)), lambda _event: self._reschedule())
        self._track(self.windows(), self._handle_window)
        if o.get(k.CONF_WORKDAY_SENSOR):
            self._track([o[k.CONF_WORKDAY_SENSOR]], lambda _event: self._spawn(self._async_update_daytypes(), "daytypes"))
        if o.get(k.CONF_PAUSE_ENTITIES):
            self._track(list(o[k.CONF_PAUSE_ENTITIES]), self._handle_pause)
        if o.get(k.CONF_WIND_ENTITY):
            self._track([o[k.CONF_WIND_ENTITY]], self._handle_wind)
        if o.get(k.CONF_PRESENCE_ENTITIES):
            self._track(list(o[k.CONF_PRESENCE_ENTITIES]), lambda _event: self._notify())
        if o.get(k.CONF_NOTIFY_TARGETS) and o[k.CONF_NOTIFY_MINUTES]:
            self._unsubs.append(h.bus.async_listen("mobile_app_notification_action", self._handle_notice_action))
        self._unsubs.append(async_at_started(h, self._async_on_started))
        self._reschedule()
        if o.get(k.CONF_WORKDAY_SENSOR):
            self._spawn(self._async_update_daytypes(), "daytypes")

    def _track(self, entities: list[str], handler: Callable[..., None]) -> None:
        if entities:
            self._unsubs.append(async_track_state_change_event(self.hass, entities, handler))

    async def _async_on_started(self, _hass: HomeAssistant) -> None:
        """Nach dem Start: fehlende Entitaeten melden, Planung und Aussperrsicherung pruefen."""
        self.check_missing_entities()
        self._check_contacts_soon()
        if self.options.get(k.CONF_WORKDAY_SENSOR):
            await self._async_update_daytypes()
        else:
            self._reschedule()
        if self._pending:
            self._spawn(self._async_window_changed(), "startup_lockout")

    @callback
    def async_stop(self) -> None:
        groups = self.hass.data.get(DOMAIN, {}).get("groups", {})
        if groups.get(self.entry.entry_id) is self:
            groups.pop(self.entry.entry_id)
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for unsub in self._postponed.values():
            unsub()
        self._postponed.clear()
        for attr in ("_timer_unsub", "_notice_unsub", "_lockout_unsub", "_contact_unsub", "_pause_unsub", "_manual_unsub"):
            if (unsub := getattr(self, attr)) is not None:
                unsub()
                setattr(self, attr, None)

    @callback
    def check_missing_entities(self) -> None:
        """Reparaturhinweis, wenn konfigurierte Rolllaeden oder Fensterkontakte fehlen."""
        registry = er.async_get(self.hass)
        missing = [
            e for e in self.covers() + self.windows()
            if self.hass.states.get(e) is None and registry.async_get(e) is None
        ]
        if missing:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id(self.entry.entry_id),
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="missing_entities",
                translation_placeholders={"name": self.entry.title, "entities": ", ".join(missing)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id(self.entry.entry_id))

    async def _async_load(self) -> None:
        data = await self._store.async_load() or {}
        for phase in (k.PHASE_EVENING, k.PHASE_MORNING):
            if (raw := data.get(f"last_{phase}")) and (parsed := dt_util.parse_datetime(raw)):
                self._last[phase] = parsed
        if self._last:
            self.last_run = max(self._last.values())
        self.last_reason = data.get("last_reason")
        if (raw := data.get("pause_until")) and (parsed := dt_util.parse_datetime(raw)) and parsed > dt_util.utcnow():
            self.pause_until = parsed
        covers = set(self.covers())
        now = dt_util.utcnow()
        for cover, raw in (data.get("manual") or {}).items():
            if cover in covers and (parsed := dt_util.parse_datetime(raw)) and parsed > now:
                self._manual[cover] = parsed
        self.counts = {c: dict(v) for c, v in (data.get("counts") or {}).items() if c in covers}
        sun = self.hass.states.get(SUN)
        if data.get("night_active") and (sun is None or sun.state == "below_horizon"):
            self.night_active = True
            for cover, (orig, ts, target) in (data.get("restore") or {}).items():
                if (parsed := dt_util.parse_datetime(ts)) is not None:
                    self._restore[cover] = (orig, parsed, int(target))
            self._pending = set(data.get("pending") or []) & set(self.covers())
            self._pending_force = bool(data.get("pending_force"))

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                **{f"last_{p}": t.isoformat() for p, t in self._last.items()},
                "last_reason": self.last_reason,
                "night_active": self.night_active,
                "restore": {c: [o, t.isoformat(), g] for c, (o, t, g) in self._restore.items()},
                "pending": sorted(self._pending),
                "pending_force": self._pending_force,
                "pause_until": self.pause_until.isoformat() if self.pause_until else None,
                "manual": {c: t.isoformat() for c, t in self._manual.items()},
                "counts": self.counts,
            },
            1,
        )

    def diagnostics(self) -> dict[str, Any]:
        """Zustand fuer die Diagnose-Datei."""
        entities = {e: (st.as_dict() if (st := self.hass.states.get(e)) else None) for e in self.covers() + self.windows()}
        return {
            "enabled": self.enabled,
            "automation_on": self.automation_on,
            "central": self.central is not None,
            "pause_until": self.pause_until.isoformat() if self.pause_until else None,
            "manual_override": self.manual_overrides(),
            "counts": self.counts,
            "cover_positions": {c: self._positions(c) for c in self.covers()},
            "vacation": self.vacation,
            "vacation_mode": self.vacation_mode(),
            "lockout": self.lockout,
            "test_mode": self.test_mode,
            "unavailable_contacts": self.unavailable_contacts(),
            "lockout_waiting": self.lockout_waiting,
            "paused": self.paused,
            "storm_active": self.storm_active,
            "status": self.display_status,
            "night_active": self.night_active,
            "last_runs": {p: t.isoformat() for p, t in self._last.items()},
            "last_reason": self.last_reason,
            "last_result": self.last_result,
            "next_events": {
                p: ({"when": e.when.isoformat(), "reason": e.reason, "free": e.free} if e else None)
                for p, e in self.next_events.items()
            },
            "unpredictable": self.unpredictable,
            "free_days": {d.isoformat(): free for d, free in sorted(self._free.items())},
            "restore": {c: [o, t.isoformat(), g] for c, (o, t, g) in self._restore.items()},
            "entities": entities,
        }

    # ------------------------------------------------------------- Bedienung
    @callback
    def async_set_enabled(self, value: bool) -> None:
        self.enabled = value
        self._notify()

    @callback
    def async_set_vacation(self, value: bool) -> None:
        self.vacation = value
        self._notify()

    @callback
    def async_set_lockout(self, value: bool) -> None:
        """Aussperrsicherung schalten. Wartende Rolllaeden fahren beim Ausschalten nicht sofort los,
        sondern sobald das Fenster zu ist (dann ohne Wartezeit)."""
        self.lockout = value
        self._notify()

    @callback
    def async_pause_for(self, duration: timedelta) -> None:
        """Pause fuer eine Dauer (Aktion pause). Danach laeuft alles von selbst weiter."""
        self.pause_until = dt_util.utcnow() + duration
        self._log(f"Pausiert bis {dt_util.as_local(self.pause_until):%d.%m. %H:%M} Uhr.", raw=True)
        self._schedule_pause_end()
        self._save()
        self._check_pause_transition()

    @callback
    def async_resume(self) -> None:
        """Pause mit Dauer vorzeitig beenden (Aktion resume)."""
        if self.pause_until is None:
            return
        self.pause_until = None
        self._schedule_pause_end()
        self._log("Pause beendet.", raw=True)
        self._save()
        self._check_pause_transition()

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
            self._log("Pause abgelaufen.", raw=True)
            self._save()
            self._check_pause_transition()

        self._pause_unsub = async_track_point_in_time(self.hass, _end, self.pause_until)

    @callback
    def on_central_changed(self) -> None:
        """Die Zentrale hat Automatik, Urlaub oder Pause geaendert."""
        self._reschedule()
        self._check_pause_transition()

    @callback
    def _check_pause_transition(self) -> None:
        """Beim Ende einer Pause einen inzwischen aktiven Nachtmodus nachholen."""
        now_paused = self.paused
        was_paused, self._was_paused = self._was_paused, now_paused
        self._notify()
        if not was_paused or now_paused or not self.automation_on:
            return
        helper = self.options.get(k.CONF_EVENING_HELPER)
        st = self.hass.states.get(helper) if helper else None
        if st is not None and st.state == STATE_ON:
            self._spawn(self.async_trigger(k.PHASE_EVENING, "resume", dynamic=False), "resume")

    @callback
    def async_set_test_mode(self, value: bool) -> None:
        """Testmodus: alles wird berechnet und ins Logbuch geschrieben, aber nichts geschaltet."""
        if value != self.test_mode:
            self.test_mode = value
            self._log("Testmodus eingeschaltet. Es wird nichts mehr geschaltet." if value
                      else "Testmodus ausgeschaltet.", raw=True)
        self._notify()

    @callback
    def async_run_now(self, phase: str) -> None:
        """Manueller Lauf: ignoriert Automatik-Schalter, Pause und Zufallsverzoegerung, nicht die Aussperrsicherung."""
        self._spawn(self._async_run(phase, "manual", force=True), f"manual_{phase}")

    # -------------------------------------------------------- Logbuch
    def _name(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        return st.name if st is not None and getattr(st, "name", None) else entity_id

    def _moves_text(self, moves: list[tuple[str, int]]) -> str:
        return ", ".join(f"{self._name(cover)} auf {target} %" for cover, target in moves)

    @callback
    def _log(self, message: str, *, raw: bool = False) -> None:
        """Eintrag im Logbuch, beim Statussensor der Gruppe. Im Testmodus mit Hinweis."""
        text = message if raw or not self.test_mode else f"Testmodus, nichts geschaltet: {message}"
        entity_id = er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{self.entry.entry_id}_status")
        try:
            async_log_entry(self.hass, self.entry.title, text, DOMAIN, entity_id)
        except Exception:  # noqa: BLE001 - das Logbuch darf die Steuerung nie stoeren
            _LOGGER.debug("Logbuch-Eintrag fehlgeschlagen: %s", text, exc_info=True)

    # ------------------------------------------------------- Tagesart
    @property
    def uses_daytypes(self) -> bool:
        return bool(self.options.get(k.CONF_WORKDAY_SENSOR))

    def is_free(self, day: date) -> bool:
        """Freier Tag (Wochenende oder Feiertag)? Ohne Sensor oder ohne Auskunft: Arbeitstag."""
        return self.uses_daytypes and self._free.get(day, False)

    def phase_free(self, phase: str, day: date) -> bool:
        """Morgens zaehlt der Tag selbst, abends der Folgetag (vor einem freien Tag gelten die Frei-Zeiten)."""
        return self.is_free(day + timedelta(days=1) if phase == k.PHASE_EVENING else day)

    def _opt(self, phase: str, field: str, free: bool) -> Any:
        return self.options.get(_FIELDS[(phase, field)][1 if free else 0])

    async def _async_check_workday(self, sensor: str, day: date) -> bool | None:
        """Arbeitstag laut Workday-Integration (workday.check_date). None, wenn keine Auskunft."""
        try:
            response = await self.hass.services.async_call(
                "workday",
                "check_date",
                {"check_date": day.isoformat()},
                blocking=True,
                target={ATTR_ENTITY_ID: sensor},
                return_response=True,
            )
            return bool(response[sensor]["workday"])
        except (HomeAssistantError, vol.Invalid, KeyError, TypeError):
            return None

    async def _async_update_daytypes(self) -> None:
        """Tagesart fuer heute und die naechsten Tage abfragen und die Planung neu rechnen."""
        sensor = self.options.get(k.CONF_WORKDAY_SENSOR)
        result: dict[date, bool] = {}
        if sensor:
            today = dt_util.now().date()
            for offset in range(DAYTYPE_DAYS):
                day = today + timedelta(days=offset)
                workday = await self._async_check_workday(sensor, day)
                if workday is None and offset == 0:
                    st = self.hass.states.get(sensor)
                    if st is not None and st.state in (STATE_ON, STATE_OFF):
                        workday = st.state == STATE_ON
                if workday is not None:
                    result[day] = not workday
            if len(result) < DAYTYPE_DAYS and self._daytype_warned != today:
                self._daytype_warned = today
                _LOGGER.warning(
                    "Arbeitstag-Sensor %s gibt nicht fuer alle Tage Auskunft. Fuer diese Tage gilt die Arbeitstag-Zeit",
                    sensor,
                )
        self._free = result
        self._reschedule()

    # ------------------------------------------------------- Zeitplanung
    def _tz(self):
        return dt_util.get_default_time_zone()

    def _at(self, day: date, t: time) -> datetime:
        return datetime.combine(day, t, tzinfo=self._tz())

    def _helper_time(self, entity_id: str | None) -> time | None:
        st = self.hass.states.get(entity_id) if entity_id else None
        if st is None or st.state in _INVALID or not st.attributes.get("has_time", True):
            return None
        return parse_time(st.state)

    def _schedule_next(self, entity_id: str | None, when_state: str) -> datetime | None:
        """Naechster Wechsel eines Zeitplans, wenn er gerade im Zustand when_state ist."""
        st = self.hass.states.get(entity_id) if entity_id else None
        if st is None or st.state != when_state:
            return None
        raw = st.attributes.get(ATTR_NEXT_EVENT)
        value = raw if isinstance(raw, datetime) else dt_util.parse_datetime(str(raw)) if raw else None
        return dt_util.as_local(value) if value else None

    def _ran_before(self, phase: str, when: datetime) -> bool:
        last = self._last.get(phase)
        return last is not None and timedelta(0) <= when - last < timedelta(hours=RECENT_RUN_HOURS)

    def _sun_time(self, event: str, day: date, offset_min: float) -> datetime | None:
        try:
            value = get_astral_event_date(self.hass, event, day)
        except (ValueError, TypeError):
            return None
        return dt_util.as_local(value) + timedelta(minutes=offset_min) if value else None

    def _elevation_time(self, day: date, elevation: float) -> datetime | None:
        try:
            from astral import SunDirection  # noqa: PLC0415 - astral ist Teil von Home Assistant

            location, observer_elevation = get_astral_location(self.hass)
            try:
                value = location.time_at_elevation(
                    elevation, day, SunDirection.SETTING, local=False, observer_elevation=observer_elevation
                )
            except TypeError:  # aeltere astral-Versionen kennen observer_elevation nicht
                value = location.time_at_elevation(elevation, day, SunDirection.SETTING, local=False)
        except (ValueError, TypeError, ImportError, AttributeError):
            return None  # Sonne erreicht die Hoehe an diesem Tag nicht
        return dt_util.as_local(value)

    def _plan_events(self, now: datetime) -> list[_Event]:
        """Alle vorhersehbaren Zeitpunkte ab jetzt (Abend und, wenn aktiv, Morgen), je Tag mit der passenden Tagesart."""
        o = self.options
        ev, mo = k.PHASE_EVENING, k.PHASE_MORNING
        events: list[_Event] = []
        unpredictable: dict[str, list[str]] = {ev: [], mo: []}
        days = [now.date() + timedelta(days=offset) for offset in range(3)]

        def add(day: date, t: time | None, phase: str, reason: str, dynamic: bool, free: bool) -> None:
            if t is not None and (when := self._at(day, t)) > now:
                events.append(_Event(when, phase, reason, True, dynamic, free))

        phases = [ev] + ([mo] if o[k.CONF_MORNING_ENABLED] else [])
        for phase in phases:
            for day in days:
                free = self.phase_free(phase, day)
                add(day, parse_time(self._opt(phase, "time", free)), phase, "fixed_time", False, free)
                add(day, self._helper_time(self._opt(phase, "helper", free)), phase, "time_helper", False, free)

        if when := self._schedule_next(o.get(k.CONF_EVENING_SCHEDULE), STATE_OFF):
            events.append(_Event(when, ev, "schedule", False, False, self.phase_free(ev, when.date())))
        if o.get(k.CONF_EVENING_HELPER):
            unpredictable[ev].append("helper")
        if o[k.CONF_TRIGGER_LUX]:
            unpredictable[ev].append("lux")

        dynamic = o[k.CONF_TRIGGER_SUNSET] or o[k.CONF_TRIGGER_ELEVATION] or o[k.CONF_TRIGGER_LUX]
        if dynamic:
            for day in days:
                free = self.phase_free(ev, day)
                add(day, parse_time(self._opt(ev, "latest", free)), ev, "latest", True, free)
            for day in days:
                free = self.phase_free(ev, day)
                earliest = parse_time(self._opt(ev, "earliest", free))
                latest = parse_time(self._opt(ev, "latest", free))
                options: list[tuple[datetime, str]] = []
                if o[k.CONF_TRIGGER_SUNSET] and (s := self._sun_time(SUN_EVENT_SUNSET, day, float(o[k.CONF_SUNSET_OFFSET]))):
                    options.append((s, "sunset"))
                if o[k.CONF_TRIGGER_ELEVATION] and (e := self._elevation_time(day, float(o[k.CONF_ELEVATION]))):
                    options.append((e, "elevation"))
                if not options:
                    continue
                when, reason = min(options)
                if earliest and when < self._at(day, earliest):
                    when = self._at(day, earliest)
                if latest and when > self._at(day, latest):
                    continue  # an diesem Tag schliesst bereits "Spaetestens"
                if when > now and not self._ran_before(ev, when):
                    events.append(_Event(when, ev, reason, False, True, free))
                    break

        if o[k.CONF_MORNING_ENABLED]:
            if when := self._schedule_next(o.get(k.CONF_MORNING_SCHEDULE), STATE_ON):
                events.append(_Event(when, mo, "schedule_end", False, False, self.phase_free(mo, when.date())))
            if o[k.CONF_MORNING_HELPER_OFF]:
                unpredictable[mo].append("helper_off")
            if o[k.CONF_MORNING_SUNRISE]:
                for day in days:
                    free = self.phase_free(mo, day)
                    when = self._sun_time(SUN_EVENT_SUNRISE, day, float(o[k.CONF_SUNRISE_OFFSET]))
                    if when is None:
                        continue
                    earliest = parse_time(self._opt(mo, "earliest", free))
                    if earliest and when < self._at(day, earliest):
                        when = self._at(day, earliest)
                    if when > now and not self._ran_before(mo, when):
                        events.append(_Event(when, mo, "sunrise", False, True, free))
                        break
        self.unpredictable = unpredictable
        return events

    @callback
    def _reschedule(self) -> None:
        """Naechste Zeitpunkte berechnen, Sensoren aktualisieren und den Planer stellen."""
        now = dt_util.now()
        try:
            events = self._plan_events(now)
        except Exception:  # noqa: BLE001 - die Planung darf die Steuerung nie blockieren
            _LOGGER.exception("Planung der naechsten Zeitpunkte fehlgeschlagen")
            events = []
        for phase in (k.PHASE_EVENING, k.PHASE_MORNING):
            own = [e for e in events if e.phase == phase]
            self.next_events[phase] = min(own, key=lambda e: e.when) if own else None
        wake = [e.when for e in events if e.scheduled]
        wake += [e.when for e in self.next_events.values() if e]
        wake.append(self._at(now.date() + timedelta(days=1), time(0, 0, 5)))  # taeglich neu rechnen
        if self._timer_unsub is not None:
            self._timer_unsub()
        self._timer_unsub = async_track_point_in_time(self.hass, self._timer_fired, min(wake))
        self._notify()

    @callback
    def _timer_fired(self, now: datetime) -> None:
        self._timer_unsub = None
        local = dt_util.as_local(now)
        if self.uses_daytypes and (local.date() + timedelta(days=DAYTYPE_DAYS - 1)) not in self._free:
            self._spawn(self._async_update_daytypes(), "daytypes")  # neuer Tag: Vorschau erweitern
        for event in self._plan_events(local - timedelta(seconds=2)):
            if event.scheduled and event.when <= local:
                self._spawn(self.async_trigger(event.phase, event.reason, dynamic=event.dynamic), f"{event.phase}_{event.reason}")
        self._reschedule()

    # ------------------------------------------------------------ Ausloeser
    @callback
    def _sunset_cb(self) -> None:
        self._spawn(self.async_trigger(k.PHASE_EVENING, "sunset", dynamic=True), "sunset")

    @callback
    def _sunrise_cb(self) -> None:
        self._spawn(self.async_trigger(k.PHASE_MORNING, "sunrise", dynamic=True), "sunrise")

    def _edge(self, phase: str, reason: str, to_state: str) -> Callable[[Event[EventStateChangedData]], None]:
        @callback
        def _handler(event: Event[EventStateChangedData]) -> None:
            old, new = event.data["old_state"], event.data["new_state"]
            if new is None or new.state != to_state:
                return
            if old is None or old.state in (*_INVALID, to_state):
                return  # kein Ausloeser bei Neustart oder Wiederverbindung
            self._spawn(self.async_trigger(phase, reason, dynamic=False), f"{phase}_{reason}")

        return _handler

    @callback
    def _handle_sun(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None:
            return
        o = self.options
        if old.state != new.state:
            self._reschedule()
        if old.state == "below_horizon" and new.state == "above_horizon":
            if not o[k.CONF_MORNING_ENABLED]:  # sonst beendet der Morgenlauf die Nacht
                self._end_night()
            return
        if (
            self.night_active
            and new.state == "above_horizon"
            and (new.attributes.get("azimuth") or 0) > 180
            and not self._ran_recently(k.PHASE_EVENING)
        ):
            self._end_night()  # Sicherheitsnetz: Morgenlauf fand nicht statt (z. B. Pause)
            return
        if not o[k.CONF_TRIGGER_ELEVATION]:
            return
        old_el, new_el = old.attributes.get("elevation"), new.attributes.get("elevation")
        azimuth = new.attributes.get("azimuth")
        if None in (old_el, new_el, azimuth) or azimuth <= 180:
            return
        if old_el >= float(o[k.CONF_ELEVATION]) > new_el:
            self._spawn(self.async_trigger(k.PHASE_EVENING, "elevation", dynamic=True), "elevation")

    @callback
    def _end_night(self) -> None:
        self.night_active = False
        self._restore.clear()
        self._clear_pending()
        self._save()
        self._notify()

    @callback
    def _handle_lux(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None:
            return
        try:
            old_val, new_val = float(old.state), float(new.state)
        except (TypeError, ValueError):
            return
        sun = self.hass.states.get(SUN)
        if sun is None or (sun.attributes.get("azimuth") or 0) <= 180:
            return  # nur abends
        if old_val >= float(self.options[k.CONF_LUX_THRESHOLD]) > new_val:
            self._spawn(self.async_trigger(k.PHASE_EVENING, "lux", dynamic=True), "lux")

    async def async_trigger(self, phase: str, reason: str, *, dynamic: bool) -> None:
        """Ausloeser verarbeiten. Dynamische Ausloeser laufen hoechstens einmal pro Phase und Tag."""
        if not self.automation_on:
            return
        if self.paused:
            _LOGGER.debug("Pausiert, Ausloeser %s/%s ignoriert", phase, reason)
            return
        if dynamic:
            if self._ran_recently(phase):
                return
            if (earliest := self._earliest_today(phase)) is not None:
                self._postpone(phase, reason, earliest)
                return
        await self._async_run(phase, reason)

    def _ran_recently(self, phase: str) -> bool:
        last = self._last.get(phase)
        return last is not None and dt_util.utcnow() - last < timedelta(hours=RECENT_RUN_HOURS)

    def _earliest_today(self, phase: str) -> datetime | None:
        now = dt_util.now()
        t = parse_time(self._opt(phase, "earliest", self.phase_free(phase, now.date())))
        if t is None:
            return None
        target = self._at(now.date(), t)
        return target if now < target else None

    def _postpone(self, phase: str, reason: str, target: datetime) -> None:
        if phase in self._postponed:
            return
        self._set_status(k.STATUS_WAITING)

        @callback
        def _fire(_now: datetime) -> None:
            self._postponed.pop(phase, None)
            self._set_status(k.STATUS_IDLE)
            self._spawn(self.async_trigger(phase, f"{reason}_postponed", dynamic=True), "postponed")

        self._postponed[phase] = async_track_point_in_time(self.hass, _fire, target)

    # ------------------------------------------------------------------ Lauf
    def _cover_info(self, cover_id: str) -> _Info | None:
        state = self.hass.states.get(cover_id)
        if state is None or state.state in _INVALID:
            return None
        supports = bool(state.attributes.get("supported_features", 0) & CoverEntityFeature.SET_POSITION)
        return _Info(supports, state.attributes.get(ATTR_CURRENT_POSITION), state.state)

    def _positions(self, cover_id: str | None = None) -> tuple[int, int, int]:
        """Geschlossen, Lueftung, Geoeffnet. Abweichende Werte je Rollladen ersetzen die der Gruppe."""
        o = self.options
        own = (o.get(k.CONF_COVER_POSITIONS) or {}).get(cover_id) or {} if cover_id else {}
        close = int(own.get("close", o[k.CONF_CLOSE_POSITION]))
        vent = max(close, int(own.get("vent", o[k.CONF_VENT_POSITION])))
        return close, vent, max(vent, int(own.get("open", o[k.CONF_OPEN_POSITION])))

    def unavailable_contacts(self) -> list[str]:
        return [e for e in self.windows() if (st := self.hass.states.get(e)) is None or st.state in _INVALID]

    def _window_state(self, vacation: bool, *, unavailable_open: bool = True) -> str:
        """Schlechtester Zustand aller Fensterkontakte: open, tilted oder closed.

        'Offenes Fenster wie gekippt behandeln' macht aus open ein tilted. Im Urlaubsmodus zaehlt gekippt als zu.
        Ein Kontakt ohne Auskunft zaehlt als offen (unavailable_open), damit niemand ausgesperrt wird. Fuer
        Reaktionen auf das Oeffnen (Hochfahren, Meldung) wird er ignoriert (unavailable_open=False).
        """
        open_as_tilt = self.options[k.CONF_OPEN_AS_TILT]
        worst = "closed"
        for entity_id in self.windows():
            st = self.hass.states.get(entity_id)
            if st is None or st.state in _INVALID:
                if unavailable_open:
                    worst = "open"
                continue
            value = st.state.lower()
            if value in _CLOSED:
                continue
            value = "tilted" if value in _TILTED or open_as_tilt else "open"
            if value == "tilted" and vacation:
                continue
            if _RANK[value] > _RANK[worst]:
                worst = value
        return worst

    def _needs_closing(self, info: _Info, cover_id: str) -> bool:
        close, _, _ = self._positions(cover_id)
        if info.current is not None:
            return info.current > close + TOL
        return info.state != "closed"

    def _plan_evening(self, cover_id: str, window: str) -> _Plan:
        info = self._cover_info(cover_id)
        if info is None:
            return _Plan(None, "unavailable")
        close, vent, _ = self._positions(cover_id)
        if window in ("open", "tilted"):
            if not info.supports:
                return _Plan(None, "window_open_no_position")
            if info.current is not None and abs(info.current - vent) <= TOL:
                return _Plan(None, "already_ventilating", True)
            return _Plan(vent, "ventilation", True, info.supports)
        if not self._needs_closing(info, cover_id):
            return _Plan(None, "already_closed")
        return _Plan(close, "closed", False, info.supports)

    def _plan_morning(self, cover_id: str) -> _Plan:
        info = self._cover_info(cover_id)
        if info is None:
            return _Plan(None, "unavailable")
        close, vent, open_ = self._positions(cover_id)
        if info.current is not None:
            if info.current >= open_ - TOL:
                return _Plan(None, "already_open")
            if self.options[k.CONF_MORNING_ONLY_IF_CLOSED] and info.current > vent + TOL:
                return _Plan(None, "manually_opened")
        elif info.state == "open":
            return _Plan(None, "already_open")
        return _Plan(open_, "opened", False, info.supports)

    async def _async_run(self, phase: str, reason: str, *, force: bool = False) -> None:
        if self._lock.locked():
            _LOGGER.debug("Lauf aktiv, %s/%s ignoriert", phase, reason)
            return
        async with self._lock:
            title = "Öffnen" if phase == k.PHASE_MORNING else "Schließen"
            if self.storm_active:
                _LOGGER.info("Sturmschutz aktiv, Lauf %s/%s uebersprungen", phase, reason)
                self._log(f"{title} ({reason_text(reason)}) übersprungen: Sturmschutz aktiv.")
                return
            o = self.options
            vacation = self.vacation_mode()
            result: dict[str, Any] = {
                "phase": phase, "moved": [], "ventilation": [], "lockout_waiting": [], "skipped": {},
                "failed": [], "vacation_mode": vacation,
                "free_day": self.phase_free(phase, dt_util.now().date()) if self.uses_daytypes else None,
            }
            try:
                minutes = float(o[k.CONF_VACATION_RANDOM_MINUTES])
                if vacation and not force and minutes > 0:
                    delay = random.uniform(0, minutes * 60)
                    _LOGGER.info("Urlaubsmodus: Start in %.0f Sekunden", delay)
                    self._set_status(k.STATUS_WAITING)
                    await asyncio.sleep(delay)
                    if self.storm_active or self.paused or not self.automation_on:
                        _LOGGER.info("Lauf %s/%s nach Verzoegerung abgebrochen (Sturm, Pause oder Automatik aus)", phase, reason)
                        self._log(f"{title} ({reason_text(reason)}) abgebrochen: Sturmschutz, Pause oder Automatik aus.")
                        return
                self._set_status(k.STATUS_RUNNING)
                now = dt_util.utcnow()
                self._last[phase] = now
                self.last_run, self.last_reason, self.last_phase = now, reason, phase
                self._restore.clear()
                self._clear_pending()
                self.night_active = phase == k.PHASE_EVENING
                window = self._window_state(vacation) if phase == k.PHASE_EVENING else "closed"
                moves: list[tuple[str, int]] = []
                for cover_id in self.covers():
                    if self._blocked(cover_id):
                        if not force:
                            result["skipped"][cover_id] = "manual_override"
                            continue
                        self._clear_manual([cover_id])  # Button: bewusster Befehl hebt den Handbetrieb auf
                    if phase == k.PHASE_EVENING and window == "open" and self.lockout:
                        info = self._cover_info(cover_id)
                        if info is not None and self._needs_closing(info, cover_id):
                            self._pending.add(cover_id)  # Aussperrsicherung: wartet auf das Fenster
                            self._pending_force = self._pending_force or force
                            result["lockout_waiting"].append(cover_id)
                        else:
                            result["skipped"][cover_id] = "unavailable" if info is None else "already_closed"
                        continue
                    plan = self._plan_evening(cover_id, window) if phase == k.PHASE_EVENING else self._plan_morning(cover_id)
                    if plan.ventilation:
                        self._restore[cover_id] = (None, now, plan.target if plan.target is not None else self._positions(cover_id)[1])
                    if plan.target is None:
                        result["skipped"][cover_id] = plan.reason
                        continue
                    if await self._async_move(cover_id, plan.target, plan.supports, opening=phase == k.PHASE_MORNING, moves=moves):
                        result["ventilation" if plan.ventilation else "moved"].append(cover_id)
                    else:
                        result["failed"].append(cover_id)
                parts = []
                if moves:
                    parts.append(self._moves_text(moves))
                if result["lockout_waiting"]:
                    names = ", ".join(self._name(c) for c in result["lockout_waiting"])
                    parts.append(f"wartet auf geschlossenes Fenster: {names}")
                if result["failed"]:
                    parts.append("fehlgeschlagen: " + ", ".join(self._name(c) for c in result["failed"]))
                manual = [c for c, why in result["skipped"].items() if why == "manual_override"]
                if manual:
                    parts.append("Handbetrieb, nicht bewegt: " + ", ".join(self._name(c) for c in manual))
                day = " an freiem Tag" if result["free_day"] else ""
                self._log(f"{title} ({reason_text(reason)}{day}): " + ("; ".join(parts) if parts else "nichts zu tun") + ".")
            finally:
                self._set_status(k.STATUS_IDLE)
            result["test_mode"] = self.test_mode
            self.last_result = result
            self._save()
            self._reschedule()
            self.hass.bus.async_fire(
                k.EVENT_FINISHED,
                {"entry_id": self.entry.entry_id, "name": self.entry.title, "reason": reason, **result},
            )

    async def _async_move(
        self, cover_id: str, target: int, supports: bool, *, opening: bool = False,
        moves: list[tuple[str, int]] | None = None,
    ) -> bool:
        """Rollladen fahren. Im Testmodus wird nur vermerkt, was passiert waere."""
        if not supports:
            target = 100 if opening else 0
            service, data = ("open_cover" if opening else "close_cover"), {ATTR_ENTITY_ID: cover_id}
        elif target <= 0:
            service, data = "close_cover", {ATTR_ENTITY_ID: cover_id}
        else:
            service, data = "set_cover_position", {ATTR_ENTITY_ID: cover_id, ATTR_POSITION: target}
        if not self.test_mode:
            context = Context()
            self._contexts.append(context.id)
            self._expect[cover_id] = (target, dt_util.utcnow() + timedelta(seconds=EXPECT_SECONDS))
            try:
                await self.hass.services.async_call("cover", service, data, blocking=False, context=context)
            except (HomeAssistantError, vol.Invalid) as err:
                _LOGGER.warning("Rollladen %s konnte nicht gefahren werden: %s", cover_id, err)
                self._expect.pop(cover_id, None)
                return False
            self._count(cover_id, "auto")
        if moves is not None:
            moves.append((cover_id, target))
        return True

    # --------------------------------------------------- Aussperrsicherung
    @callback
    def _clear_pending(self) -> None:
        self._pending.clear()
        self._pending_force = False
        if self._lockout_unsub is not None:
            self._lockout_unsub()
            self._lockout_unsub = None

    @callback
    def _start_lockout_timer(self) -> None:
        if self._lockout_unsub is not None:
            self._lockout_unsub()
        delay = float(self.options[k.CONF_LOCKOUT_DELAY])

        @callback
        def _fire(_now: datetime) -> None:
            self._lockout_unsub = None
            self._spawn(self._async_release(), "lockout_release")

        self._lockout_unsub = async_call_later(self.hass, delay, _fire)
        _LOGGER.debug("Aussperrsicherung: Schliessen in %.0f Sekunden", delay)

    async def _async_release(self) -> None:
        """Fenster ist nicht mehr offen: wartende Rolllaeden schliessen und Lueftung zurueckfahren."""
        if self.storm_active:
            return
        vacation = self.vacation_mode()
        window = self._window_state(vacation)
        if window == "open":
            return  # wieder geoeffnet oder Kontakt ohne Auskunft: weiter warten
        gate = self.automation_on and not self.paused
        if self._pending and (gate or self._pending_force):
            now = dt_util.utcnow()
            moves: list[tuple[str, int]] = []
            for cover_id in sorted(self._pending):
                if self._blocked(cover_id) and not self._pending_force:
                    continue
                plan = self._plan_evening(cover_id, window)
                if plan.ventilation:  # Fenster jetzt gekippt: Lueftung merken
                    self._restore[cover_id] = (None, now, plan.target if plan.target is not None else self._positions(cover_id)[1])
                if plan.target is not None:
                    await self._async_move(cover_id, plan.target, plan.supports, moves=moves)
            self._pending.clear()
            self._pending_force = False
            if moves:
                self._log(f"Aussperrsicherung, Fenster zu: {self._moves_text(moves)}.")
        if window == "closed" and gate and self.options[k.CONF_WINDOW_FOLLOW]:
            await self._async_restore()
        self._save()
        self._notify()

    # ---------------------------------------------------------- Fensterlogik
    @callback
    def _handle_window(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None:
            return
        self._check_contacts_soon()
        if old is None:
            return
        old_bad, new_bad = old.state in _INVALID, new.state in _INVALID
        if new_bad:
            if not old_bad:
                self._log(f"Fensterkontakt {self._name(event.data['entity_id'])} gibt keine Auskunft. "
                          "Er gilt beim Schließen als offen.", raw=True)
            self._notify()
            return  # ein Ausfall bewegt nichts
        self._spawn(self._async_window_changed(), "window")  # normaler Wechsel oder Rueckkehr aus dem Ausfall

    @callback
    def _check_contacts_soon(self) -> None:
        if self._contact_unsub is None:
            self._contact_unsub = async_call_later(self.hass, CONTACT_GRACE_SECONDS, self._check_contacts)

    @callback
    def _check_contacts(self, _now: datetime | None = None) -> None:
        """Reparaturhinweis fuer Fensterkontakte, die laenger keine Auskunft geben."""
        self._contact_unsub = None
        bad = [e for e in self.windows() if (st := self.hass.states.get(e)) is not None and st.state in _INVALID]
        if bad:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                contact_issue_id(self.entry.entry_id),
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="contact_unavailable",
                translation_placeholders={"name": self.entry.title, "entities": ", ".join(self._name(e) for e in bad)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, contact_issue_id(self.entry.entry_id))
        self._notify()

    async def _async_window_changed(self) -> None:
        vacation = self.vacation_mode()
        safe = self._window_state(vacation)  # Kontakt ohne Auskunft = offen
        real = self._window_state(vacation, unavailable_open=False)
        gate = self.automation_on and not self.paused
        if real == "closed":
            self._cancel_notice()
        if safe == "open":
            if self._lockout_unsub is not None:  # wieder geoeffnet: Wartezeit abbrechen
                self._lockout_unsub()
                self._lockout_unsub = None
        else:
            pending = bool(self._pending) and (gate or self._pending_force)
            restore = safe == "closed" and gate and self.options[k.CONF_WINDOW_FOLLOW] and bool(self._restore)
            if pending or restore:
                if self.lockout:
                    self._start_lockout_timer()
                else:
                    await self._async_release()
        if gate and real != "closed":
            await self._async_window_opened(real)
        self._notify()

    async def _async_window_opened(self, window: str) -> None:
        o = self.options
        if o[k.CONF_WINDOW_FOLLOW] and not self.storm_active:
            fully = window == "open" and not self.night_active
            now = dt_util.utcnow()
            moves: list[tuple[str, int]] = []
            for cover_id in self.covers():
                if cover_id in self._pending or self._blocked(cover_id):
                    continue  # wartet auf das Schliessen oder steht im Handbetrieb
                _, vent, open_ = self._positions(cover_id)
                target = open_ if fully else vent
                info = self._cover_info(cover_id)
                if info is None or not info.supports or info.current is None:
                    continue
                if info.current >= target - TOL:
                    continue
                orig = self._restore[cover_id][0] if cover_id in self._restore else info.current
                self._restore[cover_id] = (orig, now, target)
                await self._async_move(cover_id, target, True, moves=moves)
            if moves:
                self._log(f"Fenster offen: {self._moves_text(moves)}.")
            self._save()
        await self._async_gnat_mode()
        self._schedule_notice()

    async def _async_restore(self) -> None:
        """Nach dem Schliessen des Fensters in die Ausgangsposition (nachts: geschlossen) zurueckfahren."""
        if self.storm_active:
            return
        minutes = int(self.options[k.CONF_RESTORE_MINUTES])
        now = dt_util.utcnow()
        moves: list[tuple[str, int]] = []
        for cover_id, (orig, ts, target) in list(self._restore.items()):
            del self._restore[cover_id]
            info = self._cover_info(cover_id)
            if info is None or not info.supports or self._blocked(cover_id):
                continue
            close, _, _ = self._positions(cover_id)
            if not self.night_active and minutes and now - ts > timedelta(minutes=minutes):
                continue
            desired = close if (self.night_active or orig is None) else orig
            if info.current is not None and abs(info.current - target) > MANUAL_TOL:
                continue  # von Hand verstellt: in Ruhe lassen
            if info.current is not None and abs(info.current - desired) <= TOL:
                continue
            await self._async_move(cover_id, desired, True, moves=moves)
        if moves:
            self._log(f"Fenster zu, zurück: {self._moves_text(moves)}.")

    # --------------------------------------------------------- Mueckenmodus
    def _area_of(self, entity_id: str) -> str | None:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None:
            return None
        if entry.area_id:
            return entry.area_id
        if entry.device_id and (device := dr.async_get(self.hass).async_get(entry.device_id)):
            return device.area_id
        return None

    def _lights_in_area(self, area_id: str) -> set[str]:
        ent_reg, dev_reg = er.async_get(self.hass), dr.async_get(self.hass)
        lights = {e.entity_id for e in er.async_entries_for_area(ent_reg, area_id) if e.domain == "light"}
        for device in dr.async_entries_for_area(dev_reg, area_id):
            for e in er.async_entries_for_device(ent_reg, device.id):
                if e.domain == "light" and e.area_id in (None, area_id):
                    lights.add(e.entity_id)
        return lights

    async def _async_gnat_mode(self) -> None:
        """Mueckenmodus: nach Sonnenuntergang beim Fensteroeffnen die Lichter im Raum ausschalten."""
        o = self.options
        sun = self.hass.states.get(SUN)
        if not o[k.CONF_GNAT_MODE] or sun is None or sun.state != "below_horizon":
            return
        excluded = set(o.get(k.CONF_GNAT_EXCLUDE) or [])
        areas = set()
        for entity_id in self.windows():
            st = self.hass.states.get(entity_id)
            if st is not None and st.state not in _INVALID and st.state.lower() not in _CLOSED:
                if area := self._area_of(entity_id):
                    areas.add(area)
        switched: list[str] = []
        for area_id in areas:
            for light in sorted(self._lights_in_area(area_id) - excluded):
                st = self.hass.states.get(light)
                if st is not None and st.state == STATE_ON:
                    if not self.test_mode:
                        try:
                            await self.hass.services.async_call("light", "turn_off", {ATTR_ENTITY_ID: light}, blocking=False)
                        except (HomeAssistantError, vol.Invalid) as err:
                            _LOGGER.warning("Licht %s konnte nicht ausgeschaltet werden: %s", light, err)
                            continue
                    switched.append(light)
        if switched:
            self._log("Mückenmodus, Licht aus: " + ", ".join(self._name(e) for e in switched) + ".")

    # ------------------------------------------------------- Benachrichtigung
    def _notice_enabled(self) -> bool:
        o = self.options
        return bool(o[k.CONF_NOTIFY_MINUTES] and o.get(k.CONF_NOTIFY_TARGETS))

    @property
    def _tag(self) -> str:
        return f"{DOMAIN}_{self.entry.entry_id}_window"

    @property
    def _action_id(self) -> str:
        return f"{DOMAIN}_close_{self.entry.entry_id}"

    def _schedule_notice(self) -> None:
        if not self._notice_enabled() or self._notice_unsub is not None:
            return
        minutes = float(self.options[k.CONF_NOTIFY_MINUTES])

        @callback
        def _fire(_now: datetime) -> None:
            self._notice_unsub = None
            if self._window_state(False, unavailable_open=False) != "closed":
                self._spawn(self._async_send_notice(), "notice")

        self._notice_unsub = async_call_later(self.hass, timedelta(minutes=minutes), _fire)

    def _cancel_notice(self) -> None:
        if self._notice_unsub is not None:
            self._notice_unsub()
            self._notice_unsub = None
        if self._notice_sent:
            self._notice_sent = False
            self._spawn(self._async_notify_targets("clear_notification", {"tag": self._tag}), "notice_clear")

    async def _async_send_notice(self) -> None:
        if self.test_mode:
            self._log("Fenster-offen-Meldung nicht gesendet.")
            return
        self._notice_sent = True
        await self._async_notify_targets(
            f"Ein Fenster ist seit {int(self.options[k.CONF_NOTIFY_MINUTES])} Minuten offen.",
            {"tag": self._tag, "actions": [{"action": self._action_id, "title": "Rollladen schließen"}]},
            title=self.entry.title,
        )

    async def _async_notify_targets(self, message: str, data: dict[str, Any], title: str | None = None) -> None:
        for service in self.options.get(k.CONF_NOTIFY_TARGETS) or []:
            payload: dict[str, Any] = {"message": message, "data": data}
            if title:
                payload["title"] = title
            try:
                await self.hass.services.async_call("notify", service, payload, blocking=False)
            except (HomeAssistantError, vol.Invalid) as err:
                _LOGGER.warning("Benachrichtigung an %s fehlgeschlagen: %s", service, err)

    @callback
    def _handle_notice_action(self, event: Event) -> None:
        if event.data.get("action") == self._action_id:
            self._spawn(self._async_close_direct(), "notice_action")

    async def _async_close_direct(self) -> None:
        """Wie ein Wandtaster: schliesst sofort, unabhaengig von Fenster, Pause und Aussperrsicherung.
        Nur der Sturmschutz hat Vorrang."""
        if self.storm_active:
            _LOGGER.info("Sturmschutz aktiv, Schliessen per Benachrichtigung ignoriert")
            return
        self._clear_pending()
        self._clear_manual(self.covers())  # bewusster Befehl hebt den Handbetrieb auf
        moves: list[tuple[str, int]] = []
        for cover_id in self.covers():
            info = self._cover_info(cover_id)
            if info is not None:
                await self._async_move(cover_id, self._positions(cover_id)[0], info.supports, moves=moves)
        self._log(f"Per Benachrichtigung geschlossen: {self._moves_text(moves) or 'nichts zu tun'}.")
        self._save()
        self._notify()

    # ----------------------------------------------------- Pause und Sturm
    @callback
    def _handle_pause(self, event: Event[EventStateChangedData]) -> None:
        self._check_pause_transition()

    @callback
    def _handle_wind(self, event: Event[EventStateChangedData]) -> None:
        self._notify()
        if not self.automation_on:
            return
        threshold = float(self.options[k.CONF_WIND_THRESHOLD])
        if self._wind_of(event.data["old_state"]) < threshold <= self._wind_of(event.data["new_state"]):
            self._spawn(self._async_storm(), "storm")

    async def _async_storm(self) -> None:
        """Sturmschutz: hat Vorrang vor Pause, Aussperrsicherung und allem anderen."""
        raise_up = self.options[k.CONF_STORM_MODE] == "raise"
        self._clear_pending()
        moved: list[str] = []
        moves: list[tuple[str, int]] = []
        for cover_id in self.covers():
            info = self._cover_info(cover_id)
            if info is None:
                continue
            self._restore.pop(cover_id, None)
            close, _, open_ = self._positions(cover_id)
            target = open_ if raise_up else close
            if info.current is not None and abs(info.current - target) <= TOL:
                continue
            if await self._async_move(cover_id, target, info.supports, opening=raise_up, moves=moves):
                moved.append(cover_id)
        self._log(f"Sturmschutz ({'hochfahren' if raise_up else 'herunterfahren'}): {self._moves_text(moves) or 'alle bereits in Position'}.")
        self._save()
        self._notify()
        self.hass.bus.async_fire(
            k.EVENT_STORM,
            {"entry_id": self.entry.entry_id, "name": self.entry.title, "moved": moved, "mode": "raise" if raise_up else "close"},
        )

    # ---------------------------------------------------- Handbetrieb und Zaehler
    def manual_overrides(self) -> dict[str, str]:
        now = dt_util.utcnow()
        return {c: dt_util.as_local(t).isoformat() for c, t in self._manual.items() if t > now}

    def _blocked(self, cover_id: str) -> bool:
        until = self._manual.get(cover_id)
        return until is not None and dt_util.utcnow() < until

    @callback
    def _handle_cover(self, event: Event[EventStateChangedData]) -> None:
        """Positionsaenderung eines Rollladens: eigene Fahrt oder Handbetrieb?"""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state in _INVALID or new.state in _INVALID:
            return
        cover_id = event.data["entity_id"]
        old_pos = old.attributes.get(ATTR_CURRENT_POSITION)
        new_pos = new.attributes.get(ATTR_CURRENT_POSITION)
        if old_pos is not None and new_pos is not None:
            if abs(new_pos - old_pos) <= TOL:
                return
        elif not (new.state in ("open", "closed") and new.state != old.state):
            return
        if self._is_own_move(cover_id, new, new_pos):
            return
        self._on_manual(cover_id)

    def _is_own_move(self, cover_id: str, new: Any, new_pos: int | None) -> bool:
        """Eigene Fahrt: Kontext des eigenen Befehls oder Stand waehrend einer laufenden eigenen Fahrt.

        Eine Fahrt gilt als laufend, bis das Ziel erreicht ist, hoechstens EXPECT_SECONDS lang. Viele
        Rollladen-Integrationen melden Zwischenstaende ohne den Kontext des Befehls.
        """
        expected = self._expect.get(cover_id)
        reached = expected is not None and (
            (new_pos is not None and abs(new_pos - expected[0]) <= TOL)
            or (new_pos is None and new.state == ("open" if expected[0] > 0 else "closed"))
        )
        if reached:
            self._expect.pop(cover_id, None)
        context = getattr(new, "context", None)
        if context is not None and (context.id in self._contexts or context.parent_id in self._contexts):
            return True
        if expected is None:
            return False
        if reached or dt_util.utcnow() < expected[1]:
            return True
        self._expect.pop(cover_id, None)
        return False

    @callback
    def _on_manual(self, cover_id: str) -> None:
        self._count(cover_id, "manual")
        self._restore.pop(cover_id, None)
        self._pending.discard(cover_id)
        minutes = int(self.options[k.CONF_MANUAL_MINUTES])
        if minutes > 0:
            until = dt_util.utcnow() + timedelta(minutes=minutes)
            self._manual[cover_id] = until
            self._schedule_manual_end()
            self._log(
                f"Handbetrieb erkannt: {self._name(cover_id)}. Die Automatik lässt ihn bis "
                f"{dt_util.as_local(until):%H:%M} Uhr in Ruhe.", raw=True,
            )
        self._save()
        self._notify()

    @callback
    def _clear_manual(self, covers: list[str]) -> None:
        if any(self._manual.pop(c, None) is not None for c in list(covers)):
            self._schedule_manual_end()
            self._save()

    @callback
    def _schedule_manual_end(self) -> None:
        if self._manual_unsub is not None:
            self._manual_unsub()
            self._manual_unsub = None
        if self._manual:
            self._manual_unsub = async_track_point_in_time(self.hass, self._manual_end, min(self._manual.values()))

    @callback
    def _manual_end(self, _now: datetime) -> None:
        self._manual_unsub = None
        limit = dt_util.utcnow() + timedelta(seconds=1)
        ended = [c for c, t in self._manual.items() if t <= limit]
        for cover_id in ended:
            del self._manual[cover_id]
        if ended:
            self._log("Handbetrieb beendet: " + ", ".join(self._name(c) for c in ended)
                      + ". Die Automatik steuert wieder ab dem nächsten Auslöser.", raw=True)
            self._save()
        self._schedule_manual_end()
        self._notify()

    def _count(self, cover_id: str, kind: str) -> None:
        today = dt_util.now().date().isoformat()
        entry = self.counts.setdefault(cover_id, {"auto": 0, "manual": 0, "auto_today": 0, "manual_today": 0, "day": today})
        if entry.get("day") != today:
            entry.update(auto_today=0, manual_today=0, day=today)
        entry[kind] = entry.get(kind, 0) + 1
        entry[f"{kind}_today"] = entry.get(f"{kind}_today", 0) + 1
        self._save()
        self._notify()

    def count_value(self, cover_id: str) -> int:
        return int(self.counts.get(cover_id, {}).get("auto", 0))

    def count_attrs(self, cover_id: str) -> dict[str, Any]:
        entry = self.counts.get(cover_id, {})
        same_day = entry.get("day") == dt_util.now().date().isoformat()
        return {
            "today": entry.get("auto_today", 0) if same_day else 0,
            "manual_total": entry.get("manual", 0),
            "manual_today": entry.get("manual_today", 0) if same_day else 0,
            "manual_override_until": self.manual_overrides().get(cover_id),
        }
