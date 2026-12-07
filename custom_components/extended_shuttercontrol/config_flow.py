"""Einrichtung und Optionen von Extended ShutterControl.

Grundsaetze:
- Jede Eingabe wird geprueft. Fehler erscheinen am betroffenen Feld mit genauer Ursache.
- Kein Feld ist wirkungslos: Kombinationen, bei denen ein ausgefuelltes Feld nichts bewirken wuerde,
  werden als Fehler gemeldet.
- Unerwartete Fehler (auch beim Aufbau des naechsten Formulars) werden abgefangen, protokolliert und
  mit Ursache im aktuellen Formular angezeigt. "Unknown error occurred" soll nicht mehr auftreten.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector as sel

from . import const as k
from .const import DEFAULTS, DOMAIN, OPTIONAL_KEYS

_LOGGER = logging.getLogger(__name__)

CONF_GO_BACK = "go_back"
_INVALID_STATES = ("unavailable", "unknown")
_INT_KEYS = (
    k.CONF_CLOSE_POSITION, k.CONF_VENT_POSITION, k.CONF_OPEN_POSITION, k.CONF_RESTORE_MINUTES,
    k.CONF_NOTIFY_MINUTES, k.CONF_VACATION_RANDOM_MINUTES, k.CONF_SUNSET_OFFSET, k.CONF_SUNRISE_OFFSET,
    k.CONF_LOCKOUT_DELAY,
)
_STEP_TITLES = {
    "user": "Rollläden und Fenster",
    "covers": "Rollläden und Fenster",
    "evening": "Abend: Schließen",
    "morning": "Morgens öffnen",
    "behavior": "Positionen und Fenster",
    "extras": "Anwesenheit, Pause und Sturm",
}

Errors = dict[str, str]
Placeholders = dict[str, str]


class FormBuildError(Exception):
    """Ein Formular konnte nicht aufgebaut werden."""

    def __init__(self, step_id: str, detail: str) -> None:
        super().__init__(detail)
        self.step_id = step_id
        self.detail = detail


def _describe(err: BaseException) -> str:
    """Fehlertext fuer die Anzeige: Typ und Meldung, ohne geschweifte Klammern."""
    text = f"{type(err).__name__}: {err}" if str(err) else type(err).__name__
    return text.replace("{", "(").replace("}", ")")[:300]


# --------------------------------------------------------------------------- Selektoren
def _num(low: float, high: float, step: float = 1, unit: str | None = None) -> sel.NumberSelector:
    # Home Assistant akzeptiert unit_of_measurement nur als Text; ohne Einheit wird der Schluessel weggelassen.
    config = sel.NumberSelectorConfig(min=low, max=high, step=step, mode=sel.NumberSelectorMode.BOX)
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


def _ent(domain: str | list[str], multiple: bool = False, device_class: str | None = None) -> sel.EntitySelector:
    config = sel.EntitySelectorConfig(domain=domain, multiple=multiple)
    if device_class:
        config["device_class"] = device_class
    return sel.EntitySelector(config)


def _select(options: list[str], *, multiple: bool = False, translation_key: str | None = None) -> sel.SelectSelector:
    config = sel.SelectSelectorConfig(options=options, multiple=multiple, mode=sel.SelectSelectorMode.DROPDOWN)
    if translation_key:
        config["translation_key"] = translation_key
    return sel.SelectSelector(config)


def _sv(d: dict[str, Any], key: str) -> dict[str, Any]:
    return {"suggested_value": d.get(key)}


# --------------------------------------------------------------------------- Formulare
def _covers_schema(d: dict[str, Any], with_name: bool = False) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if with_name:
        fields[vol.Required(CONF_NAME, default=d.get(CONF_NAME, ""))] = str
    fields[vol.Required(k.CONF_COVERS, description=_sv(d, k.CONF_COVERS))] = _ent("cover", True)
    fields[vol.Required(k.CONF_WINDOW_SENSORS, description=_sv(d, k.CONF_WINDOW_SENSORS))] = _ent(
        ["binary_sensor", "sensor"], True
    )
    return vol.Schema(fields)


def _evening_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(k.CONF_WORKDAY_SENSOR, description=_sv(d, k.CONF_WORKDAY_SENSOR)): _ent("binary_sensor"),
            vol.Optional(k.CONF_EVENING_TIME, description=_sv(d, k.CONF_EVENING_TIME)): sel.TimeSelector(),
            vol.Optional(k.CONF_EVENING_TIME_FREE, description=_sv(d, k.CONF_EVENING_TIME_FREE)): sel.TimeSelector(),
            vol.Optional(k.CONF_EVENING_TIME_HELPER, description=_sv(d, k.CONF_EVENING_TIME_HELPER)): _ent("input_datetime"),
            vol.Optional(k.CONF_EVENING_TIME_HELPER_FREE, description=_sv(d, k.CONF_EVENING_TIME_HELPER_FREE)): _ent("input_datetime"),
            vol.Optional(k.CONF_EVENING_SCHEDULE, description=_sv(d, k.CONF_EVENING_SCHEDULE)): _ent("schedule"),
            vol.Optional(k.CONF_EVENING_HELPER, description=_sv(d, k.CONF_EVENING_HELPER)): _ent(
                ["input_boolean", "switch", "binary_sensor"]
            ),
            vol.Required(k.CONF_TRIGGER_SUNSET, default=d[k.CONF_TRIGGER_SUNSET]): sel.BooleanSelector(),
            vol.Required(k.CONF_SUNSET_OFFSET, default=d[k.CONF_SUNSET_OFFSET]): _num(-180, 180, 1, "min"),
            vol.Required(k.CONF_TRIGGER_ELEVATION, default=d[k.CONF_TRIGGER_ELEVATION]): sel.BooleanSelector(),
            vol.Required(k.CONF_ELEVATION, default=d[k.CONF_ELEVATION]): _num(-18, 10, 0.5, "°"),
            vol.Required(k.CONF_TRIGGER_LUX, default=d[k.CONF_TRIGGER_LUX]): sel.BooleanSelector(),
            vol.Optional(k.CONF_LUX_ENTITY, description=_sv(d, k.CONF_LUX_ENTITY)): _ent("sensor", device_class="illuminance"),
            vol.Required(k.CONF_LUX_THRESHOLD, default=d[k.CONF_LUX_THRESHOLD]): _num(1, 1000, 1, "lx"),
            vol.Optional(k.CONF_EARLIEST, description=_sv(d, k.CONF_EARLIEST)): sel.TimeSelector(),
            vol.Optional(k.CONF_EARLIEST_FREE, description=_sv(d, k.CONF_EARLIEST_FREE)): sel.TimeSelector(),
            vol.Optional(k.CONF_LATEST, description=_sv(d, k.CONF_LATEST)): sel.TimeSelector(),
            vol.Optional(k.CONF_LATEST_FREE, description=_sv(d, k.CONF_LATEST_FREE)): sel.TimeSelector(),
        }
    )


def _morning_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(k.CONF_MORNING_ENABLED, default=d[k.CONF_MORNING_ENABLED]): sel.BooleanSelector(),
            vol.Optional(k.CONF_MORNING_TIME, description=_sv(d, k.CONF_MORNING_TIME)): sel.TimeSelector(),
            vol.Optional(k.CONF_MORNING_TIME_FREE, description=_sv(d, k.CONF_MORNING_TIME_FREE)): sel.TimeSelector(),
            vol.Optional(k.CONF_MORNING_TIME_HELPER, description=_sv(d, k.CONF_MORNING_TIME_HELPER)): _ent("input_datetime"),
            vol.Optional(k.CONF_MORNING_TIME_HELPER_FREE, description=_sv(d, k.CONF_MORNING_TIME_HELPER_FREE)): _ent("input_datetime"),
            vol.Optional(k.CONF_MORNING_SCHEDULE, description=_sv(d, k.CONF_MORNING_SCHEDULE)): _ent("schedule"),
            vol.Required(k.CONF_MORNING_HELPER_OFF, default=d[k.CONF_MORNING_HELPER_OFF]): sel.BooleanSelector(),
            vol.Required(k.CONF_MORNING_SUNRISE, default=d[k.CONF_MORNING_SUNRISE]): sel.BooleanSelector(),
            vol.Required(k.CONF_SUNRISE_OFFSET, default=d[k.CONF_SUNRISE_OFFSET]): _num(-180, 180, 1, "min"),
            vol.Optional(k.CONF_MORNING_EARLIEST, description=_sv(d, k.CONF_MORNING_EARLIEST)): sel.TimeSelector(),
            vol.Optional(k.CONF_MORNING_EARLIEST_FREE, description=_sv(d, k.CONF_MORNING_EARLIEST_FREE)): sel.TimeSelector(),
            vol.Required(k.CONF_MORNING_ONLY_IF_CLOSED, default=d[k.CONF_MORNING_ONLY_IF_CLOSED]): sel.BooleanSelector(),
        }
    )


def _behavior_schema(d: dict[str, Any], notify_options: list[str]) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(k.CONF_CLOSE_POSITION, default=d[k.CONF_CLOSE_POSITION]): _num(0, 100, 1, "%"),
        vol.Required(k.CONF_VENT_POSITION, default=d[k.CONF_VENT_POSITION]): _num(0, 100, 1, "%"),
        vol.Required(k.CONF_OPEN_POSITION, default=d[k.CONF_OPEN_POSITION]): _num(0, 100, 1, "%"),
        vol.Required(k.CONF_WINDOW_FOLLOW, default=d[k.CONF_WINDOW_FOLLOW]): sel.BooleanSelector(),
        vol.Required(k.CONF_OPEN_AS_TILT, default=d[k.CONF_OPEN_AS_TILT]): sel.BooleanSelector(),
        vol.Required(k.CONF_RESTORE_MINUTES, default=d[k.CONF_RESTORE_MINUTES]): _num(0, 1440, 1, "min"),
        vol.Required(k.CONF_LOCKOUT_DELAY, default=d[k.CONF_LOCKOUT_DELAY]): _num(0, 300, 1, "s"),
        vol.Required(k.CONF_GNAT_MODE, default=d[k.CONF_GNAT_MODE]): sel.BooleanSelector(),
        vol.Optional(k.CONF_GNAT_EXCLUDE, description=_sv(d, k.CONF_GNAT_EXCLUDE)): _ent("light", True),
        vol.Required(k.CONF_NOTIFY_MINUTES, default=d[k.CONF_NOTIFY_MINUTES]): _num(0, 240, 1, "min"),
    }
    if notify_options:
        # Bereits gespeicherte Geraete, die es nicht mehr gibt, bleiben sichtbar, damit sie abgewaehlt werden koennen.
        known = sorted(set(notify_options) | set(d.get(k.CONF_NOTIFY_TARGETS) or []))
        fields[vol.Optional(k.CONF_NOTIFY_TARGETS, description=_sv(d, k.CONF_NOTIFY_TARGETS))] = _select(known, multiple=True)
    return vol.Schema(fields)


def _extras_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(k.CONF_PRESENCE_ENTITIES, description=_sv(d, k.CONF_PRESENCE_ENTITIES)): _ent(
                ["person", "device_tracker"], True
            ),
            vol.Required(k.CONF_AWAY_AS_VACATION, default=d[k.CONF_AWAY_AS_VACATION]): sel.BooleanSelector(),
            vol.Required(k.CONF_VACATION_RANDOM_MINUTES, default=d[k.CONF_VACATION_RANDOM_MINUTES]): _num(0, 180, 1, "min"),
            vol.Optional(k.CONF_PAUSE_ENTITIES, description=_sv(d, k.CONF_PAUSE_ENTITIES)): _ent("input_boolean", True),
            vol.Required(k.CONF_PAUSE_MODE, default=d[k.CONF_PAUSE_MODE]): _select(["on", "off"], translation_key="pause_mode"),
            vol.Optional(k.CONF_WIND_ENTITY, description=_sv(d, k.CONF_WIND_ENTITY)): _ent(["sensor", "weather"]),
            vol.Required(k.CONF_WIND_THRESHOLD, default=d[k.CONF_WIND_THRESHOLD]): _num(1, 300, 1),
            vol.Required(k.CONF_STORM_MODE, default=d[k.CONF_STORM_MODE]): _select(["raise", "close"], translation_key="storm_mode"),
        }
    )


def _preflight(schema: vol.Schema) -> None:
    """Formular so serialisieren, wie Home Assistant es an die Oberflaeche schickt.

    Fehler wuerden sonst erst nach unserem Code auftreten und als "Unknown error occurred" enden.
    """
    try:
        import voluptuous_serialize
        from homeassistant.helpers import config_validation as cv
    except ImportError:  # pragma: no cover - in Home Assistant immer vorhanden
        return
    voluptuous_serialize.convert(schema, custom_serializer=cv.custom_serializer)


# --------------------------------------------------------------------------- Ablauf
class _SettingsMixin:
    """Gemeinsame Schritte, Pruefungen und Fehlerbehandlung fuer Einrichtung und Optionen."""

    hass: Any
    _data: dict[str, Any]
    _depth = 0

    # ---- Werte
    def _merged(self, step_id: str, values: dict[str, Any] | None) -> dict[str, Any]:
        merged = {**DEFAULTS, **self._data}
        if values is not None:
            for key in OPTIONAL_KEYS.get(step_id, ()):  # geleerte Felder nicht mit altem Wert fuellen
                merged.pop(key, None)
            merged.update(values)
        return merged

    def _store(self, step_id: str, values: dict[str, Any]) -> None:
        clean = dict(values)
        for key in _INT_KEYS:
            if key in clean:
                clean[key] = int(round(float(clean[key])))
        self._data.update(clean)
        for key in OPTIONAL_KEYS.get(step_id, ()):
            if key not in clean:
                self._data.pop(key, None)

    # ---- Navigation (in Unterklassen ueberschrieben)
    def _can_go_back(self, step_id: str) -> bool:
        return False

    async def _go_back(self, step_id: str):  # pragma: no cover
        raise NotImplementedError

    async def _after(self, step_id: str):  # pragma: no cover
        raise NotImplementedError

    # ---- Kern: Formular anzeigen, pruefen, speichern, weiter
    async def _section(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        schema_fn: Callable[[dict[str, Any]], vol.Schema],
        validator: Callable[[dict[str, Any]], tuple[Errors, Placeholders]] | None = None,
    ):
        self._depth += 1
        try:
            return await self._handle(step_id, user_input, schema_fn, validator)
        except FormBuildError as err:
            if self._depth > 1:
                raise  # der aufrufende Schritt zeigt den Fehler in seinem Formular an
            return self.async_abort(  # type: ignore[attr-defined]
                reason="form_build_failed",
                description_placeholders={"step": _STEP_TITLES.get(err.step_id, err.step_id), "error": err.detail},
            )
        finally:
            self._depth -= 1

    async def _handle(self, step_id, user_input, schema_fn, validator):
        can_back = self._can_go_back(step_id)
        errors: Errors = {}
        placeholders: Placeholders = {}
        values: dict[str, Any] | None = None
        if user_input is not None:
            values = {key: val for key, val in user_input.items() if key != CONF_GO_BACK}
            go_back = can_back and bool(user_input.get(CONF_GO_BACK))
            if not go_back and validator is not None:
                try:
                    errors, placeholders = validator(values)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("Pruefung im Schritt %s fehlgeschlagen", step_id)
                    errors, placeholders = {"base": "unknown"}, {"error": _describe(err)}
            if not errors:
                try:
                    self._store(step_id, values)
                    return await (self._go_back(step_id) if go_back else self._after(step_id))
                except FormBuildError as err:
                    errors = {"base": "next_step_failed"}
                    placeholders = {"step": _STEP_TITLES.get(err.step_id, err.step_id), "error": err.detail}
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("Schritt %s konnte nicht abgeschlossen werden", step_id)
                    errors, placeholders = {"base": "unknown"}, {"error": _describe(err)}
        return self._render(step_id, schema_fn, values, errors, placeholders, can_back)

    def _render(self, step_id, schema_fn, values, errors, placeholders, can_back):
        try:
            schema = schema_fn(self._merged(step_id, values))
            if can_back:
                schema = schema.extend({vol.Optional(CONF_GO_BACK, default=False): sel.BooleanSelector()})
            _preflight(schema)
        except Exception as err:
            _LOGGER.exception("Formular %s konnte nicht aufgebaut werden", step_id)
            raise FormBuildError(step_id, _describe(err)) from err
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=step_id,
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders or None,
        )

    # ---- Hilfen fuer Pruefungen
    def _notify_options(self) -> list[str]:
        """Notify-Dienste der Companion-App. Darf nie scheitern."""
        try:
            services = self.hass.services.async_services_for_domain("notify")
            return sorted(str(name) for name in services if str(name).startswith("mobile_app_"))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Notify-Dienste nicht lesbar", exc_info=True)
            return []

    def _known(self, entity_id: str) -> bool:
        if self.hass.states.get(entity_id) is not None:
            return True
        return er.async_get(self.hass).async_get(entity_id) is not None

    def _check_entities(self, values: dict[str, Any], keys: tuple[str, ...], errors: Errors, missing: list[str]) -> None:
        for key in keys:
            raw = values.get(key)
            ids = raw if isinstance(raw, list) else ([raw] if raw else [])
            gone = [e for e in ids if not self._known(e)]
            if gone and key not in errors:
                errors[key] = "entity_not_found"
                missing.extend(gone)

    def _check_time_helper(self, values: dict[str, Any], key: str, errors: Errors) -> None:
        entity_id = values.get(key)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or key in errors:
            return
        if not state.attributes.get("has_time", False):
            errors[key] = "helper_no_time"
        elif state.attributes.get("has_date", False):
            errors[key] = "helper_has_date"

    @staticmethod
    def _finish(errors: Errors, missing: list[str]) -> tuple[Errors, Placeholders]:
        return errors, ({"missing": ", ".join(missing)} if missing else {})

    # ---- Pruefungen je Schritt
    def _val_covers(self, values: dict[str, Any]) -> tuple[Errors, Placeholders]:
        errors: Errors = {}
        missing: list[str] = []
        if CONF_NAME in values and not str(values[CONF_NAME]).strip():
            errors[CONF_NAME] = "name_required"
        if not values.get(k.CONF_COVERS):
            errors[k.CONF_COVERS] = "covers_required"
        if not values.get(k.CONF_WINDOW_SENSORS):
            errors[k.CONF_WINDOW_SENSORS] = "windows_required"
        self._check_entities(values, (k.CONF_COVERS, k.CONF_WINDOW_SENSORS), errors, missing)
        return self._finish(errors, missing)

    def _check_workday_sensor(self, values: dict[str, Any], errors: Errors) -> None:
        sensor = values.get(k.CONF_WORKDAY_SENSOR)
        entry = er.async_get(self.hass).async_get(sensor) if sensor else None
        if entry is not None and getattr(entry, "platform", "workday") != "workday" and k.CONF_WORKDAY_SENSOR not in errors:
            errors[k.CONF_WORKDAY_SENSOR] = "not_workday_sensor"

    def _val_evening(self, values: dict[str, Any]) -> tuple[Errors, Placeholders]:
        errors: Errors = {}
        missing: list[str] = []
        has_workday = bool(values.get(k.CONF_WORKDAY_SENSOR))
        free_keys = (k.CONF_EVENING_TIME_FREE, k.CONF_EVENING_TIME_HELPER_FREE, k.CONF_EARLIEST_FREE, k.CONF_LATEST_FREE)
        if not has_workday:
            for key in free_keys:
                if values.get(key):
                    errors[key] = "free_needs_workday"
            morning_free = (k.CONF_MORNING_TIME_FREE, k.CONF_MORNING_TIME_HELPER_FREE, k.CONF_MORNING_EARLIEST_FREE)
            if self._data.get(k.CONF_MORNING_ENABLED) and any(self._data.get(key) for key in morning_free):
                errors[k.CONF_WORKDAY_SENSOR] = "workday_needed_for_morning"
        dynamic = values.get(k.CONF_TRIGGER_SUNSET) or values.get(k.CONF_TRIGGER_ELEVATION) or values.get(k.CONF_TRIGGER_LUX)
        fixed = any(values.get(key) for key in (
            k.CONF_EVENING_TIME, k.CONF_EVENING_TIME_HELPER, k.CONF_EVENING_SCHEDULE, k.CONF_EVENING_HELPER,
            k.CONF_EVENING_TIME_FREE, k.CONF_EVENING_TIME_HELPER_FREE))
        if not (dynamic or fixed):
            errors["base"] = "no_evening_trigger"
        if values.get(k.CONF_TRIGGER_LUX) and not values.get(k.CONF_LUX_ENTITY):
            errors[k.CONF_LUX_ENTITY] = "lux_entity_required"
        elif values.get(k.CONF_LUX_ENTITY) and not values.get(k.CONF_TRIGGER_LUX):
            errors[k.CONF_LUX_ENTITY] = "lux_entity_without_trigger"
        for early_key, late_key in ((k.CONF_EARLIEST, k.CONF_LATEST), (k.CONF_EARLIEST_FREE, k.CONF_LATEST_FREE)):
            early, late = values.get(early_key), values.get(late_key)
            if (early or late) and not dynamic:
                errors.setdefault(early_key if early else late_key, "limit_needs_dynamic")
            elif early and late and late <= early:
                errors.setdefault(late_key, "latest_before_earliest")
        if (
            not values.get(k.CONF_EVENING_HELPER)
            and self._data.get(k.CONF_MORNING_ENABLED)
            and self._data.get(k.CONF_MORNING_HELPER_OFF)
        ):
            errors[k.CONF_EVENING_HELPER] = "helper_needed_for_morning"
        self._check_entities(values, (k.CONF_WORKDAY_SENSOR, k.CONF_EVENING_TIME_HELPER, k.CONF_EVENING_TIME_HELPER_FREE,
                                      k.CONF_EVENING_SCHEDULE, k.CONF_EVENING_HELPER, k.CONF_LUX_ENTITY), errors, missing)
        self._check_workday_sensor(values, errors)
        self._check_time_helper(values, k.CONF_EVENING_TIME_HELPER, errors)
        self._check_time_helper(values, k.CONF_EVENING_TIME_HELPER_FREE, errors)
        return self._finish(errors, missing)

    def _val_morning(self, values: dict[str, Any]) -> tuple[Errors, Placeholders]:
        errors: Errors = {}
        missing: list[str] = []
        if values.get(k.CONF_MORNING_ENABLED):
            triggers = (k.CONF_MORNING_TIME, k.CONF_MORNING_TIME_FREE, k.CONF_MORNING_TIME_HELPER,
                        k.CONF_MORNING_TIME_HELPER_FREE, k.CONF_MORNING_SCHEDULE, k.CONF_MORNING_HELPER_OFF,
                        k.CONF_MORNING_SUNRISE)
            if not any(values.get(key) for key in triggers):
                errors["base"] = "no_morning_trigger"
            if values.get(k.CONF_MORNING_HELPER_OFF) and not self._data.get(k.CONF_EVENING_HELPER):
                errors[k.CONF_MORNING_HELPER_OFF] = "helper_off_needs_helper"
            if not self._data.get(k.CONF_WORKDAY_SENSOR):
                for key in (k.CONF_MORNING_TIME_FREE, k.CONF_MORNING_TIME_HELPER_FREE, k.CONF_MORNING_EARLIEST_FREE):
                    if values.get(key):
                        errors[key] = "free_needs_workday"
            for key in (k.CONF_MORNING_EARLIEST, k.CONF_MORNING_EARLIEST_FREE):
                if values.get(key) and not values.get(k.CONF_MORNING_SUNRISE):
                    errors.setdefault(key, "limit_needs_sunrise")
        self._check_entities(values, (k.CONF_MORNING_TIME_HELPER, k.CONF_MORNING_TIME_HELPER_FREE,
                                      k.CONF_MORNING_SCHEDULE), errors, missing)
        self._check_time_helper(values, k.CONF_MORNING_TIME_HELPER, errors)
        self._check_time_helper(values, k.CONF_MORNING_TIME_HELPER_FREE, errors)
        return self._finish(errors, missing)

    def _val_behavior(self, values: dict[str, Any]) -> tuple[Errors, Placeholders]:
        errors: Errors = {}
        missing: list[str] = []
        close = float(values.get(k.CONF_CLOSE_POSITION, 0))
        vent = float(values.get(k.CONF_VENT_POSITION, 0))
        open_ = float(values.get(k.CONF_OPEN_POSITION, 100))
        if vent < close:
            errors[k.CONF_VENT_POSITION] = "vent_below_close"
        if open_ <= close:
            errors[k.CONF_OPEN_POSITION] = "open_not_above_close"
        elif open_ < vent:
            errors[k.CONF_OPEN_POSITION] = "open_below_vent"
        minutes = float(values.get(k.CONF_NOTIFY_MINUTES, 0))
        targets = values.get(k.CONF_NOTIFY_TARGETS) or []
        if minutes > 0 and not self._notify_options():
            errors[k.CONF_NOTIFY_MINUTES] = "no_mobile_app"
        elif minutes > 0 and not targets:
            errors[k.CONF_NOTIFY_TARGETS] = "notify_targets_required"
        elif targets and minutes <= 0:
            errors[k.CONF_NOTIFY_MINUTES] = "notify_minutes_required"
        if values.get(k.CONF_GNAT_EXCLUDE) and not values.get(k.CONF_GNAT_MODE):
            errors[k.CONF_GNAT_EXCLUDE] = "gnat_exclude_without_mode"
        if float(values.get(k.CONF_RESTORE_MINUTES, 0)) > 0 and not values.get(k.CONF_WINDOW_FOLLOW):
            errors[k.CONF_RESTORE_MINUTES] = "restore_without_follow"
        if values.get(k.CONF_OPEN_AS_TILT) and not values.get(k.CONF_WINDOW_FOLLOW):
            errors[k.CONF_OPEN_AS_TILT] = "tilt_without_follow"
        self._check_entities(values, (k.CONF_GNAT_EXCLUDE,), errors, missing)
        return self._finish(errors, missing)

    def _val_extras(self, values: dict[str, Any]) -> tuple[Errors, Placeholders]:
        errors: Errors = {}
        missing: list[str] = []
        self._check_entities(values, (k.CONF_PRESENCE_ENTITIES, k.CONF_PAUSE_ENTITIES, k.CONF_WIND_ENTITY),
                             errors, missing)
        wind = values.get(k.CONF_WIND_ENTITY)
        state = self.hass.states.get(wind) if wind else None
        if state is not None and state.state not in _INVALID_STATES and k.CONF_WIND_ENTITY not in errors:
            if wind.startswith("weather."):
                if state.attributes.get("wind_speed") is None:
                    errors[k.CONF_WIND_ENTITY] = "wind_no_speed"
            else:
                try:
                    float(state.state)
                except (TypeError, ValueError):
                    errors[k.CONF_WIND_ENTITY] = "wind_not_numeric"
        return self._finish(errors, missing)

    # ---- Schritte
    async def async_step_evening(self, user_input: dict[str, Any] | None = None):
        return await self._section("evening", user_input, _evening_schema, self._val_evening)

    async def async_step_morning(self, user_input: dict[str, Any] | None = None):
        return await self._section("morning", user_input, _morning_schema, self._val_morning)

    async def async_step_behavior(self, user_input: dict[str, Any] | None = None):
        return await self._section(
            "behavior", user_input, lambda d: _behavior_schema(d, self._notify_options()), self._val_behavior
        )

    async def async_step_extras(self, user_input: dict[str, Any] | None = None):
        return await self._section("extras", user_input, _extras_schema, self._val_extras)


class ExtendedShutterControlConfigFlow(_SettingsMixin, ConfigFlow, domain=DOMAIN):
    """Neue Rollladengruppe anlegen."""

    VERSION = 3
    _NEXT = {"user": "evening", "evening": "morning", "morning": "behavior", "behavior": "extras"}
    _PREV = {"evening": "user", "morning": "evening", "behavior": "morning", "extras": "behavior"}

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._name = "Rollladensteuerung"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Schritt 1: Name, Rolllaeden und Fensterkontakte (alles Pflicht)."""
        return await self._section(
            "user",
            user_input,
            lambda d: _covers_schema({**d, CONF_NAME: d.get(CONF_NAME, self._name)}, with_name=True),
            self._val_covers,
        )

    def _store(self, step_id: str, values: dict[str, Any]) -> None:
        values = dict(values)
        if step_id == "user":
            self._name = str(values.pop(CONF_NAME)).strip()
        super()._store(step_id, values)

    def _merged(self, step_id: str, values: dict[str, Any] | None) -> dict[str, Any]:
        merged = super()._merged(step_id, values)
        if step_id == "user" and (values is None or CONF_NAME not in values):
            merged[CONF_NAME] = self._name
        return merged

    def _can_go_back(self, step_id: str) -> bool:
        return step_id in self._PREV

    async def _go_back(self, step_id: str) -> ConfigFlowResult:
        return await getattr(self, f"async_step_{self._PREV[step_id]}")()

    async def _after(self, step_id: str) -> ConfigFlowResult:
        nxt = self._NEXT.get(step_id)
        if nxt:
            return await getattr(self, f"async_step_{nxt}")()
        return self.async_create_entry(title=self._name, data={}, options=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ExtendedShutterControlOptionsFlow()


class ExtendedShutterControlOptionsFlow(_SettingsMixin, OptionsFlow):
    """Einstellungen abschnittsweise aendern."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        self._data = dict(self.config_entry.options)
        return self.async_show_menu(step_id="init", menu_options=["covers", "evening", "morning", "behavior", "extras"])

    async def async_step_covers(self, user_input: dict[str, Any] | None = None):
        return await self._section("covers", user_input, _covers_schema, self._val_covers)

    async def _after(self, step_id: str):
        return self.async_create_entry(data=self._data)
