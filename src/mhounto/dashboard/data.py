"""Consultes per al tauler (connexió només de lectura). Hores en temps local."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..activity_types import activity_label, activity_name
from ..db import connect_readonly
from .theme import MAX_CATEGORIES, family_of


def _q(db: Path, sql: str, params: tuple = ()) -> pd.DataFrame:
    con = connect_readonly(db)
    try:
        return pd.read_sql_query(sql, con, params=params)
    finally:
        con.close()


def _local_from_iso(s: pd.Series) -> pd.Series:
    # "2026-12-05T22:10:00+02:00" -> hora local de paret, sense zona
    return pd.to_datetime(s.str.slice(0, 19), format="%Y-%m-%dT%H:%M:%S", errors="coerce")


def workouts(db: Path) -> pd.DataFrame:
    df = _q(db, """SELECT key, start_ms, tz_offset_min, activity_id, total_time_s, distance_m, ascent_m,
                          descent_m, avg_hr, max_hr, energy_kcal, steps, recovery_time_s, tss, pte, min_alt_m, max_alt_m,
                          peak_epoc, feeling, vo2max, sml_status
                   FROM workouts WHERE deleted=0 ORDER BY start_ms DESC""")
    if df.empty:
        return df
    off = df["tz_offset_min"].fillna(0).astype("int64") * 60_000
    df["start"] = pd.to_datetime(df["start_ms"] + off, unit="ms")
    df["activitat"] = df["activity_id"].map(activity_label)
    df["tipus"] = df["activity_id"].map(activity_name)  # identificador intern, independent de l'idioma
    df["familia"] = df["activity_id"].map(lambda a: family_of(activity_name(a)))
    top = df["activitat"].value_counts().index[:MAX_CATEGORIES]
    df["grup"] = df["activitat"].where(df["activitat"].isin(top), "Altres")
    df["hores"] = df["total_time_s"] / 3600
    df["km"] = df["distance_m"] / 1000
    return df


def activity_order(df: pd.DataFrame) -> list[str]:
    """Activitats per freqüència sobre TOT l'historial (estabilitza els colors)."""
    return list(df["activitat"].value_counts().index)


def samples(db: Path, key: str) -> pd.DataFrame:
    df = _q(db, "SELECT * FROM workout_samples WHERE key=? ORDER BY t", (key,))
    # Una columna completament buida arriba com a «object»: es força a numèrica.
    num = [c for c in df.columns if c != "key"]
    df[num] = df[num].apply(pd.to_numeric, errors="coerce")
    if not df.empty:
        df["min"] = (df["t"] - df["t"].iloc[0]) / 60
    return df


def events(db: Path, key: str) -> pd.DataFrame:
    return _q(db, "SELECT t_ms, kind, raw FROM workout_events WHERE key=? ORDER BY t_ms", (key,))


def wellness_activity(db: Path, since_iso: str) -> pd.DataFrame:
    df = _q(db, "SELECT local_ts, hr, steps, energy_kcal FROM wellness_activity "
                "WHERE substr(local_ts,1,10) >= ? ORDER BY ts_ms", (since_iso,))
    df["t"] = _local_from_iso(df["local_ts"])
    return df


def wellness_recovery(db: Path, since_iso: str) -> pd.DataFrame:
    df = _q(db, "SELECT local_ts, balance, stress_state FROM wellness_recovery "
                "WHERE substr(local_ts,1,10) >= ? ORDER BY ts_ms", (since_iso,))
    df["t"] = _local_from_iso(df["local_ts"])
    return df


def sleep(db: Path, since_iso: str) -> pd.DataFrame:
    df = _q(db, "SELECT local_ts, duration_s, deep_s, hr_avg, hr_min, quality FROM wellness_sleep "
                "WHERE substr(local_ts,1,10) >= ? ORDER BY ts_ms", (since_iso,))
    df["t"] = _local_from_iso(df["local_ts"])
    # Nit a la qual pertany: data local de (t - 12 h). Migdiada: < 3 h i inici entre 10 h i 20 h.
    df["nit"] = (df["t"] - pd.Timedelta(hours=12)).dt.normalize()
    df["migdiada"] = (df["duration_s"] < 3 * 3600) & df["t"].dt.hour.between(10, 19)
    return df


def sync_runs(db: Path, limit: int = 50) -> pd.DataFrame:
    return _q(db, "SELECT started_utc, finished_utc, status, message, stats FROM sync_runs "
                  "ORDER BY id DESC LIMIT ?", (limit,))


def counts(db: Path) -> dict:
    con = connect_readonly(db)
    try:
        q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
        return {
            "workouts": q("SELECT COUNT(*) FROM workouts WHERE deleted=0"),
            "with_samples": q("SELECT COUNT(*) FROM workouts WHERE deleted=0 AND sml_status='ok'"),
            "first": q("SELECT MIN(start_ms) FROM workouts WHERE deleted=0"),
            "activity_rows": q("SELECT COUNT(*) FROM wellness_activity"),
            "last_wellness": q("SELECT MAX(local_ts) FROM wellness_activity"),
        }
    finally:
        con.close()
