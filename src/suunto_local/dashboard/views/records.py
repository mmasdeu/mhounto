"""Rècords personals: millors marques per distància i màxims per activitat."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from suunto_local.analytics import BEST_EFFORT_LABELS
from suunto_local.dashboard import common as cm


def render() -> None:
    cm.require_db()
    W = cm.workouts()
    st.title("Rècords personals")
    if W.empty:
        st.info("Cap entrenament.")
        return
    acts = sorted(W["activitat"].unique())
    default = next((a for a in ("Running", "Trail running", "Hiking") if a in acts), acts[0])
    act = st.selectbox("Activitat", acts, index=acts.index(default), key="rec_act")
    Wa = W[W["activitat"] == act]

    be = cm.query("SELECT key, distance_m, time_s, t_start FROM best_efforts")
    be = be.merge(Wa[["key", "start"]], on="key")
    if be.empty:
        st.info("Encara no hi ha millors marques calculades per a aquesta activitat "
                "(executa `suunto-local reparse` si acabes d'actualitzar).")
    else:
        best = be.loc[be.groupby("distance_m")["time_s"].idxmin()].sort_values("distance_m")
        st.subheader("Millors marques")
        cols = st.columns(min(5, len(best)))
        for i, r in enumerate(best.itertuples()):
            cols[i % len(cols)].metric(BEST_EFFORT_LABELS.get(r.distance_m, f"{r.distance_m:.0f} m"),
                                       cm.fmt_dur(r.time_s),
                                       f"{cm.fmt_pace(r.time_s / 60 / (r.distance_m / 1000))} · {r.start:%d/%m/%Y}",
                                       delta_color="off")
        dist = st.segmented_control("Evolució de la distància", list(best["distance_m"]),
                                    format_func=lambda d: BEST_EFFORT_LABELS.get(d, f"{d:.0f} m"),
                                    default=list(best["distance_m"])[min(1, len(best) - 1)], key="rec_d")
        if dist:
            e = be[be["distance_m"] == dist].sort_values("start")
            e = e.assign(record=e["time_s"].cummin(), min=e["time_s"] / 60)
            fig = go.Figure([
                go.Scatter(x=e["start"], y=e["min"], mode="markers", name="Entrenament",
                           marker=dict(size=8, color=cm.S1, opacity=0.45),
                           customdata=e["time_s"].map(cm.fmt_dur), hovertemplate="%{customdata}<extra></extra>"),
                go.Scatter(x=e["start"], y=e["record"] / 60, mode="lines", line_shape="hv", name="Rècord vigent",
                           line=dict(color=cm.S1, width=2), hoverinfo="skip"),
            ])
            fig.update_yaxes(title="Minuts", autorange="reversed")
            cm.show(cm.fig_done(fig, 320, title=f"Evolució: {BEST_EFFORT_LABELS.get(dist, dist)}",
                                hovermode="closest"),
                    e.assign(temps=e["time_s"].map(cm.fmt_dur))[["start", "temps"]].sort_values("start", ascending=False))
        st.caption("Temps transcorregut mínim per cobrir la distància dins d'un entrenament (finestra lliscant "
                   "sobre les mostres de 1 s).")

    st.subheader("Màxims")
    tops = {
        "Distància més llarga": ("km", "{:.2f} km"),
        "Durada més llarga": ("hores", None),
        "Més desnivell positiu": ("ascent_m", "{:.0f} m"),
        "Altitud màxima": ("max_alt_m", "{:.0f} m"),
        "FC màxima": ("max_hr", "{:.0f} bpm"),
        "Més energia": ("energy_kcal", "{:.0f} kcal"),
    }
    cols = st.columns(3)
    for i, (label, (col, fmt)) in enumerate(tops.items()):
        s = Wa.dropna(subset=[col])
        s = s[s[col] > 0]
        if s.empty:
            continue
        r = s.loc[s[col].idxmax()]
        val = cm.fmt_h(r[col]) if fmt is None else fmt.format(r[col])
        cols[i % 3].metric(label, val, f"{r['start']:%d/%m/%Y}", delta_color="off")

    st.subheader("Rànquing")
    col = st.selectbox("Ordena per", list(tops), key="rec_rank")
    c = tops[col][0]
    top = Wa.dropna(subset=[c]).nlargest(15, c)[["start", "activitat", "hores", "km", "ascent_m", "max_alt_m",
                                                  "max_hr", "energy_kcal"]]
    st.dataframe(cm.rnd(top, 2), width="stretch", hide_index=True,
                 column_config={"start": st.column_config.DatetimeColumn("inici", format="DD/MM/YYYY")})
