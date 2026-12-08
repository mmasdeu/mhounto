"""Càlculs d'anàlisi (purs, sense E/S): càrrega, millors marques, voltes, parcials i zones."""
from __future__ import annotations

import json
from bisect import bisect_left

import numpy as np
import pandas as pd

# Distàncies per a millors marques (m). Es calculen per a qualsevol activitat amb
# canal de distància; el tauler filtra per activitat.
BEST_EFFORT_DISTANCES = [400, 1000, 1609.344, 5000, 10000, 21097.5, 42195, 20000, 40000, 100000]
BEST_EFFORT_LABELS = {400: "400 m", 1000: "1 km", 1609.344: "1 milla", 5000: "5 km", 10000: "10 km",
                      21097.5: "Mitja marató", 42195: "Marató", 20000: "20 km", 40000: "40 km", 100000: "100 km"}

LAP_MARKERS = {"Start", "Manual", "Distance", "Interval", "Stop"}

# Velocitat màxima versemblant (m/s) per filtrar els salts del GPS en calcular millors marques.
FOOT = {"WALKING", "RUNNING", "HIKING", "TRAIL_RUNNING", "NORDIC_WALKING", "TREADMILL", "ORIENTEERING",
        "TREKKING", "TRACK_RUNNING", "VERTICAL_RUN", "SWIMRUN"}
BIKE = {"CYCLING", "MOUNTAIN_BIKING", "GRAVEL_CYCLING", "E_BIKING", "E_MTB", "INDOOR_CYCLING", "CYCLOCROSS"}


def max_plausible_speed(activity_name: str) -> float:
    if activity_name in FOOT:
        return 7.5
    if activity_name in BIKE:
        return 25.0
    return 20.0


# ------------------------------------------------------------ càrrega
def training_load(daily_tss: pd.Series, ctl_days: int = 42, atl_days: int = 7) -> pd.DataFrame:
    """CTL (forma física), ATL (fatiga) i TSB (frescor = CTL d'ahir - ATL d'ahir).

    `daily_tss` indexat per dia; es completen els dies buits amb 0.
    """
    if daily_tss.empty:
        return pd.DataFrame(columns=["tss", "ctl", "atl", "tsb"])
    idx = pd.date_range(daily_tss.index.min(), max(daily_tss.index.max(), pd.Timestamp.today().normalize()),
                        freq="D")
    tss = daily_tss.reindex(idx, fill_value=0.0).astype(float)
    ctl = np.zeros(len(tss))
    atl = np.zeros(len(tss))
    c = a = 0.0
    for i, x in enumerate(tss.to_numpy()):
        c += (x - c) / ctl_days
        a += (x - a) / atl_days
        ctl[i], atl[i] = c, a
    out = pd.DataFrame({"tss": tss, "ctl": ctl, "atl": atl}, index=idx)
    out["tsb"] = out["ctl"].shift(1, fill_value=0) - out["atl"].shift(1, fill_value=0)
    out.index.name = "dia"
    return out


# ------------------------------------------------------ millors marques
MAX_STRIDE_M = 4.0  # longitud màxima d'una gambada (dues passes) a peu


def best_efforts(t: list[float], dist: list[float], targets=BEST_EFFORT_DISTANCES,
                 max_speed: float | None = None, cadence: list[float | None] | None = None) -> list[dict]:
    """Temps mínim per cobrir cada distància objectiu (finestra lliscant, temps transcorregut).

    t (s) i dist (m acumulats) ordenats per temps. Si es dona `max_speed` (m/s), cada increment
    de distància es limita a max_speed·Δt per neutralitzar els salts del GPS.
    Retorna [{distance_m, time_s, t_start}].
    """
    cad_in = cadence if cadence is not None else [None] * len(t)
    pairs = [(a, b, c) for a, b, c in zip(t, dist, cad_in) if a is not None and b is not None]
    if len(pairs) < 2:
        return []
    ts = np.array([p[0] for p in pairs], dtype=float)
    raw = np.array([p[1] for p in pairs], dtype=float)
    cad = np.array([np.nan if p[2] is None else p[2] for p in pairs], dtype=float)[1:]
    dt = np.diff(ts)
    inc = np.clip(np.diff(raw), 0, None)
    if max_speed:
        # Velocitat instantània suavitzada amb una mediana mòbil de 9 mostres (elimina els pics
        # breus del GPS sense alterar la distància d'un ritme sostingut) i limitada a max_speed.
        v = pd.Series(np.divide(inc, dt, out=np.zeros_like(inc), where=dt > 0))
        v = v.rolling(9, center=True, min_periods=1).median().clip(upper=max_speed).to_numpy()
        if cadence is not None:
            # A peu: velocitat <= cadència (gambades/min) × gambada màxima. Descarta trams en
            # vehicle o d'un altre esport dins d'un entrenament etiquetat com a cursa.
            c = pd.Series(cad).rolling(9, center=True, min_periods=1).median().to_numpy()
            bound = np.where(np.isnan(c), max_speed, c / 60.0 * MAX_STRIDE_M)
            v = np.minimum(v, bound)
        inc = v * dt
    ds = np.concatenate([[raw[0]], raw[0] + np.cumsum(inc)])  # monòtona i filtrada
    total = ds[-1] - ds[0]
    out = []
    for target in targets:
        if total < target:
            continue
        # per a cada inici i, primer j amb ds[j] - ds[i] >= target
        j = np.searchsorted(ds, ds + target, side="left")
        valid = j < len(ds)
        if not valid.any():
            continue
        i_idx = np.nonzero(valid)[0]
        dt = ts[j[valid]] - ts[i_idx]
        k = int(np.argmin(dt))
        out.append({"distance_m": float(target), "time_s": float(dt[k]), "t_start": float(ts[i_idx[k]])})
    return out


# ------------------------------------------------------------- voltes
def laps(samples: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Voltes delimitades pels marcadors `Lap` del rellotge.

    samples: columnes t (s), hr, distance, altitude, speed. events: t_ms, kind, raw.
    """
    if samples.empty or events.empty:
        return pd.DataFrame()
    marks = []
    for _, e in events[events["kind"] == "Lap"].iterrows():
        try:
            typ = json.loads(e["raw"]).get("Lap", {}).get("Type")
        except (ValueError, AttributeError):
            typ = None
        if typ in LAP_MARKERS:
            marks.append((e["t_ms"] / 1000.0, typ))
    marks.sort()
    if len(marks) < 2:
        return pd.DataFrame()
    t = samples["t"].to_numpy(dtype=float)
    rows = []
    for n, ((t0, typ0), (t1, typ1)) in enumerate(zip(marks, marks[1:]), 1):
        a, b = bisect_left(t, t0), bisect_left(t, t1)
        seg = samples.iloc[a:b]
        if seg.empty or t1 - t0 < 1:
            continue
        d = seg["distance"].dropna()
        alt = seg["altitude"].dropna()
        dist = float(d.iloc[-1] - d.iloc[0]) if len(d) > 1 else None
        rows.append({
            "volta": len(rows) + 1, "tipus": typ1, "durada_s": t1 - t0,
            "distancia_m": dist,
            "ritme_min_km": ((t1 - t0) / 60) / (dist / 1000) if dist and dist > 50 else None,
            "fc_mitjana": seg["hr"].mean(), "fc_max": seg["hr"].max(),
            "pujada_m": float(alt.diff().clip(lower=0).sum()) if len(alt) > 1 else None,
            "baixada_m": float(-alt.diff().clip(upper=0).sum()) if len(alt) > 1 else None,
        })
    return pd.DataFrame(rows)


def km_splits(samples: pd.DataFrame, split_m: float = 1000.0) -> pd.DataFrame:
    """Parcials per distància fixa a partir del canal de distància acumulada."""
    s = samples[["t", "distance", "hr", "altitude"]].dropna(subset=["distance"])
    if len(s) < 2 or s["distance"].iloc[-1] - s["distance"].iloc[0] < split_m:
        return pd.DataFrame()
    d0 = s["distance"].iloc[0]
    s = s.assign(n=((s["distance"] - d0) // split_m).astype(int) + 1)
    g = s.groupby("n")
    out = pd.DataFrame({
        "durada_s": g["t"].max() - g["t"].min(),
        "distancia_m": g["distance"].max() - g["distance"].min(),
        "fc_mitjana": g["hr"].mean(),
        "desnivell_m": g["altitude"].agg(lambda x: x.iloc[-1] - x.iloc[0] if len(x) > 1 else np.nan),
    }).reset_index().rename(columns={"n": "parcial"})
    # durada real d'un parcial: fins a l'inici del següent
    starts = g["t"].min()
    out["durada_s"] = (starts.shift(-1) - starts).fillna(out["durada_s"]).to_numpy()
    out["ritme_min_km"] = (out["durada_s"] / 60) / (out["distancia_m"].clip(lower=1) / 1000)
    return out


# -------------------------------------------------------------- zones
def hr_zones(raw_workout: dict) -> pd.DataFrame:
    """Temps per zona de FC de la IntensityExtension (límits en bpm)."""
    for e in raw_workout.get("extensions") or []:
        if e.get("type") == "IntensityExtension":
            hr = ((e.get("zones") or {}).get("heartRate")) or {}
            rows = []
            for i in range(1, 6):
                z = hr.get(f"zone{i}") or {}
                rows.append({"zona": f"Z{i}", "limit_inferior": z.get("lowerLimit"),
                             "temps_s": z.get("totalTime") or 0.0})
            if any(r["temps_s"] for r in rows):
                return pd.DataFrame(rows)
    return pd.DataFrame()


def swim_lengths(events: pd.DataFrame) -> pd.DataFrame:
    """Llargs de piscina dels esdeveniments `Swimming` (durada i estil)."""
    rows = []
    for _, e in events[events["kind"] == "Swimming"].iterrows():
        try:
            s = json.loads(e["raw"]).get("Swimming", {})
        except ValueError:
            continue
        if "PrevPoolLengthDuration" in s:
            rows.append({"llarg": s.get("TotalLengths"), "durada_s": s.get("PrevPoolLengthDuration"),
                         "estil": s.get("PrevPoolLengthStyle"), "t_ms": e["t_ms"]})
    return pd.DataFrame(rows)
