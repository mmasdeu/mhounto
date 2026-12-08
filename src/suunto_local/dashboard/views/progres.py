"""Progrés: càrrega d'entrenament (CTL/ATL/TSB), VO2max i estadístiques per període."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from suunto_local import analytics
from suunto_local.dashboard import common as cm

METRICS = {"Hores": "hores", "Distància (km)": "km", "Desnivell (m)": "ascent_m", "Entrenaments": "key",
           "Energia (kcal)": "energy_kcal", "TSS": "tss"}


def render() -> None:
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    W_all = cm.workouts()
    st.title("Progrés")
    if W_all.empty:
        st.info("Cap entrenament.")
        return

    # --- càrrega: es calcula sobre tot l'historial i es mostra el període
    daily = W_all.groupby(W_all["start"].dt.normalize())["tss"].sum()
    tl = analytics.training_load(daily)
    view = tl[(tl.index >= pd.Timestamp(d0)) & (tl.index <= pd.Timestamp(d1))].reset_index()
    if not view.empty:
        last = view.iloc[-1]
        c = st.columns(3)
        c[0].metric("Forma física (CTL)", f"{last['ctl']:.0f}",
                    f"{last['ctl'] - view.iloc[max(0, len(view) - 8)]['ctl']:+.1f} en 7 dies")
        c[1].metric("Fatiga (ATL)", f"{last['atl']:.0f}")
        state = ("Fresc" if last["tsb"] > 5 else "Equilibrat" if last["tsb"] > -10
                 else "Productiu" if last["tsb"] > -30 else "Sobrecàrrega")
        c[2].metric("Frescor (TSB)", f"{last['tsb']:+.0f} · {state}")
        st.caption("CTL = mitjana exponencial de 42 dies del TSS diari; ATL = 7 dies; TSB = CTL − ATL del dia anterior. "
                   "Mateix model que el «Progress» de l'app de Suunto (basat en TrainingPeaks).")
        fig = go.Figure([
            go.Scatter(x=view["dia"], y=view["ctl"], name="Forma física (CTL)", line=dict(color=cm.S1, width=2)),
            go.Scatter(x=view["dia"], y=view["atl"], name="Fatiga (ATL)", line=dict(color=cm.S2, width=2)),
        ])
        fig.update_traces(hovertemplate="%{y:.0f}")
        cm.show(cm.fig_done(fig, 320, title="Càrrega d'entrenament", yaxis_title="TSS/dia"), cm.rnd(view, 1))
        fig = go.Figure(go.Bar(x=view["dia"], y=view["tsb"], hovertemplate="%{y:+.0f}<extra></extra>",
                               marker_color=[cm.PAL[0] if v >= 0 else cm.PAL[7] for v in view["tsb"]]))
        fig.add_hline(y=0, line_color=cm.C["axis"], line_width=1)
        cm.show(cm.fig_done(fig, 260, title="Frescor (TSB): positiu = descansat, negatiu = fatigat",
                            hovermode="closest", bargap=0.05))

    # --- VO2max
    vo = W_all.dropna(subset=["vo2max"])
    vo = vo[cm.in_range(vo["start"], d0, d1)]
    if not vo.empty:
        vo = vo.sort_values("start")
        roll = vo.set_index("start")["vo2max"].rolling("30D").median().reset_index()
        fig = go.Figure([
            go.Scatter(x=vo["start"], y=vo["vo2max"], mode="markers", name="Per entrenament",
                       marker=dict(size=8, color=cm.S1, opacity=0.45, line=dict(width=0))),
            go.Scatter(x=roll["start"], y=roll["vo2max"], mode="lines", name="Mediana 30 dies",
                       line=dict(color=cm.S1, width=2)),
        ])
        fig.update_traces(hovertemplate="%{y:.1f}")
        cm.show(cm.fig_done(fig, 300, title="VO2max estimat (FitnessExtension)", yaxis_title="ml/kg/min"),
                cm.rnd(vo[["start", "activitat", "vo2max"]], 1))

    # --- estadístiques per període
    st.subheader("Estadístiques")
    c1, c2, c3 = st.columns(3)
    period = c1.segmented_control("Agrupa per", ["Setmana", "Mes", "Any"], default="Mes", key="stat_p") or "Mes"
    metric = c2.selectbox("Mesura", list(METRICS), key="stat_m")
    acts = c3.multiselect("Activitats", sorted(W_all["activitat"].unique()), key="stat_a")
    W = W_all[W_all["activitat"].isin(acts)] if acts else W_all
    col = METRICS[metric]
    agg = "count" if col == "key" else "sum"
    freq = {"Setmana": "W-SUN", "Mes": "M", "Any": "Y"}[period]
    Wp = W[cm.in_range(W["start"], d0, d1)]
    g = Wp.groupby(Wp["start"].dt.to_period(freq).dt.start_time)[col].agg(agg)
    fig = go.Figure(go.Bar(x=g.index, y=g.values, marker_color=cm.S1, hovertemplate="%{y:,.1f}<extra></extra>"))
    cm.show(cm.fig_done(fig, 300, title=f"{metric} per {period.lower()}", hovermode="closest"),
            g.rename(metric).round(1).reset_index().rename(columns={"start": period.lower()}))

    # --- comparació entre anys (acumulat)
    years = sorted(W["start"].dt.year.unique())[-len(cm.PAL):]
    fig = go.Figure()
    for i, y in enumerate(years):
        wy = W[W["start"].dt.year == y].sort_values("start")
        if wy.empty:
            continue
        doy = wy["start"].dt.dayofyear
        val = (wy[col].notna().astype(int) if col == "key" else wy[col].fillna(0)).cumsum()
        fig.add_trace(go.Scatter(x=doy, y=val, mode="lines", name=str(y), line=dict(color=cm.PAL[i], width=2),
                                 line_shape="hv", hovertemplate=f"{y}: " + "%{y:,.0f}<extra></extra>"))
    fig.update_xaxes(title="Dia de l'any", range=[1, 366])
    cm.show(cm.fig_done(fig, 340, title=f"{metric} acumulat per any", hovermode="x"))
