"""Vista d'un dia: FC, passes, recursos, son i entrenaments al llarg del dia."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from suunto_local.dashboard import common as cm


def render() -> None:
    cm.require_db()
    st.title("Dia")
    last = cm.query("SELECT MAX(substr(local_ts,1,10)) d FROM wellness_activity")["d"].iloc[0]
    default = date.fromisoformat(last) if last else date.today()
    if "day" not in st.session_state:
        st.session_state["day"] = default

    def shift(n: int) -> None:
        st.session_state["day"] = st.session_state["day"] + timedelta(days=n)

    c1, c2, c3 = st.columns([2, 1, 1], vertical_alignment="bottom")
    day = c1.date_input("Dia", key="day")
    c2.button("◀ Anterior", on_click=shift, args=(-1,), width="stretch")
    c3.button("Següent ▶", on_click=shift, args=(1,), width="stretch")

    t0 = pd.Timestamp(day)
    t1 = t0 + pd.Timedelta(days=1)
    A = cm.activity((day - timedelta(days=1)).isoformat())
    A = A[(A["t"] >= t0) & (A["t"] < t1)]
    R = cm.recovery((day - timedelta(days=1)).isoformat())
    R = R[(R["t"] >= t0) & (R["t"] < t1)]
    S = cm.sleep((day - timedelta(days=2)).isoformat())
    S = S.assign(fi=S["t"] + pd.to_timedelta(S["duration_s"], unit="s"))
    S = S[(S["fi"] > t0) & (S["t"] < t1)]
    W = cm.workouts()
    W = W.assign(fi=W["start"] + pd.to_timedelta(W["total_time_s"], unit="s"))
    W = W[(W["fi"] > t0) & (W["start"] < t1)]

    if A.empty and R.empty:
        st.info("Sense dades 24/7 per a aquest dia.")
        return
    m = st.columns(5)
    m[0].metric("Passes", f"{A['steps'].sum():,.0f}".replace(",", "."))
    m[1].metric("Energia activa", f"{A['energy_kcal'].sum():.0f} kcal")
    m[2].metric("FC mínima / mitjana", f"{A['hr'].min():.0f} / {A['hr'].mean():.0f}" if A["hr"].notna().any() else "—")
    m[3].metric("Recursos (final del dia)", f"{R['balance'].iloc[-1] * 100:.0f} %" if not R.empty else "—")
    m[4].metric("Son", cm.fmt_h(S[~S["migdiada"]]["duration_s"].sum() / 3600) if not S.empty else "—")

    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        subplot_titles=["FC (bpm, blocs de 10 min)", "Passes (per 10 min)", "Recursos (%)"])
    fig.add_trace(go.Scatter(x=A["t"], y=A["hr"], mode="lines", line=dict(color=cm.S1, width=2),
                             hovertemplate="%{y:.0f} bpm"), row=1, col=1)
    fig.add_trace(go.Bar(x=A["t"], y=A["steps"], marker_color=cm.S1, hovertemplate="%{y:.0f}"), row=2, col=1)
    fig.add_trace(go.Scatter(x=R["t"], y=R["balance"] * 100, mode="lines", line=dict(color=cm.S1, width=2),
                             line_shape="hv", hovertemplate="%{y:.0f} %"), row=3, col=1)
    fig.update_yaxes(range=[0, 100], row=3, col=1)
    # franges de son i d'entrenament
    for _, s in S.iterrows():
        fig.add_vrect(x0=max(s["t"], t0), x1=min(s["fi"], t1), fillcolor=cm.C["grid"], opacity=0.6,
                      line_width=0, layer="below", annotation_text="son" if not s["migdiada"] else "migdiada",
                      annotation_position="top left", annotation_font_color=cm.C["ink2"], annotation_font_size=11)
    for _, w in W.iterrows():
        fig.add_vrect(x0=max(w["start"], t0), x1=min(w["fi"], t1), fillcolor=cm.PAL[1], opacity=0.15,
                      line_width=0, layer="below", annotation_text=w["activitat"], annotation_position="top left",
                      annotation_font_color=cm.C["ink2"], annotation_font_size=11)
    fig.update_xaxes(range=[t0, t1], dtick=3 * 3600 * 1000, tickformat="%H:%M")
    fig.update_annotations(font=dict(size=12, color=cm.C["ink2"]), selector=dict(xref="paper"))
    cm.show(cm.fig_done(fig, 620, showlegend=False, hovermode="x unified"))
    if not W.empty:
        st.markdown("**Entrenaments del dia**")
        st.dataframe(cm.rnd(W[["start", "activitat", "hores", "km", "avg_hr", "energy_kcal"]], 2),
                     width="stretch", hide_index=True)
