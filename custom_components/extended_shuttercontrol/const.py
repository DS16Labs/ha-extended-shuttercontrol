"""Konstanten fuer Extended ShutterControl."""
from __future__ import annotations

DOMAIN = "extended_shuttercontrol"
VERSION = "1.5.1"
PUBLISHER = "DS16Labs"
EVENT_FINISHED = f"{DOMAIN}_finished"
EVENT_STORM = f"{DOMAIN}_storm"

PHASE_EVENING = "evening"
PHASE_MORNING = "morning"

# Rollllaeden und Fenster
CONF_COVERS = "covers"
CONF_WINDOW_SENSORS = "window_sensors"

# Tagesart: Workday-Sensor (aus = Wochenende oder Feiertag)
CONF_WORKDAY_SENSOR = "workday_sensor"

# Abend: Ausloeser
CONF_EVENING_TIME = "evening_time"
CONF_EVENING_TIME_HELPER = "evening_time_helper"
CONF_EVENING_TIME_FREE = "evening_time_free"
CONF_EVENING_TIME_HELPER_FREE = "evening_time_helper_free"
CONF_EVENING_SCHEDULE = "evening_schedule"
CONF_EVENING_HELPER = "evening_helper"
CONF_TRIGGER_SUNSET = "trigger_sunset"
CONF_SUNSET_OFFSET = "sunset_offset"
CONF_TRIGGER_ELEVATION = "trigger_elevation"
CONF_ELEVATION = "elevation"
CONF_TRIGGER_LUX = "trigger_lux"
CONF_LUX_ENTITY = "lux_entity"
CONF_LUX_THRESHOLD = "lux_threshold"
CONF_EARLIEST = "earliest"
CONF_LATEST = "latest"
CONF_EARLIEST_FREE = "earliest_free"
CONF_LATEST_FREE = "latest_free"

# Morgen
CONF_MORNING_ENABLED = "morning_enabled"
CONF_MORNING_TIME = "morning_time"
CONF_MORNING_TIME_HELPER = "morning_time_helper"
CONF_MORNING_TIME_FREE = "morning_time_free"
CONF_MORNING_TIME_HELPER_FREE = "morning_time_helper_free"
CONF_MORNING_SCHEDULE = "morning_schedule"
CONF_MORNING_HELPER_OFF = "morning_helper_off"
CONF_MORNING_SUNRISE = "morning_sunrise"
CONF_SUNRISE_OFFSET = "sunrise_offset"
CONF_MORNING_EARLIEST = "morning_earliest"
CONF_MORNING_EARLIEST_FREE = "morning_earliest_free"
CONF_MORNING_ONLY_IF_CLOSED = "morning_only_if_closed"

# Positionen und Fenster
CONF_CLOSE_POSITION = "close_position"
CONF_VENT_POSITION = "vent_position"
CONF_OPEN_POSITION = "open_position"
CONF_OPEN_AS_TILT = "open_as_tilt"
CONF_WINDOW_FOLLOW = "window_follow"
CONF_RESTORE_MINUTES = "restore_minutes"
CONF_LOCKOUT_DELAY = "lockout_delay"
CONF_MANUAL_MINUTES = "manual_minutes"
CONF_COVER_POSITIONS = "cover_positions"  # {cover: {"close"|"vent"|"open": int}}

# Eintragstyp Zentrale Steuerung (entry.data)
DATA_CENTRAL = "central"
POS_KEYS = ("close", "vent", "open")
CONF_GNAT_MODE = "gnat_mode"
CONF_GNAT_EXCLUDE = "gnat_exclude"
CONF_NOTIFY_MINUTES = "notify_minutes"
CONF_NOTIFY_TARGETS = "notify_targets"

# Anwesenheit, Pause, Sturm
CONF_PRESENCE_ENTITIES = "presence_entities"
CONF_AWAY_AS_VACATION = "away_as_vacation"
CONF_VACATION_RANDOM_MINUTES = "vacation_random_minutes"
CONF_PAUSE_ENTITIES = "pause_entities"
CONF_PAUSE_MODE = "pause_mode"
CONF_WIND_ENTITY = "wind_entity"
CONF_WIND_THRESHOLD = "wind_threshold"
CONF_STORM_MODE = "storm_mode"

DEFAULTS: dict = {
    CONF_TRIGGER_SUNSET: True,
    CONF_SUNSET_OFFSET: 0,
    CONF_TRIGGER_ELEVATION: False,
    CONF_ELEVATION: -3.0,
    CONF_TRIGGER_LUX: False,
    CONF_LUX_THRESHOLD: 20,
    CONF_MORNING_ENABLED: False,
    CONF_MORNING_HELPER_OFF: False,
    CONF_MORNING_SUNRISE: False,
    CONF_SUNRISE_OFFSET: 0,
    CONF_MORNING_ONLY_IF_CLOSED: True,
    CONF_CLOSE_POSITION: 0,
    CONF_VENT_POSITION: 30,
    CONF_OPEN_POSITION: 100,
    CONF_OPEN_AS_TILT: False,
    CONF_WINDOW_FOLLOW: True,
    CONF_RESTORE_MINUTES: 0,
    CONF_LOCKOUT_DELAY: 10,
    CONF_MANUAL_MINUTES: 0,
    CONF_GNAT_MODE: False,
    CONF_NOTIFY_MINUTES: 0,
    CONF_AWAY_AS_VACATION: True,
    CONF_VACATION_RANDOM_MINUTES: 20,
    CONF_PAUSE_MODE: "on",
    CONF_WIND_THRESHOLD: 50,
    CONF_STORM_MODE: "raise",
}

OPTIONAL_KEYS = {
    "covers": (),
    "evening": (
        CONF_WORKDAY_SENSOR, CONF_EVENING_TIME, CONF_EVENING_TIME_FREE, CONF_EVENING_TIME_HELPER,
        CONF_EVENING_TIME_HELPER_FREE, CONF_EVENING_SCHEDULE, CONF_EVENING_HELPER, CONF_LUX_ENTITY,
        CONF_EARLIEST, CONF_EARLIEST_FREE, CONF_LATEST, CONF_LATEST_FREE,
    ),
    "morning": (
        CONF_MORNING_TIME, CONF_MORNING_TIME_FREE, CONF_MORNING_TIME_HELPER, CONF_MORNING_TIME_HELPER_FREE,
        CONF_MORNING_SCHEDULE, CONF_MORNING_EARLIEST, CONF_MORNING_EARLIEST_FREE,
    ),
    "behavior": (CONF_GNAT_EXCLUDE, CONF_NOTIFY_TARGETS),
    "extras": (CONF_PRESENCE_ENTITIES, CONF_PAUSE_ENTITIES, CONF_WIND_ENTITY),
}

STATUS_INACTIVE = "inactive"
STATUS_IDLE = "idle"
STATUS_WAITING = "waiting"
STATUS_RUNNING = "running"
STATUS_PAUSED = "paused"
STATUS_STORM = "storm"
STATUS_LOCKOUT = "lockout"
STATUSES = [STATUS_INACTIVE, STATUS_IDLE, STATUS_WAITING, STATUS_RUNNING, STATUS_PAUSED, STATUS_STORM, STATUS_LOCKOUT]
