"""Conversió de les respostes en brut a files tipades (unitats habituals).

Unitats d'origen (verificades a docs/FEASIBILITY.md):
  SML: FC i cadència en Hz, temperatura en K, pressió en Pa, lat/lon en radians.
  247: FC en Hz, energia en J, fraccions 0..1.
  Metadades d'entrenament: FC en bpm, energia en kcal.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any, Iterable

J_PER_KCAL = 4186.8


def iso_to_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def _f(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return None


def _mul(v: Any, k: float, add: float = 0.0) -> float | None:
    x = _f(v)
    return None if x is None else x * k + add


def _ext(raw: dict, typ: str) -> dict:
    for e in raw.get("extensions") or []:
        if isinstance(e, dict) and e.get("type") == typ:
            return e
    return {}


# ------------------------------------------------------------------ workouts
def workout_row(w: dict) -> dict:
    hr = w.get("hrdata") or {}
    summ = _ext(w, "SummaryExtension")
    fit = _ext(w, "FitnessExtension")
    return {
        "key": w["key"],
        "start_ms": int(w["startTime"]),
        "stop_ms": w.get("stopTime"),
        "tz_offset_min": w.get("timeOffsetInMinutes"),
        "activity_id": w.get("activityId"),
        "total_time_s": _f(w.get("totalTime")),
        "distance_m": _f(w.get("totalDistance")),
        "ascent_m": _f(w.get("totalAscent")),
        "descent_m": _f(w.get("totalDescent")),
        # `max` pot ser la FC màxima de l'usuari: fem servir workoutMaxHR.
        "avg_hr": _f(hr.get("workoutAvgHR", hr.get("avg"))) or None,
        "max_hr": _f(hr.get("workoutMaxHR", hr.get("hrmax"))) or None,
        "energy_kcal": _f(w.get("energyConsumption")),
        "steps": w.get("stepCount"),
        "recovery_time_s": w.get("recoveryTime"),
        "min_alt_m": _f(w.get("minAltitude")),
        "max_alt_m": _f(w.get("maxAltitude")),
        "avg_speed_ms": _f(w.get("avgSpeed")),
        "tss": _f((w.get("tss") or {}).get("trainingStressScore")),
        "pte": _f(summ.get("pte")),
        "peak_epoc": _f(summ.get("peakEpoc")),
        "feeling": summ.get("feeling") if isinstance(summ.get("feeling"), int) else None,
        "vo2max": _f(fit.get("vo2Max")),
        "last_modified_ms": w.get("lastModified"),
        "raw": json.dumps(w, separators=(",", ":"), ensure_ascii=False),
    }


# ----------------------------------------------------------------------- SML
_SML_MAP = {
    # camp SML -> (columna, multiplicador, suma)
    "HR": ("hr", 60.0, 0.0),
    "Altitude": ("altitude", 1.0, 0.0),
    "Speed": ("speed", 1.0, 0.0),
    "Distance": ("distance", 1.0, 0.0),
    "Cadence": ("cadence", 60.0, 0.0),
    "Power": ("power", 1.0, 0.0),
    "Temperature": ("temperature", 1.0, -273.15),
    "VerticalSpeed": ("vspeed", 1.0, 0.0),
    "AbsPressure": ("pressure", 0.01, 0.0),
    "SeaLevelPressure": ("sea_level_pressure", 0.01, 0.0),
    "Latitude": ("lat", 180.0 / math.pi, 0.0),
    "Longitude": ("lon", 180.0 / math.pi, 0.0),
    "GPSAltitude": ("gps_altitude", 1.0, 0.0),
    "EHPE": ("ehpe", 1.0, 0.0),
}
SAMPLE_COLUMNS = ["hr", "altitude", "speed", "distance", "cadence", "power", "temperature", "vspeed",
                  "pressure", "sea_level_pressure", "lat", "lon", "gps_altitude", "ehpe"]


def _sml_samples(doc: dict) -> list:
    for path in (("Data", "Samples"), ("DeviceLog", "Samples"), ("Samples",)):
        cur: Any = doc
        for p in path:
            cur = cur.get(p) if isinstance(cur, dict) else None
        if isinstance(cur, list):
            return cur
    return []


def parse_sml(doc: dict) -> tuple[list[dict], list[dict]]:
    """Retorna (mostres fusionades per segon, esdeveniments)."""
    by_t: dict[int, dict] = {}
    events: list[dict] = []
    for s in _sml_samples(doc):
        if not isinstance(s, dict) or not s.get("TimeISO8601"):
            continue
        try:
            t_ms = iso_to_ms(s["TimeISO8601"])
        except ValueError:
            continue
        inner = s.get("Attributes", {}).get("suunto/sml", {}).get("Sample", {})
        if not isinstance(inner, dict):
            continue
        if "Events" in inner:
            for ev in inner["Events"] or []:
                kind = next((k for k in ev if k != "ArrayBegin"), None) if isinstance(ev, dict) else None
                events.append({"t_ms": t_ms, "kind": kind, "raw": json.dumps(ev, separators=(",", ":"))})
        row = None
        for k, (col, mul, add) in _SML_MAP.items():
            v = _mul(inner.get(k), mul, add)
            if v is None:
                continue
            if row is None:
                row = by_t.setdefault(t_ms // 1000, {})
            row[col] = v
    rows = [{"t": t, **{c: r.get(c) for c in SAMPLE_COLUMNS}} for t, r in sorted(by_t.items())]
    return rows, events


# ------------------------------------------------------------------ wellness
def _wellness_base(e: dict) -> tuple[int, str, dict]:
    ts = e["timestamp"]
    data = e.get("entryData") if isinstance(e.get("entryData"), dict) else {}
    return iso_to_ms(ts), ts, data


def wellness_rows(stream: str, entries: Iterable[dict]) -> list[dict]:
    """Converteix i elimina duplicats (el flux de son en té d'idèntics)."""
    out: dict[int, dict] = {}
    for e in entries:
        try:
            ts_ms, local_ts, d = _wellness_base(e)
        except (KeyError, ValueError, TypeError):
            continue
        row: dict[str, Any] = {"ts_ms": ts_ms, "local_ts": local_ts,
                               "raw": json.dumps(e, separators=(",", ":"), ensure_ascii=False)}
        if stream == "activity":
            row |= {"hr": _mul(d.get("hr"), 60.0), "steps": d.get("stepCount"),
                    "energy_kcal": _mul(d.get("energyConsumption"), 1 / J_PER_KCAL)}
        elif stream == "recovery":
            row |= {"balance": _f(d.get("balance")), "stress_state": d.get("stressState")}
        elif stream == "sleep":
            row |= {"duration_s": _f(d.get("duration")), "deep_s": _f(d.get("deepSleepDuration")),
                    "hr_avg": _mul(d.get("hrAvg"), 60.0), "hr_min": _mul(d.get("hrMin"), 60.0),
                    "quality": _f(d.get("quality"))}
        out[ts_ms] = row
    return list(out.values())
