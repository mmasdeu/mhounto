"""Llista d'entrenaments i detall complet d'un entrenament."""
from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from mhounto import analytics
from mhounto.activity_types import activity_name
from mhounto.dashboard import common as cm
from mhounto.dashboard.views import detall_extra as dx

FEELINGS = {1: "Molt malament", 2: "Malament", 3: "Normal", 4: "Bé", 5: "Excel·lent"}


def _ext(raw: dict, typ: str) -> dict:
    return next((e for e in raw.get("extensions") or [] if e.get("type") == typ), {})


def channel_charts(smp: pd.DataFrame, x_mode: str, use_pace: bool, highlight: tuple | None = None) -> go.Figure | None:
    smp = smp.assign(kmh=smp["speed"] * 3.6,
                     pace=(1000 / smp["speed"].where(smp["speed"] > 0.5)) / 60,
                     km=smp["distance"] / 1000)
    xcol, xtitle = ("km", "Distància (km)") if x_mode == "Distància" and smp["km"].notna().sum() > 10 \
        else ("min", "Minuts")
    speed = ("pace", "Ritme (min/km)") if use_pace else ("kmh", "Velocitat (km/h)")
    channels = [(c, lab) for c, lab in [("hr", "FC (bpm)"), ("altitude", "Altitud (m)"), speed,
                                        ("cadence", "Cadència (/min)"), ("power", "Potència (W)"),
                                        ("vspeed", "Velocitat vertical (m/s)"),
                                        ("temperature", "Temperatura (°C)")]
                if smp[c].notna().sum() > 10 and (smp[c].max() - smp[c].min()) > 0.5]  # sense canals constants
    if not channels:
        return None
    fig = make_subplots(rows=len(channels), cols=1, shared_xaxes=True, vertical_spacing=0.32 / len(channels),
                        subplot_titles=[lab for _, lab in channels])
    for i, (col, lab) in enumerate(channels, 1):
        s = smp[[xcol, col]].dropna()
        fig.add_trace(go.Scattergl(x=s[xcol], y=s[col], mode="lines", name=lab,
                                   line=dict(color=cm.S1, width=1.5), hovertemplate="%{y:.1f}"), row=i, col=1)
        if col == "pace":
            fig.update_yaxes(autorange="reversed", row=i, col=1)
    fig.update_xaxes(title_text=xtitle, row=len(channels), col=1)
    fig.update_annotations(font=dict(size=12, color=cm.C["ink2"]), x=0, xanchor="left")
    if highlight:
        for i in range(1, len(channels) + 1):
            fig.add_vrect(x0=highlight[0], x1=highlight[1], fillcolor=cm.C["grid"], opacity=0.7, line_width=0,
                          layer="below", row=i, col=1)
    return cm.fig_done(fig, 165 * len(channels) + 60, showlegend=False)


def track_chart(gps: pd.DataFrame, tiles: bool, color: str = cm.S1) -> go.Figure:
    if tiles:
        fig = go.Figure(go.Scattermap(lat=gps["lat"], lon=gps["lon"], mode="lines",
                                      line=dict(color=color, width=3), hoverinfo="skip"))
        fig.update_layout(map=dict(style="open-street-map", **cm.map_view(gps["lat"], gps["lon"])))
        return cm.fig_done(fig, 520, hovermode=False)
    fig = go.Figure(go.Scattergl(x=gps["lon"], y=gps["lat"], mode="lines",
                                 line=dict(color=color, width=2), hoverinfo="skip"))
    fig.add_trace(go.Scattergl(x=gps["lon"].iloc[[0, -1]], y=gps["lat"].iloc[[0, -1]], mode="markers+text",
                               marker=dict(size=11, color=[cm.C["ink"], cm.C["surface"]],
                                           line=dict(width=2.5, color=cm.C["ink"])),
                               text=["Inici", "Final"], textposition="top center", hoverinfo="skip"))
    fig.update_yaxes(scaleanchor="x", scaleratio=1 / max(0.2, math.cos(math.radians(gps["lat"].mean()))),
                     showticklabels=False, showgrid=False, showline=False)
    fig.update_xaxes(showticklabels=False, showgrid=False, showline=False)
    return cm.fig_done(fig, 520, title="Traçat (sense connexió externa)", hovermode=False, showlegend=False)


def zones_chart(z: pd.DataFrame) -> go.Figure:
    z = z.assign(min=z["temps_s"] / 60, pct=100 * z["temps_s"] / z["temps_s"].sum())
    labels = [f"{r.zona} (≥{r.limit_inferior:.0f} bpm)" if r.limit_inferior else f"{r.zona}"
              for r in z.itertuples()]
    fig = go.Figure(go.Bar(y=labels, x=z["min"], orientation="h", marker_color=cm.ZONE_COLORS,
                           text=[f"{m:.0f} min · {p:.0f} %" for m, p in zip(z["min"], z["pct"])],
                           textposition="outside", hovertemplate="%{x:.1f} min<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title="Minuts")
    return cm.fig_done(fig, 260, title="Temps per zona de FC", hovermode="closest")


def workout_detail(w: pd.Series, heading: str = "subheader") -> None:
    raw = cm.raw_workout(w["key"])
    summ, fit, weather = _ext(raw, "SummaryExtension"), _ext(raw, "FitnessExtension"), _ext(raw, "WeatherExtension")
    title = raw.get("workoutName") or w["activitat"]
    (st.title if heading == "title" else st.subheader)(f"{title} · {w['start']:%d/%m/%Y %H:%M}")
    if raw.get("description"):
        st.caption(raw["description"])
    tipus = w.get("tipus") or activity_name(w.get("activity_id"))
    use_pace = tipus in analytics.FOOT
    m = st.columns(6)
    m[0].metric("Durada", cm.fmt_dur(w["total_time_s"]))
    m[1].metric("Distància", f"{w['km']:.2f} km" if pd.notna(w["km"]) and w["km"] > 0 else "—")
    if use_pace and pd.notna(w["km"]) and w["km"] > 0:
        m[2].metric("Ritme mitjà (/km)", cm.fmt_pace(w["total_time_s"] / 60 / w["km"]).replace(" /km", ""))
    else:
        m[2].metric("Velocitat mitjana", f"{w['km'] / w['hores']:.1f} km/h" if w["hores"] and w["km"] else "—")
    m[3].metric("Desnivell (m)", f"↑{w['ascent_m']:.0f} ↓{w['descent_m']:.0f}" if pd.notna(w["ascent_m"]) else "—")
    m[4].metric("FC mitjana / màx.", f"{w['avg_hr']:.0f} / {w['max_hr']:.0f}" if pd.notna(w["avg_hr"]) else "—")
    m[5].metric("Energia", f"{w['energy_kcal']:.0f} kcal" if pd.notna(w["energy_kcal"]) else "—")
    m = st.columns(6)
    m[0].metric("Efecte d'entrenament", f"{w['pte']:.1f}" if pd.notna(w["pte"]) else "—")
    m[1].metric("EPOC màxim", f"{w['peak_epoc']:.0f}" if pd.notna(w["peak_epoc"]) else "—")
    m[2].metric("Recuperació", f"{w['recovery_time_s'] / 3600:.0f} h" if pd.notna(w["recovery_time_s"]) else "—")
    m[3].metric("TSS", f"{w['tss']:.0f}" if pd.notna(w["tss"]) else "—")
    m[4].metric("VO2max estimat", f"{fit.get('vo2Max'):.1f}" if fit.get("vo2Max") else "—")
    m[5].metric("Sensació", FEELINGS.get(summ.get("feeling"), "—"))
    if weather.get("temperature") is not None:
        st.caption(f"Meteorologia: {weather['temperature'] - 273.15:.0f} °C, humitat {weather.get('humidity', '—')} %, "
                   f"vent {weather.get('windSpeed', 0):.1f} m/s")

    smp = cm.samples(w["key"])
    ev = cm.events(w["key"]) if not smp.empty else pd.DataFrame()
    foot = tipus in analytics.FOOT
    if not smp.empty:
        smp = smp.assign(km=smp["distance"] / 1000)
        if foot and smp["speed"].notna().sum() > 60 and smp["altitude"].notna().sum() > 60:
            g = analytics.gap_speed(smp.assign(altitude=smp["altitude"].ffill()))
            if g.mean() > 0.3:
                st.caption(f"Ritme ajustat al pendent (GAP): **{cm.fmt_pace(1000 / g.mean() / 60)}** · "
                           f"VAM en pujada: **{(analytics.vam(smp) or 0):.0f} m/h**")
    tabs = st.tabs(["Gràfics", "Mapa", "Voltes i intervals", "Zones", "Pujades", "Natació", "Notes", "Exporta",
                    "Dades en brut"])
    highlight, xcol = None, "min"
    with tabs[0]:
        if smp.empty:
            st.info("Aquest entrenament no té mostres (afegit manualment o pendent de sincronitzar).")
        else:
            c1, c2 = st.columns(2)
            x_mode = c1.segmented_control("Eix X", ["Temps", "Distància"], default="Temps", key="xmode") or "Temps"
            pace = c2.toggle("Ritme en lloc de velocitat", value=use_pace, key="pace")
            xcol = "km" if x_mode == "Distància" and smp["km"].notna().sum() > 10 else "min"
            highlight = dx.range_selector(smp, xcol, foot)
            fig = channel_charts(smp, x_mode, pace, highlight)
            if fig:
                cm.show(fig, key="channels")
    with tabs[1]:
        gps = smp[["lat", "lon"]].dropna() if not smp.empty else pd.DataFrame()
        if len(gps) < 3:
            st.info("Sense GPS.")
        else:
            c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
            color_by = c1.segmented_control("Color del traçat", ["Activitat"] + list(dx.METRIC_COLORS),
                                            default="Activitat", key="track_color") or "Activitat"
            tiles = cm.osm_toggle(c2, "tiles")
            if color_by == "Activitat":
                fam_color = cm.group_colors().get(w.get(cm.GCOL), cm.S1)
                cm.show(track_chart(gps, tiles, fam_color), key="track")
            else:
                cm.show(dx.colored_track(smp, color_by, tiles, highlight, xcol), key="track")
            if highlight:
                st.caption("El tram seleccionat a «Gràfics» es ressalta en negre.")
    with tabs[2]:
        if smp.empty:
            st.info("Sense mostres.")
        else:
            lp = analytics.laps(smp, cm.query(
                "SELECT t_ms, kind, raw FROM workout_events WHERE key=? ORDER BY t_ms", (w["key"],)))
            if not lp.empty:
                dx.intervals_section(lp, foot)
                st.markdown("**Voltes del rellotge**")
                view = lp.assign(durada=lp["durada_s"].map(cm.fmt_dur), ritme=lp["ritme_min_km"].map(cm.fmt_pace),
                                 km=lp["distancia_m"] / 1000)
                st.dataframe(cm.rnd(view[["volta", "tipus", "durada", "km", "ritme", "fc_mitjana", "fc_max",
                                          "pujada_m", "baixada_m"]], 2), width="stretch", hide_index=True)
            sp = analytics.km_splits(smp)
            if not sp.empty:
                fig = go.Figure(go.Bar(x=sp["parcial"], y=sp["ritme_min_km"] if use_pace else 60 / sp["ritme_min_km"],
                                       marker_color=cm.S1,
                                       hovertemplate=("%{y:.2f} min/km" if use_pace else "%{y:.1f} km/h") + "<extra></extra>"))
                fig.update_xaxes(title="Quilòmetre", dtick=1 if len(sp) <= 30 else None)
                fig.update_yaxes(title="min/km" if use_pace else "km/h", autorange="reversed" if use_pace else True)
                cm.show(cm.fig_done(fig, 300, title="Parcials per quilòmetre", hovermode="closest"),
                        cm.rnd(sp.assign(durada=sp["durada_s"].map(cm.fmt_dur), ritme=sp["ritme_min_km"].map(cm.fmt_pace))
                               [["parcial", "durada", "ritme", "fc_mitjana", "desnivell_m"]], 1))
            if lp.empty and sp.empty:
                st.info("Sense voltes ni distància registrada.")
    with tabs[3]:
        z = analytics.hr_zones(raw)
        if z.empty:
            st.info("Sense zones calculades pel rellotge.")
        else:
            cm.show(zones_chart(z), cm.rnd(z.assign(minuts=z["temps_s"] / 60), 1))
        if not smp.empty:
            dx.own_zones_section(smp, foot)
    with tabs[4]:
        if smp.empty or smp["altitude"].notna().sum() < 60:
            st.info("Sense dades d'altitud.")
        else:
            dx.climbs_section(smp)
    with tabs[5]:
        sw = analytics.swim_lengths(ev) if not ev.empty else pd.DataFrame()
        if sw.empty:
            st.info("No és un entrenament de piscina.")
        else:
            swim_section(sw)
    with tabs[6]:
        dx.notes_section(w)
    with tabs[7]:
        dx.export_section(w, smp)
    with tabs[8]:
        st.json(raw, expanded=False)


def swim_section(sw: pd.DataFrame) -> None:
    """Llargs de piscina: durada per llarg acolorida per estil i resum per estil."""
    styles = [s for s in sw["estil"].dropna().unique()]
    fig = go.Figure()
    for i, sty in enumerate(styles):
        g = sw[sw["estil"] == sty]
        fig.add_trace(go.Bar(x=g["llarg"], y=g["durada_s"], name=str(sty), marker_color=cm.PAL[i % len(cm.PAL)],
                             hovertemplate="%{y:.1f} s<extra>" + str(sty) + "</extra>"))
    fig.update_xaxes(title="Llarg")
    fig.update_yaxes(title="Segons")
    cm.show(cm.fig_done(fig, 300, title=f"{len(sw)} llargs", hovermode="closest", barmode="overlay"))
    summ = sw.groupby("estil").agg(llargs=("llarg", "count"), mitjana_s=("durada_s", "mean"),
                                   millor_s=("durada_s", "min"), desviacio_s=("durada_s", "std")).reset_index()
    st.dataframe(cm.rnd(summ, 1), width="stretch", hide_index=True)
    st.caption("La regularitat (desviació) entre llargs és un bon indicador de la tècnica i del ritme.")


def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W_all = cm.workouts()
    W = W_all[cm.in_range(W_all["start"], d0, d1)] if not W_all.empty else W_all
    st.title("Entrenaments")
    if W.empty:
        st.info("Cap entrenament en aquest període.")
        return
    c1, c2 = st.columns([3, 1])
    acts = c1.multiselect("Activitat", sorted(W["activitat"].unique()), key="acts")
    q = c2.text_input("Cerca (nom o descripció)", key="q")
    WL = W[W["activitat"].isin(acts)] if acts else W
    if q:
        keys = set(cm.query("SELECT key FROM workouts WHERE json_extract(raw,'$.workoutName') LIKE ? "
                            "OR json_extract(raw,'$.description') LIKE ?", (f"%{q}%", f"%{q}%"))["key"])
        WL = WL[WL["key"].isin(keys)]
    if WL.empty:
        st.info("Cap resultat.")
        return
    view = WL[["start", "activitat", "hores", "km", "ascent_m", "avg_hr", "max_hr", "energy_kcal", "tss", "pte",
               "sml_status", "key"]].rename(columns={
                   "start": "inici", "ascent_m": "desnivell_m", "avg_hr": "fc_mitjana", "max_hr": "fc_max",
                   "energy_kcal": "kcal", "pte": "efecte", "sml_status": "mostres"})
    sel = st.dataframe(cm.rnd(view, 2), width="stretch", hide_index=True, height=300, on_select="rerun",
                       selection_mode="single-row", key="wtable",
                       column_config={"key": None,
                                      "inici": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
    rows = sel.selection.rows if sel and sel.selection else []
    w = WL.iloc[rows[0]] if rows else WL.iloc[0]
    st.session_state["selected_workout"] = w["key"]
    if st.button("Obre la fitxa", icon=":material/open_in_full:"):
        from mhounto.dashboard import nav
        nav.open_workout(w["key"], "entrenaments")
    workout_detail(w)
