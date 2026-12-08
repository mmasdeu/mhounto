"""Esquema SQLite.

Principi: la còpia sense pèrdua és el JSON/FIT en brut (columnes `raw` i
fitxers a `raw/`). Les columnes tipades són derivades, en unitats habituals,
i es poden regenerar (`mhounto reparse`).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS workouts (
    key               TEXT PRIMARY KEY,
    start_ms          INTEGER NOT NULL,
    stop_ms           INTEGER,
    tz_offset_min     INTEGER,
    activity_id       INTEGER,
    total_time_s      REAL,
    distance_m        REAL,
    ascent_m          REAL,
    descent_m         REAL,
    avg_hr            REAL,
    max_hr            REAL,
    energy_kcal       REAL,
    steps             INTEGER,
    recovery_time_s   INTEGER,
    min_alt_m         REAL,
    max_alt_m         REAL,
    avg_speed_ms      REAL,
    tss               REAL,
    pte               REAL,            -- efecte d'entrenament (SummaryExtension)
    peak_epoc         REAL,
    feeling           INTEGER,
    vo2max            REAL,            -- FitnessExtension
    last_modified_ms  INTEGER,
    deleted           INTEGER NOT NULL DEFAULT 0,
    raw               TEXT NOT NULL,
    sml_status        TEXT,            -- NULL (pendent), ok, error:<msg>
    fit_status        TEXT,
    detail_synced_mod INTEGER,         -- last_modified_ms quan es va baixar SML/FIT
    first_seen_utc    TEXT NOT NULL,
    updated_utc       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workouts_start ON workouts(start_ms);

CREATE TABLE IF NOT EXISTS workout_samples (
    key        TEXT NOT NULL,
    t          INTEGER NOT NULL,       -- segons UTC
    hr         REAL,                   -- bpm
    altitude   REAL,                   -- m (baromètrica)
    speed      REAL,                   -- m/s
    distance   REAL,                   -- m
    cadence    REAL,                   -- passes o rpm per minut
    power      REAL,                   -- W
    temperature REAL,                  -- °C
    vspeed     REAL,                   -- m/s
    pressure   REAL,                   -- hPa (absoluta)
    sea_level_pressure REAL,           -- hPa
    lat        REAL,                   -- graus
    lon        REAL,                   -- graus
    gps_altitude REAL,                 -- m
    ehpe       REAL,                   -- m
    PRIMARY KEY (key, t)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS workout_events (
    key   TEXT NOT NULL,
    t_ms  INTEGER NOT NULL,
    kind  TEXT,
    raw   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workout_events_key ON workout_events(key);

CREATE TABLE IF NOT EXISTS wellness_activity (
    ts_ms      INTEGER PRIMARY KEY,
    local_ts   TEXT NOT NULL,          -- ISO amb desfasament local
    hr         REAL,                   -- bpm
    steps      INTEGER,
    energy_kcal REAL,
    raw        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wellness_recovery (
    ts_ms      INTEGER PRIMARY KEY,
    local_ts   TEXT NOT NULL,
    balance    REAL,                   -- 0..1
    stress_state INTEGER,
    raw        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wellness_sleep (
    ts_ms      INTEGER PRIMARY KEY,
    local_ts   TEXT NOT NULL,
    duration_s REAL,
    deep_s     REAL,
    hr_avg     REAL,                   -- bpm
    hr_min     REAL,                   -- bpm
    quality    REAL,                   -- 0..1
    raw        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wellness_sleepstages (
    ts_ms      INTEGER PRIMARY KEY,
    local_ts   TEXT NOT NULL,
    raw        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    status      TEXT,                  -- ok, partial, auth_expired, error
    message     TEXT,
    stats       TEXT
);
"""


SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS best_efforts (
    key        TEXT NOT NULL,
    distance_m REAL NOT NULL,
    time_s     REAL NOT NULL,
    t_start    REAL,
    PRIMARY KEY (key, distance_m)
) WITHOUT ROWID;

-- Registre de totes les escriptures fetes al compte de Suunto des del tauler.
CREATE TABLE IF NOT EXISTS audit_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc   TEXT NOT NULL,
    action   TEXT NOT NULL,
    target   TEXT,
    params   TEXT,
    result   TEXT NOT NULL,
    detail   TEXT
);
"""


SCHEMA_V3 = """
-- Derivades (es regeneren amb `mhounto analyze`)
CREATE TABLE IF NOT EXISTS mean_max (
    key        TEXT NOT NULL,
    metric     TEXT NOT NULL,          -- hr (bpm), speed (m/s), gap (m/s)
    duration_s INTEGER NOT NULL,
    value      REAL NOT NULL,
    PRIMARY KEY (key, metric, duration_s)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS climbs (
    key         TEXT NOT NULL,
    t_start     REAL NOT NULL,
    t_end       REAL NOT NULL,
    gain_m      REAL NOT NULL,
    duration_s  REAL,
    distance_m  REAL,
    vam_m_h     REAL,
    alt_start   REAL,
    alt_end     REAL,
    PRIMARY KEY (key, t_start)
) WITHOUT ROWID;

-- Dades locals de l'usuari (mai s'envien a Suunto)
CREATE TABLE IF NOT EXISTS workout_notes (
    key         TEXT PRIMARY KEY,
    note        TEXT,
    tags        TEXT,                  -- JSON: llista d'etiquetes
    exclude_records INTEGER NOT NULL DEFAULT 0,
    updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gear (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    kind        TEXT,                  -- sabatilles, bicicleta, esquís...
    families    TEXT,                  -- JSON: famílies a les quals s'assigna per defecte
    since_day   TEXT,                  -- assignació per defecte a partir d'aquest dia
    retired_day TEXT,
    start_km    REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS workout_gear (
    key     TEXT NOT NULL,
    gear_id INTEGER NOT NULL REFERENCES gear(id) ON DELETE CASCADE,
    PRIMARY KEY (key, gear_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS day_notes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    day_from  TEXT NOT NULL,
    day_to    TEXT NOT NULL,
    kind      TEXT NOT NULL,           -- Malaltia, Lesió, Viatge, Descans, Altres
    note      TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                -- JSON
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    con = sqlite3.connect(path, timeout=30)
    if new:
        path.chmod(0o600)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA synchronous=NORMAL")
    migrate(con)
    return con


def migrate(con: sqlite3.Connection) -> None:
    v = con.execute("PRAGMA user_version").fetchone()[0]
    if v < 1:
        con.executescript(SCHEMA)
    if v < 2:
        con.executescript(SCHEMA_V2)
    if v < 3:
        con.executescript(SCHEMA_V3)
    if v < SCHEMA_VERSION:
        con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        con.commit()


def connect_readonly(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    return con
