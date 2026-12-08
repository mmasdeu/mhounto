"""Resum del període i calendari d'entrenaments."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from suunto_local.dashboard import common as cm
from suunto_local.dashboard import theme

WEEKDAYS = ["Dl", "Dt", "Dc", "Dj", "Dv", "Ds", "Dg"]


def calendar(W_all: pd.DataFrame, year: int) -> go.Figure:
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    w = W_all[W_all["start"].dt.year == year]
    per_day = w.groupby(w["start"].dt.normalize()).agg(
        hores=("hores", "sum"), n=("key", "count"),
        activitats=("activitat", lambda s: ", ".join(sorted(set(s)))))
    cal = pd.DataFrame(index=days).join(per_day)
    cal["hores"] = cal["hores"].fillna(0)
    # setmana dins de l'any (columna) i dia de la setmana (fila)
    first_monday = days[0] - pd.Timedelta(days=days[0].weekday())
    cal["col"] = ((cal.index - first_monday).days // 7)
    cal["row"] = cal.index.weekday
    z = cal.pivot(index="row", columns="col", values="hores").reindex(range(7))
    text = cal.assign(t=[f"{d:%a %d/%m}<br>{h:.1f} h · {a}" if h > 0 else f"{d:%a %d/%m}<br>descans"
                         for d, h, a in zip(cal.index, cal["hores"], cal["activitats"].fillna(""))]) \
              .pivot(index="row", columns="col", values="t").reindex(range(7))
    scale = [[0, cm.C["grid"]], [1e-6, theme.SEQUENTIAL_BLUE[0]], [1, theme.SEQUENTIAL_BLUE[-1]]]
    fig = go.Figure(go.Heatmap(z=z.values, text=text.values, hovertemplate="%{text}<extra></extra>",
                               colorscale=scale, xgap=3, ygap=3, showscale=True,
                               zmin=0, zmax=max(3.0, float(cal["hores"].quantile(0.98))),
                               colorbar=dict(title="h", thickness=10)))
    months = pd.date_range(f"{year}-01-01", periods=12, freq="MS")
    fig.update_xaxes(tickvals=[((m - first_monday).days // 7) for m in months],
                     ticktext=[f"{m:%b}" for m in months], showgrid=False, showline=False)
    fig.update_yaxes(tickvals=list(range(7)), ticktext=WEEKDAYS, autorange="reversed", showgrid=False,
                     showline=False, scaleanchor="x")
    return cm.fig_done(fig, 260, title=f"Calendari {year}", hovermode="closest")


def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W_all = cm.workouts()
    if W_all.empty:
        st.info("Cap entrenament.")
        return
    W = W_all[cm.in_range(W_all["start"], d0, d1)]
    colors = cm.activity_colors()
    span = (d1 - d0).days

    st.title("Resum")
    c = st.columns(5)
    c[0].metric("Entrenaments", f"{len(W)}")
    n = lambda x: f"{x:,.0f}".replace(",", ".")  # noqa: E731
    c[1].metric("Temps (h)", n(W["hores"].sum()))
    c[2].metric("Distància (km)", n(W["km"].sum()))
    c[3].metric("Desnivell + (m)", n(W["ascent_m"].sum()))
    c[4].metric("Energia (kcal)", n(W["energy_kcal"].sum()))

    years = sorted(W_all["start"].dt.year.unique(), reverse=True)
    year = st.segmented_control("Any del calendari", years, default=years[0], key="cal_year") or years[0]
    cm.show(calendar(W_all, int(year)))

    if len(W):
        monthly = span > 730
        g = (W.assign(periode=W["start"].dt.to_period("M" if monthly else "W-SUN").dt.start_time)
              .groupby(["periode", "grup"], as_index=False)["hores"].sum())
        order = [a for a in colors if a in set(g["grup"])]
        fig = px.bar(g, x="periode", y="hores", color="grup", color_discrete_map=colors,
                     category_orders={"grup": order}, labels={"periode": "", "hores": "Hores", "grup": ""})
        fig.update_traces(marker_line_color=cm.C["surface"], marker_line_width=2, hovertemplate="%{y:.1f} h")
        cm.show(cm.fig_done(fig, 360, title=f"Hores d'entrenament per {'mes' if monthly else 'setmana'}",
                            barmode="stack"),
                g.pivot_table(index="periode", columns="grup", values="hores", fill_value=0).round(2).reset_index())

        t = (W.groupby("activitat")
               .agg(entrenaments=("key", "count"), hores=("hores", "sum"), km=("km", "sum"),
                    desnivell_m=("ascent_m", "sum"), kcal=("energy_kcal", "sum"), fc_mitjana=("avg_hr", "mean"))
               .sort_values("hores", ascending=False).round(1).reset_index())
        st.subheader("Per activitat")
        st.dataframe(t, width="stretch", hide_index=True)
