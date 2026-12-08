"""Benestar 24/7: activitat diària, recuperació, estrès i son."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from mhounto.dashboard import common as cm
from mhounto.dashboard import theme


def _setup():
    cm.require_db()
    d0, d1 = cm.period_sidebar()
    return d0, d1, d0.isoformat(), (d1 - d0).days


def render_activity() -> None:
    d0, d1, SINCE, span = _setup()
    st.title("Activitat 24/7")
    A = cm.activity(SINCE)
    A = A[cm.in_range(A["t"], d0, d1)]
    if A.empty:
        st.info("Sense dades d'activitat en aquest període.")
    else:
        day = A.groupby(A["t"].dt.normalize()).agg(passes=("steps", "sum"), kcal=("energy_kcal", "sum"),
                                                    fc_min=("hr", "min"), fc_mitjana=("hr", "mean"))
        day.index.name = "dia"
        day = cm.fill_days(day.reset_index(), "dia")
        c = st.columns(3)
        c[0].metric("Passes / dia (mitjana)", f"{day['passes'].mean():,.0f}".replace(",", "."))
        c[1].metric("Energia activa / dia", f"{day['kcal'].mean():.0f} kcal")
        c[2].metric("FC mínima diària (mediana)", f"{day['fc_min'].median():.0f} bpm")

        fig = go.Figure(go.Bar(x=day["dia"], y=day["passes"], marker_color=cm.S1, hovertemplate="%{y:,.0f} passes"))
        cm.show(cm.fig_done(fig, 300, title="Passes diàries"), day[["dia", "passes"]])

        roll = day.set_index("dia")["fc_min"].rolling("7D").mean().reset_index()
        fig = go.Figure([
            go.Scatter(x=day["dia"], y=day["fc_min"], mode="lines", name="Diària",
                       line=dict(color=theme.SEQUENTIAL_BLUE[2], width=1)),
            go.Scatter(x=roll["dia"], y=roll["fc_min"], mode="lines", name="Mitjana 7 dies",
                       line=dict(color=cm.S1, width=2)),
        ])
        fig.update_traces(hovertemplate="%{y:.0f} bpm")
        cm.show(cm.fig_done(fig, 300, title="FC mínima diària (blocs de 10 min)", yaxis_title="bpm"),
             cm.rnd(day[["dia", "fc_min", "fc_mitjana"]], 1))

        H = A[A["t"] >= A["t"].max() - pd.Timedelta(days=90)]
        hm = H.assign(dia=H["t"].dt.normalize(), hora=H["t"].dt.hour + H["t"].dt.minute / 60) \
              .pivot_table(index="hora", columns="dia", values="hr", aggfunc="mean")
        fig = go.Figure(go.Heatmap(z=hm.values, x=hm.columns, y=hm.index, colorscale=theme.SEQUENTIAL_BLUE,
                                   colorbar=dict(title="bpm", thickness=10),
                                   hovertemplate="%{x|%d/%m} %{y:.2f} h<br>%{z:.0f} bpm<extra></extra>"))
        fig.update_yaxes(title="Hora del dia", autorange="reversed", dtick=3)
        cm.show(cm.fig_done(fig, 380, title="FC al llarg del dia (darrers 90 dies del període)", hovermode="closest"))



def render_sleep() -> None:
    d0, d1, SINCE, span = _setup()
    st.title("Recuperació i son")
    R = cm.recovery(SINCE)
    R = R[cm.in_range(R["t"], d0, d1)]
    if not R.empty:
        rd = R.groupby(R["t"].dt.normalize()).agg(recursos=("balance", "mean"), minim=("balance", "min"))
        rd = (rd * 100).round(1)
        rd.index.name = "dia"
        rd = cm.fill_days(rd.reset_index(), "dia")
        fig = go.Figure([
            go.Scatter(x=rd["dia"], y=rd["recursos"], mode="lines", name="Mitjana diària", line=dict(color=cm.S1, width=2)),
            go.Scatter(x=rd["dia"], y=rd["minim"], mode="lines", name="Mínim diari", line=dict(color=cm.S2, width=2)),
        ])
        fig.update_traces(hovertemplate="%{y:.0f} %")
        fig.update_yaxes(range=[0, 100], ticksuffix=" %")
        cm.show(cm.fig_done(fig, 300, title="Recursos (recovery balance)"), rd)

        weekly = span > 120
        per = R["t"].dt.to_period("W-SUN").dt.start_time if weekly else R["t"].dt.normalize()
        st_cnt = (R.assign(dia=per, estat="Estat " + R["stress_state"].astype("Int64").astype(str))
                   .groupby(["dia", "estat"]).size().rename("n").reset_index())
        st_cnt["pct"] = 100 * st_cnt["n"] / st_cnt.groupby("dia")["n"].transform("sum")
        fig = px.bar(st_cnt, x="dia", y="pct", color="estat", color_discrete_sequence=theme.CATEGORICAL[cm.MODE],
                     category_orders={"estat": sorted(st_cnt["estat"].unique())},
                     labels={"dia": "", "pct": "% del temps registrat", "estat": ""})
        fig.update_traces(marker_line_color=cm.C["surface"], marker_line_width=2, hovertemplate="%{y:.0f} %")
        fig.update_yaxes(range=[0, 100], ticksuffix=" %")
        cm.show(cm.fig_done(fig, 300, barmode="stack",
                      title=f"Distribució dels estats d'estrès per {'setmana' if weekly else 'dia'} "
                            "(codis de Suunto, sense documentació oficial)"),
             cm.rnd(st_cnt.pivot_table(index="dia", columns="estat", values="pct", fill_value=0).reset_index(), 1))

    SL = cm.sleep(SINCE)
    SL = SL[cm.in_range(SL["t"], d0, d1)]
    if SL.empty:
        st.info("Sense dades de son en aquest període.")
    else:
        naps = st.toggle("Inclou migdiades", value=False)
        S = SL if naps else SL[~SL["migdiada"]]
        n = S.groupby("nit").agg(durada_h=("duration_s", "sum"), profund_h=("deep_s", "sum"),
                                 qualitat=("quality", "mean"), fc_min=("hr_min", "min"),
                                 fc_mitjana=("hr_avg", "mean")).reset_index()
        n["durada_h"] /= 3600
        n["profund_h"] /= 3600
        n["lleuger_h"] = n["durada_h"] - n["profund_h"]
        n = cm.fill_days(n, "nit")
        c = st.columns(3)
        c[0].metric("Son per nit (mitjana)", cm.fmt_h(n["durada_h"].mean()))
        c[1].metric("Son profund (mitjana)", cm.fmt_h(n["profund_h"].mean()))
        c[2].metric("Qualitat (mitjana)", f"{n['qualitat'].mean() * 100:.0f} %" if n["qualitat"].notna().any() else "—")
        fig = go.Figure([
            go.Bar(x=n["nit"], y=n["profund_h"], name="Profund", marker_color=theme.SEQUENTIAL_BLUE[5]),
            go.Bar(x=n["nit"], y=n["lleuger_h"], name="Resta", marker_color=theme.SEQUENTIAL_BLUE[2]),
        ])
        fig.update_traces(marker_line_color=cm.C["surface"], marker_line_width=1 if span > 120 else 2,
                          hovertemplate="%{y:.1f} h")
        cm.show(cm.fig_done(fig, 320, title="Son per nit", barmode="stack", yaxis_title="Hores"),
             cm.rnd(n, 2))
        fig = go.Figure([
            go.Scatter(x=n["nit"], y=n["fc_mitjana"], mode="lines", name="FC mitjana", line=dict(color=cm.S1, width=2)),
            go.Scatter(x=n["nit"], y=n["fc_min"], mode="lines", name="FC mínima", line=dict(color=cm.S2, width=2)),
        ])
        fig.update_traces(hovertemplate="%{y:.0f} bpm")
        cm.show(cm.fig_done(fig, 300, title="Freqüència cardíaca durant el son", yaxis_title="bpm"))

        sleep_regularity_section(SL[~SL["migdiada"]])


def _clock(h: float) -> str:
    if h is None or pd.isna(h):
        return "—"
    h = h % 24
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


def sleep_regularity_section(S: pd.DataFrame) -> None:
    """Regularitat: hora d'anar a dormir i de llevar-se (el son principal de cada nit)."""
    from mhounto import analytics

    if S.empty:
        return
    main = S.loc[S.groupby("nit")["duration_s"].idxmax()]
    r = analytics.sleep_regularity(main)
    st.subheader("Regularitat del son")
    sd_bed = r["anar_a_dormir_h"].std() * 60
    sd_wake = r["llevar_se_h"].std() * 60
    wk = r["nit"].dt.dayofweek
    weekend = r[wk.isin([4, 5])]["mig_h"].mean()     # nits de divendres i dissabte
    weekday = r[~wk.isin([4, 5])]["mig_h"].mean()
    c = st.columns(4)
    c[0].metric("Anar a dormir (mitjana)", _clock(r["anar_a_dormir_h"].mean()))
    c[1].metric("Llevar-se (mitjana)", _clock(r["llevar_se_h"].mean()))
    c[2].metric("Variabilitat", f"± {sd_bed:.0f} / ± {sd_wake:.0f} min",
                help="Desviació estàndard de l'hora d'anar a dormir / de llevar-se. Com més baixa, més regular.")
    c[3].metric("Jet lag social", f"{abs(weekend - weekday) * 60:.0f} min" if pd.notna(weekend) and pd.notna(weekday) else "—",
                help="Diferència del punt mig del son entre les nits de cap de setmana (dv i ds) i la resta.")
    roll = r.set_index("nit")[["anar_a_dormir_h", "llevar_se_h"]].rolling("7D").median().reset_index()
    fig = go.Figure()
    for col, name, color in (("anar_a_dormir_h", "Anar a dormir", cm.S1), ("llevar_se_h", "Llevar-se", cm.S2)):
        fig.add_trace(go.Scatter(x=r["nit"], y=r[col], mode="markers", name=name, legendgroup=name, showlegend=False,
                                 marker=dict(size=6, color=color, opacity=0.35),
                                 text=r[col].map(_clock), hovertemplate=f"{name}: " + "%{text}<extra></extra>"))
        fig.add_trace(go.Scatter(x=roll["nit"], y=roll[col], mode="lines", name=f"{name} (mediana 7 dies)",
                                 legendgroup=name, line=dict(color=color, width=2), hoverinfo="skip"))
    ticks = list(range(18, 38, 2))
    fig.update_yaxes(tickvals=ticks, ticktext=[_clock(t) for t in ticks], autorange="reversed", title="Hora")
    cm.show(cm.fig_done(fig, 340, title="Hora d'anar a dormir i de llevar-se", hovermode="closest"),
            r.assign(anar_a_dormir=r["anar_a_dormir_h"].map(_clock), llevar_se=r["llevar_se_h"].map(_clock),
                     durada=(r["duration_s"] / 3600).round(2))[["nit", "anar_a_dormir", "llevar_se", "durada"]])
