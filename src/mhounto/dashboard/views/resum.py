"""Resum del període: totals, hores per setmana o mes i desglossament per activitat."""
from __future__ import annotations

import plotly.express as px
import streamlit as st

from mhounto.dashboard import common as cm

def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W_all = cm.workouts()
    if W_all.empty:
        st.info("Cap entrenament.")
        return
    W = W_all[cm.in_range(W_all["start"], d0, d1)]
    colors = cm.group_colors()
    span = (d1 - d0).days

    st.title("Resum")
    c = st.columns(5)
    c[0].metric("Entrenaments", f"{len(W)}")
    n = lambda x: f"{x:,.0f}".replace(",", ".")  # noqa: E731
    c[1].metric("Temps (h)", n(W["hores"].sum()))
    c[2].metric("Distància (km)", n(W["km"].sum()))
    c[3].metric("Desnivell + (m)", n(W["ascent_m"].sum()))
    c[4].metric("Energia (kcal)", n(W["energy_kcal"].sum()))


    if len(W):
        monthly = span > 730
        g = (W.assign(periode=W["start"].dt.to_period("M" if monthly else "W-SUN").dt.start_time)
              .groupby(["periode", cm.GCOL], as_index=False)["hores"].sum())
        order = cm.group_order(g[cm.GCOL])
        fig = px.bar(g, x="periode", y="hores", color=cm.GCOL, color_discrete_map=colors,
                     category_orders={cm.GCOL: order}, labels={"periode": "", "hores": "Hores", cm.GCOL: ""})
        fig.update_traces(marker_line_color=cm.C["surface"], marker_line_width=2, hovertemplate="%{y:.1f} h")
        # «Altres» amb farciment buit i vora, coherent amb el calendari
        for grp in order:
            if cm.is_hollow(grp):
                fig.update_traces(selector=dict(name=grp), marker_color=cm.C["surface"],
                                  marker_line_color=colors[grp], marker_line_width=1.5)
        cm.show(cm.fig_done(fig, 360, title=f"Hores d'entrenament per {'mes' if monthly else 'setmana'}",
                            barmode="stack"),
                g.pivot_table(index="periode", columns=cm.GCOL, values="hores", fill_value=0).round(2).reset_index())

        t = (W.groupby(["familia", "activitat"])
               .agg(entrenaments=("key", "count"), hores=("hores", "sum"), km=("km", "sum"),
                    desnivell_m=("ascent_m", "sum"), kcal=("energy_kcal", "sum"), fc_mitjana=("avg_hr", "mean"))
               .sort_values("hores", ascending=False).round(1).reset_index())
        st.subheader("Per activitat")
        st.dataframe(t, width="stretch", hide_index=True)
