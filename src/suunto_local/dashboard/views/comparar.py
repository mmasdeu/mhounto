"""Comparació de dos entrenaments superposats."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from suunto_local.dashboard import common as cm

CHANNELS = [("hr", "FC (bpm)"), ("altitude", "Altitud (m)"), ("kmh", "Velocitat (km/h)"),
            ("cadence", "Cadència (/min)"), ("power", "Potència (W)")]


def render() -> None:
    cm.require_db()
    W = cm.workouts()
    st.title("Comparar entrenaments")
    W = W[W["sml_status"] == "ok"]
    if len(W) < 2:
        st.info("Calen almenys dos entrenaments amb mostres.")
        return
    acts = sorted(W["activitat"].unique())
    act = st.selectbox("Activitat", ["Totes"] + acts, key="cmp_act")
    Wa = W if act == "Totes" else W[W["activitat"] == act]
    labels = {r.key: cm.workout_label(r._asdict()) for r in Wa.itertuples()}
    keys = list(labels)
    c1, c2 = st.columns(2)
    k1 = c1.selectbox("Entrenament A", keys, format_func=labels.get, index=0, key="cmp_a")
    k2 = c2.selectbox("Entrenament B", keys, format_func=labels.get, index=min(1, len(keys) - 1), key="cmp_b")
    x_mode = st.segmented_control("Eix X", ["Distància", "Temps"], default="Distància", key="cmp_x") or "Distància"

    a = cm.samples(k1).assign(serie="A")
    b = cm.samples(k2).assign(serie="B")
    for df in (a, b):
        df["kmh"] = df["speed"] * 3.6
        df["km"] = (df["distance"] - df["distance"].dropna().iloc[0]) / 1000 if df["distance"].notna().any() else None
    xcol = "km" if x_mode == "Distància" and a["km"].notna().any() and b["km"].notna().any() else "min"
    chans = [(c, l) for c, l in CHANNELS if a[c].notna().sum() > 10 and b[c].notna().sum() > 10]

    rows = []
    for k, s in (("A", W.set_index("key").loc[k1]), ("B", W.set_index("key").loc[k2])):
        rows.append({"": k, "data": f"{s['start']:%d/%m/%Y}", "activitat": s["activitat"],
                     "durada": cm.fmt_dur(s["total_time_s"]), "km": s["km"], "desnivell_m": s["ascent_m"],
                     "fc_mitjana": s["avg_hr"], "fc_max": s["max_hr"], "kcal": s["energy_kcal"], "TSS": s["tss"]})
    st.dataframe(cm.rnd(pd.DataFrame(rows), 1), width="stretch", hide_index=True)

    if not chans:
        st.info("No hi ha canals comuns per comparar.")
        return
    fig = make_subplots(rows=len(chans), cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        subplot_titles=[l for _, l in chans])
    for i, (col, lab) in enumerate(chans, 1):
        for df, color, name in ((a, cm.S1, "A"), (b, cm.S2, "B")):
            s = df[[xcol, col]].dropna()
            fig.add_trace(go.Scattergl(x=s[xcol], y=s[col], mode="lines", name=name, legendgroup=name,
                                       showlegend=i == 1, line=dict(color=color, width=1.5),
                                       hovertemplate=f"{name}: " + "%{y:.1f}<extra></extra>"), row=i, col=1)
    fig.update_xaxes(title_text="Distància (km)" if xcol == "km" else "Minuts", row=len(chans), col=1)
    fig.update_annotations(font=dict(size=12, color=cm.C["ink2"]), x=0, xanchor="left")
    cm.show(cm.fig_done(fig, 150 * len(chans) + 80, hovermode="x"))
