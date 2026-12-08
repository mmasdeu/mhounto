"""Mapa de calor de tots els recorreguts del període."""
from __future__ import annotations

import math

import plotly.graph_objects as go
import streamlit as st

from mhounto.dashboard import common as cm


def main_area(pts, cell_deg: float = 0.5, radius_deg: float = 0.75):
    """Enquadrament de la zona amb més punts: cel·la de 0,5° més poblada i els punts del voltant
    (percentils 2–98, amb marge). Retorna ((lat0, lat1), (lon0, lon1))."""
    cells = ((pts["lat"] / cell_deg).round() * cell_deg).astype(str) + "," + \
            ((pts["lon"] / cell_deg).round() * cell_deg).astype(str)
    clat, clon = map(float, cells.value_counts().index[0].split(","))
    near = pts[((pts["lat"] - clat).abs() <= radius_deg) & ((pts["lon"] - clon).abs() <= radius_deg)]
    la0, la1 = near["lat"].quantile([0.02, 0.98])
    lo0, lo1 = near["lon"].quantile([0.02, 0.98])
    pla, plo = max((la1 - la0) * 0.1, 0.005), max((lo1 - lo0) * 0.1, 0.005)
    return (la0 - pla, la1 + pla), (lo0 - plo, lo1 + plo)


def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W = cm.workouts()
    W = W[cm.in_range(W["start"], d0, d1) & (W["sml_status"] == "ok")]
    st.title("Mapa de calor")
    if W.empty:
        st.info("Cap entrenament amb mostres en aquest període.")
        return
    c1, c2, c3, c4 = st.columns([3, 1.2, 1, 1], vertical_alignment="bottom")
    acts = c1.multiselect("Activitats", sorted(W["activitat"].unique()), key="map_acts")
    step = c2.selectbox("Resolució", [5, 10, 30], index=1, format_func=lambda s: f"1 punt / {s} s", key="map_step")
    zone = c3.segmented_control("Zona", ["Principal", "Tot"], default="Principal", key="map_zone") or "Principal"
    tiles = cm.osm_toggle(c4, "map_tiles")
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
    bbox = main_area(pts) if zone == "Principal" else None
    colors = cm.group_colors()
    pts = pts.merge(W[["key", cm.GCOL, "start"]], on="key")
    # Els grups amb més recorreguts es dibuixen primer, perquè els minoritaris quedin visibles a sobre.
    fams = list(pts.groupby(cm.GCOL)["key"].nunique().sort_values(ascending=False).index)
    legend_order = cm.group_order(fams)
    geo = "map" if tiles else "xy"
    labels = {r.key: f"{r.start:%d/%m/%Y} · {r.activitat}" + (f" · {r.km:.1f} km" if r.km and r.km > 0 else "")
              for r in W.itertuples()}
    fig = go.Figure()
    for fam in fams:
        g = pts[pts[cm.GCOL] == fam].sort_values(["start", "key"], kind="stable")
        lat, lon, keys, text = [], [], [], []
        for k, w in g.groupby("key", sort=False):  # una línia per entrenament, separades per None
            n = len(w)
            lat += list(w["lat"]) + [None]
            lon += list(w["lon"]) + [None]
            keys += [k] * n + [None]
            label = labels.get(k, "")
            text += [label] * n + [None]
        other = cm.is_hollow(fam)
        line = dict(color=colors[fam], width=1.5 if tiles else 1)
        # marcadors invisibles: fan que cada recorregut es pugui clicar i mostri l'activitat en passar-hi
        marker = dict(size=7, opacity=0)
        common = dict(name=fam, legendgroup=fam, showlegend=False, customdata=keys, text=text,
                      hovertemplate="%{text}<extra></extra>", marker=marker,
                      selected=dict(marker=dict(opacity=0)), unselected=dict(marker=dict(opacity=0)))
        if geo == "map":
            fig.add_trace(go.Scattermap(lat=lat, lon=lon, mode="lines+markers", line=line, opacity=0.55, **common))
        else:
            # «Altres» amb línia discontínua (codificació secundària, com l'anell buit del calendari)
            fig.add_trace(go.Scattergl(x=lon, y=lat, mode="lines+markers", opacity=0.4, connectgaps=False,
                                       line=dict(**line, dash="dot" if other else "solid"), **common))
    # Entrades de llegenda opaques (l'opacitat de les línies apagaria els colors de la llegenda)
    for fam in legend_order:
        n = pts.loc[pts[cm.GCOL] == fam, "key"].nunique()
        style = dict(color=colors[fam], width=3)
        if geo == "map":
            fig.add_trace(go.Scattermap(lat=[None], lon=[None], mode="lines", line=style, legendgroup=fam,
                                        name=f"{fam} ({n})"))
        else:
            fig.add_trace(go.Scattergl(x=[None], y=[None], mode="lines", legendgroup=fam, name=f"{fam} ({n})",
                                       line=dict(**style, dash="dot" if cm.is_hollow(fam) else "solid")))
    if tiles:
        view = cm.map_view(bbox[0], bbox[1], pad=0) if bbox else cm.map_view(pts["lat"], pts["lon"])
        fig.update_layout(map=dict(style="open-street-map", **view))
        cm.fig_done(fig, 720, hovermode="closest", title="Recorreguts per activitat")
    else:
        ref_lat = (bbox[0][0] + bbox[0][1]) / 2 if bbox else pts["lat"].median()
        fig.update_yaxes(scaleanchor="x", scaleratio=1 / max(0.2, math.cos(math.radians(ref_lat))),
                         showticklabels=False, showgrid=False, showline=False,
                         range=list(bbox[0]) if bbox else None)
        fig.update_xaxes(showticklabels=False, showgrid=False, showline=False, range=list(bbox[1]) if bbox else None)
        cm.fig_done(fig, 720, hovermode="closest",
                    title="Recorreguts per activitat (sense connexió externa; fes zoom per apropar-te)")
    # amb una entrada per activitat la llegenda pot ocupar diverses línies: a sota del mapa
    fig.update_layout(clickmode="event+select", dragmode="zoom" if not tiles else "pan",
                      legend=dict(orientation="h", yref="paper", y=-0.02, yanchor="top", x=0, xanchor="left"),
                      margin=dict(t=48, b=70))
    ev = st.plotly_chart(fig, width="stretch", theme=None, on_select="rerun", selection_mode="points",
                         key=f"heat_{st.session_state.get('nav_nonce', 0)}",
                         config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})
    pts_sel = (ev.selection.points if ev and getattr(ev, "selection", None) else []) or []
    clicked = [p.get("customdata") for p in pts_sel if isinstance(p.get("customdata"), str)]
    if clicked:
        from mhounto.dashboard import nav
        nav.open_workout(clicked[0], "mapa")
    st.caption("Clica un recorregut per obrir-ne la fitxa. Clica una entrada de la llegenda per amagar-la o mostrar-la; "
               "doble clic per veure-la sola. "
               "Les zones per on has passat més sovint queden més intenses per acumulació. "
               "«Principal» enquadra la zona amb més activitat; doble clic sobre el mapa per veure-ho tot.")
