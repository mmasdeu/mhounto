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


# ------------------------------------------------- ritme ajustat al pendent (GAP)
def minetti_cost(grade: np.ndarray) -> np.ndarray:
    """Cost energètic de córrer (J/kg/m) en funció del pendent (Minetti et al., 2002)."""
    i = np.clip(grade, -0.45, 0.45)
    return 155.4 * i**5 - 30.4 * i**4 - 43.3 * i**3 + 46.3 * i**2 + 19.5 * i + 3.6


def grade_series(samples: pd.DataFrame, window_s: int = 15) -> pd.Series:
    """Pendent (fracció) suavitzat a partir d'altitud i distància."""
    s = samples[["t", "distance", "altitude"]].copy()
    alt = s["altitude"].rolling(window_s, center=True, min_periods=1).mean()
    d_alt = alt.diff(window_s)
    d_dist = s["distance"].diff(window_s)
    g = (d_alt / d_dist.where(d_dist > 3)).clip(-0.45, 0.45)
    return g.shift(-(window_s // 2)).fillna(0.0)


def gap_speed(samples: pd.DataFrame) -> pd.Series:
    """Velocitat equivalent en pla (m/s): velocitat · C(pendent) / C(0)."""
    g = grade_series(samples).to_numpy()
    return samples["speed"] * minetti_cost(g) / minetti_cost(np.zeros(1))[0]


# ------------------------------------------------------------ pujades i VAM
def climbs(samples: pd.DataFrame, min_gain: float = 40.0, max_drop: float = 12.0) -> pd.DataFrame:
    """Detecta pujades sostingudes sobre l'altitud baromètrica suavitzada.

    Una pujada comença en un mínim local i acaba quan l'altitud baixa més de `max_drop` m
    respecte del màxim assolit; es conserva si el desnivell guanyat és >= `min_gain` m.
    """
    s = samples[["t", "altitude", "distance"]].dropna(subset=["altitude"])
    if len(s) < 30:
        return pd.DataFrame()
    t = s["t"].to_numpy(dtype=float)
    alt = s["altitude"].rolling(15, center=True, min_periods=1).mean().to_numpy()
    dist = s["distance"].to_numpy(dtype=float)
    out = []
    i0, lo, hi, ihi = 0, alt[0], alt[0], 0
    for i in range(1, len(alt)):
        a = alt[i]
        if a > hi:
            hi, ihi = a, i
        if hi - a > max_drop or i == len(alt) - 1:
            gain = hi - lo
            if gain >= min_gain and ihi > i0:
                dur = t[ihi] - t[i0]
                dd = dist[ihi] - dist[i0] if not (np.isnan(dist[ihi]) or np.isnan(dist[i0])) else np.nan
                out.append({"t_start": t[i0], "t_end": t[ihi], "desnivell_m": gain, "durada_s": dur,
                            "distancia_m": dd, "pendent_pct": 100 * gain / dd if dd and dd > 0 else np.nan,
                            "vam_m_h": gain / (dur / 3600) if dur > 0 else np.nan,
                            "alt_inici": lo, "alt_final": hi})
            i0, lo, hi, ihi = i, a, a, i
        elif a < lo:
            i0, lo, hi, ihi = i, a, a, i
    return pd.DataFrame(out)


def vam(samples: pd.DataFrame) -> float | None:
    """VAM (m/h) sobre els trams en pujada (velocitat vertical > 0,05 m/s)."""
    v = samples["vspeed"].dropna()
    up = v[v > 0.05]
    if len(up) < 60:
        return None
    return float(up.mean() * 3600)


# ------------------------------------------------------ corba de millor mitjana
MEAN_MAX_DURATIONS = [5, 10, 30, 60, 120, 300, 600, 1200, 1800, 3600, 5400, 7200]


def mean_max(samples: pd.DataFrame, column: str, durations=MEAN_MAX_DURATIONS) -> dict[int, float]:
    """Millor mitjana de `column` per a cada durada (s), sobre una sèrie reindexada a 1 s."""
    s = samples[["t", column]].dropna()
    if len(s) < 10:
        return {}
    ser = s.set_index("t")[column]
    ser = ser[~ser.index.duplicated()].reindex(range(int(ser.index.min()), int(ser.index.max()) + 1))
    out = {}
    for d in durations:
        if d > len(ser):
            break
        m = ser.rolling(d, min_periods=int(d * 0.8)).mean().max()
        if pd.notna(m):
            out[d] = float(m)
    return out


# ------------------------------------------------------------- intervals
def classify_intervals(lp: pd.DataFrame) -> pd.DataFrame:
    """Marca cada volta com a «treball» o «descans» (2-means sobre la velocitat, o la FC si no n'hi ha)."""
    if lp.empty or len(lp) < 3:
        return pd.DataFrame()
    lp = lp.copy()
    speed = (lp["distancia_m"] / lp["durada_s"]).where(lp["distancia_m"].notna())
    x = speed if speed.notna().sum() >= 3 and speed.std() > 0.05 else lp["fc_mitjana"]
    if x.notna().sum() < 3 or x.std() == 0 or pd.isna(x.std()):
        return pd.DataFrame()
    lo, hi = float(x.min()), float(x.max())
    for _ in range(20):
        thr = (lo + hi) / 2
        lo_new, hi_new = x[x <= thr].mean(), x[x > thr].mean()
        if pd.isna(lo_new) or pd.isna(hi_new) or (lo_new == lo and hi_new == hi):
            break
        lo, hi = lo_new, hi_new
    lp["fase"] = np.where(x > (lo + hi) / 2, "Treball", "Descans")
    lp["velocitat_ms"] = speed
    # només té sentit si hi ha una separació clara (>15 %) entre els dos grups
    if hi <= lo * 1.15:
        return pd.DataFrame()
    work = lp[lp["fase"] == "Treball"]
    lp.loc[work.index, "repeticio"] = range(1, len(work) + 1)
    return lp


# ------------------------------------------------------------- zones pròpies
def time_in_zones(values: pd.Series, lower_limits: list[float]) -> pd.DataFrame:
    """Segons a cada zona donats els límits inferiors de Z2..Zn (Z1 = per sota del primer)."""
    v = values.dropna()
    edges = [-np.inf] + list(lower_limits) + [np.inf]
    counts = pd.cut(v, edges, right=False, labels=[f"Z{i}" for i in range(1, len(edges))]).value_counts(sort=False)
    return pd.DataFrame({"zona": counts.index.astype(str), "temps_s": counts.to_numpy(dtype=float),
                         "limit_inferior": [None] + list(lower_limits)})


# ----------------------------------------------------------- regularitat del son
def sleep_regularity(nights: pd.DataFrame) -> pd.DataFrame:
    """Per nit: hora d'anar a dormir i de llevar-se en hores decimals (anar a dormir >= 12 = vespre;
    s'expressa com a 18..36 per no trencar la mitjanit)."""
    n = nights.copy()
    start_h = n["t"].dt.hour + n["t"].dt.minute / 60
    end = n["t"] + pd.to_timedelta(n["duration_s"], unit="s")
    end_h = end.dt.hour + end.dt.minute / 60
    n["anar_a_dormir_h"] = np.where(start_h < 12, start_h + 24, start_h)
    n["llevar_se_h"] = end_h + np.where(end.dt.normalize() > n["nit"], 24, 0)
    n["mig_h"] = (n["anar_a_dormir_h"] + n["llevar_se_h"]) / 2
    return n
