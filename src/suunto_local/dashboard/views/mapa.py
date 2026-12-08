"""Mapa de calor de tots els recorreguts del període."""
from __future__ import annotations

import math

import plotly.graph_objects as go
import streamlit as st

from suunto_local.dashboard import common as cm


def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W = cm.workouts()
    W = W[cm.in_range(W["start"], d0, d1) & (W["sml_status"] == "ok")]
    st.title("Mapa de calor")
    if W.empty:
        st.info("Cap entrenament amb mostres en aquest període.")
        return
    c1, c2, c3 = st.columns([3, 1, 1])
    acts = c1.multiselect("Activitats", sorted(W["activitat"].unique()), key="map_acts")
    step = c2.selectbox("Resolució", [5, 10, 30], index=1, format_func=lambda s: f"1 punt / {s} s", key="map_step")
    tiles = c3.toggle("Tessel·les OSM", value=False, key="map_tiles",
                      help="El navegador demanarà tessel·les d'OpenStreetMap de totes les zones visibles.")
    if acts:
        W = W[W["activitat"].isin(acts)]
    keys = tuple(W["key"])
    if not keys:
        return
    ph = ",".join("?" * len(keys))
    pts = cm.query(f"SELECT key, lat, lon FROM workout_samples WHERE key IN ({ph}) AND lat IS NOT NULL "
                   f"AND t % {int(step)} = 0", keys)
    if pts.empty:
        st.info("Sense GPS en aquests entrenaments.")
        return
    st.caption(f"{len(W)} entrenaments, {len(pts):,} punts".replace(",", "."))
    if tiles:
        fig = go.Figure(go.Densitymap(lat=pts["lat"], lon=pts["lon"], radius=4,
                                      colorscale=[[0, "rgba(37,125,224,0)"], [0.3, cm.S1], [1, "#0e3d7e"]],
                                      showscale=False, hoverinfo="skip"))
        fig.update_layout(map=dict(style="open-street-map", zoom=8,
                                   center=dict(lat=pts["lat"].median(), lon=pts["lon"].median())))
        cm.show(cm.fig_done(fig, 700, hovermode=False))
    else:
        # Una línia per entrenament (separades per None), traç fi i semitransparent: les zones
        # repetides s'enfosqueixen per acumulació.
        xs, ys = [], []
        for _, g in pts.groupby("key", sort=False):
            xs += list(g["lon"]) + [None]
            ys += list(g["lat"]) + [None]
        fig = go.Figure(go.Scattergl(x=xs, y=ys, mode="lines", line=dict(color=cm.S1, width=1),
                                     opacity=0.35, hoverinfo="skip", connectgaps=False))
        fig.update_yaxes(scaleanchor="x", scaleratio=1 / max(0.2, math.cos(math.radians(pts["lat"].median()))),
                         showticklabels=False, showgrid=False, showline=False)
        fig.update_xaxes(showticklabels=False, showgrid=False, showline=False)
        cm.show(cm.fig_done(fig, 700, hovermode=False, showlegend=False,
                            title="Recorreguts (sense connexió externa; fes zoom per apropar-te)"))
