"""Seccions avançades de la fitxa d'activitat (peticions més votades als fòrums de Suunto).

- Selecció d'un tram amb les seves mitjanes, i traçat acolorit per una mètrica.
- Pujades detectades i VAM.
- Anàlisi d'intervals (treball / descans, comparació de repeticions).
- Zones pròpies de FC i de ritme.
- Notes, etiquetes, material i exclusió dels rècords (només locals).
- Exportació GPX / CSV / FIT original.
"""
from __future__ import annotations

import io
import math
from datetime import datetime, timezone
from xml.sax.saxutils import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from mhounto import analytics
from mhounto.dashboard import common as cm
from mhounto.dashboard import theme
from mhounto.local_store import LocalStore

STORE = LocalStore(cm.DB)


# --------------------------------------------------------------- tram seleccionat
def segment_stats(seg: pd.DataFrame, foot: bool) -> dict:
    out = {}
    if seg.empty:
        return out
    dur = float(seg["t"].iloc[-1] - seg["t"].iloc[0])
    out["Durada"] = cm.fmt_dur(dur)
    d = seg["distance"].dropna()
    dist = float(d.iloc[-1] - d.iloc[0]) if len(d) > 1 else None
    if dist and dist > 10:
        out["Distància"] = f"{dist / 1000:.2f} km"
        out["Ritme" if foot else "Velocitat"] = (cm.fmt_pace(dur / 60 / (dist / 1000)) if foot
                                                  else f"{dist / dur * 3.6:.1f} km/h")
        if foot and seg["altitude"].notna().sum() > 30 and seg["speed"].notna().sum() > 30:
            g = analytics.gap_speed(seg.assign(altitude=seg["altitude"].ffill()))
            if g.notna().any() and g.mean() > 0.3:
                out["Ritme ajustat (GAP)"] = cm.fmt_pace(1000 / g.mean() / 60)
    if seg["hr"].notna().any():
        out["FC mitjana / màx."] = f"{seg['hr'].mean():.0f} / {seg['hr'].max():.0f}"
    alt = seg["altitude"].dropna()
    if len(alt) > 1:
        sm = alt.rolling(5, center=True, min_periods=1).mean().diff()
        out["Desnivell + / −"] = f"{sm.clip(lower=0).sum():.0f} / {-sm.clip(upper=0).sum():.0f} m"
        up = seg["vspeed"].dropna()
        up = up[up > 0.05]
        if len(up) > 30:
            out["VAM (en pujada)"] = f"{up.mean() * 3600:.0f} m/h"
    if seg["cadence"].notna().any() and seg["cadence"].max() > 0:
        out["Cadència mitjana"] = f"{seg['cadence'].mean():.0f} /min"
    if seg["power"].notna().any():
        out["Potència mitjana"] = f"{seg['power'].mean():.0f} W"
    return out


def range_selector(smp: pd.DataFrame, xcol: str, foot: bool) -> tuple[float, float] | None:
    """Control lliscant per triar un tram; mostra les mitjanes del tram. Retorna (x0, x1) o None."""
    x = smp[xcol].dropna()
    if len(x) < 10:
        return None
    lo, hi = float(x.min()), float(x.max())
    unit = "km" if xcol == "km" else "min"
    step = 0.01 if unit == "km" else 1 / 6
    sel = st.slider(f"Tram a analitzar ({unit})", lo, hi, (lo, hi), step=step, key=f"range_{xcol}",
                    format="%.2f" if unit == "km" else "%.1f")
    seg = smp[(smp[xcol] >= sel[0]) & (smp[xcol] <= sel[1])]
    stats = segment_stats(seg, foot)
    if stats:
        cols = st.columns(min(4, len(stats)))
        for i, (k, v) in enumerate(stats.items()):
            cols[i % len(cols)].metric(k, v)
    return None if (sel[0] <= lo and sel[1] >= hi) else (sel[0], sel[1])


# ----------------------------------------------------------- traçat acolorit
METRIC_COLORS = {"FC (bpm)": "hr", "Velocitat (km/h)": "kmh", "Altitud (m)": "altitude", "Pendent (%)": "grade"}


def colored_track(smp: pd.DataFrame, metric_label: str, tiles: bool, highlight: tuple | None, xcol: str) -> go.Figure:
    df = smp.assign(kmh=smp["speed"] * 3.6, grade=100 * analytics.grade_series(smp)).dropna(subset=["lat", "lon"])
    col = METRIC_COLORS[metric_label]
    v = df[col]
    lo, hi = v.quantile(0.02), v.quantile(0.98)
    scale = theme.SEQUENTIAL_BLUE if col != "grade" else [
        [0, "#2d35d4"], [0.5, cm.C["grid"]], [1, "#e9536a"]]  # divergent: baixada blau, pujada vermell
    if col == "grade":
        m = max(abs(lo), abs(hi), 1)
        lo, hi = -m, m
    common = dict(color=v, colorscale=scale, cmin=lo, cmax=hi, size=4,
                  colorbar=dict(title=metric_label, thickness=10))
    text = [f"{metric_label}: {x:.0f}" for x in v]
    if tiles:
        fig = go.Figure(go.Scattermap(lat=df["lat"], lon=df["lon"], mode="markers", marker=common, text=text,
                                      hovertemplate="%{text}<extra></extra>"))
        fig.update_layout(map=dict(style="open-street-map", **cm.map_view(df["lat"], df["lon"])))
    else:
        fig = go.Figure(go.Scattergl(x=df["lon"], y=df["lat"], mode="markers", marker=common, text=text,
                                     hovertemplate="%{text}<extra></extra>"))
        fig.update_yaxes(scaleanchor="x", scaleratio=1 / max(0.2, math.cos(math.radians(df["lat"].mean()))),
                         showticklabels=False, showgrid=False, showline=False)
        fig.update_xaxes(showticklabels=False, showgrid=False, showline=False)
    if highlight:
        seg = df[(df[xcol] >= highlight[0]) & (df[xcol] <= highlight[1])]
        kw = dict(mode="lines", line=dict(color=cm.C["ink"], width=4), hoverinfo="skip", name="Tram")
        fig.add_trace(go.Scattermap(lat=seg["lat"], lon=seg["lon"], **kw) if tiles
                      else go.Scattergl(x=seg["lon"], y=seg["lat"], **kw))
    return cm.fig_done(fig, 540, hovermode="closest", showlegend=False)


# ------------------------------------------------------------------ pujades
def climbs_section(smp: pd.DataFrame) -> None:
    c = analytics.climbs(smp)
    v = analytics.vam(smp)
    if v:
        st.metric("VAM mitjana en pujada", f"{v:.0f} m/h",
                  help="Velocitat vertical mitjana només mentre puges (sense comptar aturades ni plans)")
    if c.empty:
        st.info("No s'ha detectat cap pujada sostinguda (≥ 40 m).")
        return
    t0 = smp["t"].iloc[0]
    c = c.assign(inici=((c["t_start"] - t0) / 60).round(1))
    alt = smp[["t", "altitude"]].dropna()
    fig = go.Figure(go.Scattergl(x=(alt["t"] - t0) / 60, y=alt["altitude"], mode="lines",
                                 line=dict(color=cm.C["axis"], width=1.5), hoverinfo="skip", name="Altitud"))
    for i, r in enumerate(c.itertuples(), 1):
        seg = alt[(alt["t"] >= r.t_start) & (alt["t"] <= r.t_end)]
        fig.add_trace(go.Scattergl(x=(seg["t"] - t0) / 60, y=seg["altitude"], mode="lines",
                                   line=dict(color=cm.S1, width=3), name=f"Pujada {i}",
                                   hovertemplate=f"Pujada {i}: +{r.desnivell_m:.0f} m · {r.vam_m_h:.0f} m/h<extra></extra>"))
    fig.update_xaxes(title="Minuts")
    fig.update_yaxes(title="m")
    cm.show(cm.fig_done(fig, 300, title="Pujades detectades", showlegend=False, hovermode="closest"))
    view = c.assign(durada=c["durada_s"].map(cm.fmt_dur), km=c["distancia_m"] / 1000)
    st.dataframe(cm.rnd(view[["inici", "desnivell_m", "durada", "km", "pendent_pct", "vam_m_h", "alt_inici",
                              "alt_final"]], 1), width="stretch", hide_index=True,
                 column_config={"inici": st.column_config.NumberColumn("inici (min)"),
                                "desnivell_m": "desnivell (m)", "pendent_pct": "pendent (%)",
                                "vam_m_h": st.column_config.NumberColumn(
                                    "VAM (m/h)", help="Desnivell / durada total de la pujada (inclou aturades)"),
                                "alt_inici": "alt. inici (m)", "alt_final": "alt. final (m)"})


# ---------------------------------------------------------------- intervals
def intervals_section(lp: pd.DataFrame, foot: bool) -> None:
    c = analytics.classify_intervals(lp)
    if c.empty:
        st.caption("No s'han detectat intervals (calen voltes amb una diferència clara de ritme o de FC).")
        return
    work = c[c["fase"] == "Treball"]
    rest = c[c["fase"] == "Descans"]
    st.markdown(f"**Intervals:** {len(work)} repeticions de treball · descans mitjà "
                f"{cm.fmt_dur(rest['durada_s'].mean()) if len(rest) else '—'}")
    if foot and work["velocitat_ms"].notna().all():
        y, ytitle, fmt = (1000 / work["velocitat_ms"]) / 60, "min/km", "%{y:.2f} min/km"
    elif work["velocitat_ms"].notna().all():
        y, ytitle, fmt = work["velocitat_ms"] * 3.6, "km/h", "%{y:.1f} km/h"
    else:
        y, ytitle, fmt = None, None, None
    if y is not None:
        fig = go.Figure(go.Bar(x=work["repeticio"], y=y, marker_color=cm.S1, hovertemplate=fmt + "<extra></extra>"))
        fig.add_hline(y=float(y.mean()), line_dash="dot", line_color=cm.C["ink2"],
                      annotation_text="mitjana", annotation_font_color=cm.C["ink2"])
        if foot:
            fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(title="Repetició", dtick=1)
        fig.update_yaxes(title=ytitle)
        cm.show(cm.fig_done(fig, 260, title="Ritme de cada repetició" if foot else "Velocitat de cada repetició",
                            hovermode="closest"))
    fig = go.Figure(go.Bar(x=work["repeticio"], y=work["fc_mitjana"], marker_color=cm.S2,
                           hovertemplate="%{y:.0f} bpm<extra></extra>"))
    fig.update_xaxes(title="Repetició", dtick=1)
    fig.update_yaxes(title="bpm")
    cm.show(cm.fig_done(fig, 240, title="FC mitjana de cada repetició", hovermode="closest"))
    view = work.assign(durada=work["durada_s"].map(cm.fmt_dur), ritme=work["ritme_min_km"].map(cm.fmt_pace))
    st.dataframe(cm.rnd(view[["repeticio", "durada", "distancia_m", "ritme", "fc_mitjana", "fc_max"]], 1),
                 width="stretch", hide_index=True)


# ------------------------------------------------------------- zones pròpies
def own_zones_section(smp: pd.DataFrame, foot: bool) -> None:
    hrz = STORE.get_setting("hr_zones")
    if hrz and smp["hr"].notna().sum() > 30:
        z = analytics.time_in_zones(smp["hr"], hrz)
        _zone_bars(z, "Zones pròpies de FC", "bpm")
    elif not hrz:
        st.caption("Pots definir les teves zones de FC i de ritme a **Diari → Preferències**.")
    pz = STORE.get_setting("pace_zones")
    if foot and pz and smp["speed"].notna().sum() > 30:
        pace = (1000 / smp["speed"].where(smp["speed"] > 0.5)) / 60
        # zones de ritme: límits en min/km de més lent a més ràpid -> treballem amb -ritme
        z = analytics.time_in_zones(-pace, [-p for p in pz])
        z["limit_inferior"] = [None] + [p for p in pz]
        _zone_bars(z, "Zones pròpies de ritme", "min/km", pace=True)


def _zone_bars(z: pd.DataFrame, title: str, unit: str, pace: bool = False) -> None:
    z = z.assign(min=z["temps_s"] / 60, pct=100 * z["temps_s"] / max(z["temps_s"].sum(), 1))
    labels = []
    for r in z.itertuples():
        if r.limit_inferior is None:
            labels.append(r.zona)
        else:
            labels.append(f"{r.zona} ({'<' if pace else '≥'}{cm.fmt_pace(r.limit_inferior) if pace else f'{r.limit_inferior:.0f} {unit}'})")
    colors = theme.SEQUENTIAL_BLUE[1:1 + len(z)] if len(z) <= 6 else None
    fig = go.Figure(go.Bar(y=labels, x=z["min"], orientation="h", marker_color=colors,
                           text=[f"{m:.0f} min · {p:.0f} %" for m, p in zip(z["min"], z["pct"])],
                           textposition="outside", hovertemplate="%{x:.1f} min<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title="Minuts")
    cm.show(cm.fig_done(fig, 60 + 40 * len(z), title=title, hovermode="closest"))


# ------------------------------------------------------------ notes i material
def notes_section(w: pd.Series) -> None:
    key = w["key"]
    n = STORE.get_note(key)
    gear = STORE.gear()
    active = gear[gear["retired_day"].isna()] if not gear.empty else gear
    current = STORE.workout_gear(key)
    with st.form(f"notes_{key}"):
        note = st.text_area("Notes", n["note"], placeholder="Com t'has trobat, condicions, material…")
        tags = st.multiselect("Etiquetes", sorted(set(STORE.all_tags()) | set(n["tags"])), default=n["tags"],
                              accept_new_options=True, placeholder="Afegeix o tria etiquetes")
        opts = {int(r.id): r.name for r in gear.itertuples()} if not gear.empty else {}
        sel = st.multiselect("Material", list(opts), default=[g for g in current if g in opts],
                             format_func=opts.get, placeholder="Si no en tries cap, s'aplica l'assignació per defecte",
                             disabled=active.empty and not current)
        excl = st.checkbox("Exclou aquesta activitat dels rècords (p. ex. errors del GPS)", n["exclude_records"])
        if st.form_submit_button("Desa", icon=":material/save:"):
            STORE.save_note(key, note, tags, excl)
            STORE.set_workout_gear(key, sel)
            st.cache_data.clear()
            st.toast("Desat (només a la base de dades local)")
    st.caption("Aquestes dades només es desen a l'ordinador; no es modifica res al compte de Suunto.")


# ------------------------------------------------------------------ exportació
def to_gpx(smp: pd.DataFrame, name: str) -> str:
    pts = smp.dropna(subset=["lat", "lon"])
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="MhoUnto" xmlns="http://www.topografix.com/GPX/1/1" '
           'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">',
           f"<trk><name>{escape(name)}</name><trkseg>"]
    for r in pts.itertuples():
        t = datetime.fromtimestamp(int(r.t), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ele = f"<ele>{r.altitude:.1f}</ele>" if pd.notna(r.altitude) else ""
        hr = (f"<extensions><gpxtpx:TrackPointExtension><gpxtpx:hr>{int(r.hr)}</gpxtpx:hr>"
              f"</gpxtpx:TrackPointExtension></extensions>") if pd.notna(r.hr) else ""
        out.append(f'<trkpt lat="{r.lat:.7f}" lon="{r.lon:.7f}">{ele}<time>{t}</time>{hr}</trkpt>')
    out.append("</trkseg></trk></gpx>")
    return "\n".join(out)


def export_section(w: pd.Series, smp: pd.DataFrame) -> None:
    base = f"{w['start']:%Y-%m-%d_%H%M}_{w['activitat'].replace(' ', '_')}"
    c1, c2, c3 = st.columns(3)
    if not smp.empty and smp["lat"].notna().sum() > 2:
        c1.download_button("GPX (traçat)", to_gpx(smp, base), f"{base}.gpx", "application/gpx+xml",
                           icon=":material/route:", width="stretch")
    else:
        c1.button("GPX (sense GPS)", disabled=True, width="stretch")
    if not smp.empty:
        buf = io.StringIO()
        smp.drop(columns=["key"], errors="ignore").assign(
            utc=pd.to_datetime(smp["t"], unit="s", utc=True)).to_csv(buf, index=False)
        c2.download_button("CSV (mostres de 1 s)", buf.getvalue(), f"{base}.csv", "text/csv",
                           icon=":material/table:", width="stretch")
    fit = cm.CFG.workout_dir(w["key"]) / "workout.fit"
    if fit.exists():
        c3.download_button("FIT original", fit.read_bytes(), f"{base}.fit", "application/octet-stream",
                           icon=":material/description:", width="stretch")
    else:
        c3.button("FIT no disponible", disabled=True, width="stretch")
    st.caption("El GPX i el CSV es generen a partir de la còpia local; el FIT és el fitxer original de Suunto.")


__all__ = ["range_selector", "colored_track", "climbs_section", "intervals_section", "own_zones_section",
           "notes_section", "export_section", "segment_stats", "to_gpx"]
