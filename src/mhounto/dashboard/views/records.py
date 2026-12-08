"""Rècords personals: millors marques per distància, corbes de millor mitjana, millors pujades i màxims."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from mhounto.analytics import BEST_EFFORT_LABELS, FOOT
from mhounto.dashboard import common as cm
from mhounto.local_store import LocalStore

DUR_LABELS = {5: "5 s", 10: "10 s", 30: "30 s", 60: "1 min", 120: "2 min", 300: "5 min", 600: "10 min",
              1200: "20 min", 1800: "30 min", 3600: "1 h", 5400: "1 h 30", 7200: "2 h"}


def render() -> None:
    cm.require_db()
    W = cm.workouts()
    st.title("Rècords personals")
    if W.empty:
        st.info("Cap entrenament.")
        return
    acts = sorted(W["activitat"].unique())
    by_type = dict(zip(W["tipus"], W["activitat"]))
    default = next((by_type[t] for t in ("RUNNING", "TRAIL_RUNNING", "HIKING") if t in by_type), acts[0])
    act = st.selectbox("Activitat", acts, index=acts.index(default), key="rec_act")
    excluded = LocalStore(cm.DB).excluded_from_records()
    Wa = W[(W["activitat"] == act) & ~W["key"].isin(excluded)]
    if excluded:
        st.caption(f"{len(excluded)} activitat(s) excloses dels rècords (es gestiona a la pestanya «Notes» de la fitxa).")

    be = cm.query("SELECT key, distance_m, time_s, t_start FROM best_efforts")
    be = be.merge(Wa[["key", "start"]], on="key")
    if be.empty:
        st.info("Encara no hi ha millors marques calculades per a aquesta activitat "
                "(executa `mhounto reparse` si acabes d'actualitzar).")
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

    foot = bool(len(Wa)) and Wa["tipus"].iloc[0] in FOOT
    mean_max_section(Wa, act, foot)
    climbs_section(Wa, act)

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


def _open_from_table(event, df) -> None:
    rows = event.selection.rows if event and event.selection else []
    if rows:
        from mhounto.dashboard import nav
        nav.open_workout(df.iloc[rows[0]]["key"], "records")


def mean_max_section(Wa, act: str, foot: bool) -> None:
    st.subheader("Corbes de millor mitjana")
    mm = cm.query("SELECT key, metric, duration_s, value FROM mean_max").merge(Wa[["key", "start"]], on="key")
    if mm.empty:
        st.info("Sense dades (executa `mhounto analyze`).")
        return
    metrics = {"FC": "hr", "Velocitat": "speed"}
    if foot and (mm["metric"] == "gap").any():
        metrics["Ritme ajustat (GAP)"] = "gap"
    c1, c2 = st.columns([2, 1])
    label = c1.segmented_control("Mesura", list(metrics), default="FC", key="mm_metric") or "FC"
    recent_days = c2.selectbox("Comparar amb", [90, 30, 365], format_func=lambda d: f"darrers {d} dies", key="mm_d")
    m = mm[mm["metric"] == metrics[label]]
    if m.empty:
        st.info("Sense dades per a aquesta mesura.")
        return
    foot_pace = label != "FC" and foot

    def conv(v):
        if label == "FC":
            return v
        return (1000 / v) / 60 if foot_pace else v * 3.6

    best = m.loc[m.groupby("duration_s")["value"].idxmax()].sort_values("duration_s")
    cut = m["start"].max() - pd.Timedelta(days=recent_days)
    rec = m[m["start"] >= cut]
    rec = rec.loc[rec.groupby("duration_s")["value"].idxmax()].sort_values("duration_s") if not rec.empty else rec
    fig = go.Figure()
    for df, name, color, width in ((best, "Tot l'historial", cm.S1, 2.5), (rec, f"Darrers {recent_days} dies", cm.S2, 2)):
        if df.empty:
            continue
        y = df["value"].map(conv)
        txt = [f"{DUR_LABELS.get(d, d)}: " + (f"{v:.0f} bpm" if label == "FC" else cm.fmt_pace(v) if foot_pace
                                               else f"{v:.1f} km/h") + f" · {s:%d/%m/%Y}"
               for d, v, s in zip(df["duration_s"], y, df["start"])]
        fig.add_trace(go.Scatter(x=df["duration_s"], y=y, mode="lines+markers", name=name, text=txt,
                                 line=dict(color=color, width=width), marker=dict(size=8),
                                 hovertemplate="%{text}<extra></extra>"))
    fig.update_xaxes(type="log", tickvals=list(DUR_LABELS), ticktext=list(DUR_LABELS.values()), title="Durada")
    fig.update_yaxes(title="bpm" if label == "FC" else ("min/km" if foot_pace else "km/h"),
                     autorange="reversed" if foot_pace else True)
    cm.show(cm.fig_done(fig, 340, title=f"Millor {label.lower()} mantinguda per durada", hovermode="x"),
            best.assign(durada=best["duration_s"].map(DUR_LABELS), valor=best["value"].map(conv).round(2))
                [["durada", "valor", "start"]])
    st.caption("Cada punt és la millor mitjana mantinguda durant aquella durada en qualsevol entrenament "
               "(la velocitat es filtra de pics del GPS).")


def climbs_section(Wa, act: str) -> None:
    st.subheader("Millors pujades")
    c = cm.query("SELECT key, t_start, gain_m, duration_s, distance_m, vam_m_h, alt_start, alt_end FROM climbs")
    c = c.merge(Wa[["key", "start", "activitat"]], on="key")
    if c.empty:
        st.info("Cap pujada detectada per a aquesta activitat.")
        return
    order = st.segmented_control("Ordena per", ["Desnivell", "VAM (≥ 150 m)"], default="Desnivell",
                                 key="climb_order") or "Desnivell"
    if order == "Desnivell":
        top = c.nlargest(15, "gain_m")
    else:
        top = c[c["gain_m"] >= 150].nlargest(15, "vam_m_h")
    top = top.assign(durada=top["duration_s"].map(cm.fmt_dur), km=top["distance_m"] / 1000,
                     pendent_pct=100 * top["gain_m"] / top["distance_m"]).reset_index(drop=True)
    ev = st.dataframe(cm.rnd(top[["start", "gain_m", "durada", "km", "pendent_pct", "vam_m_h", "alt_start", "alt_end",
                                  "key"]], 1),
                      width="stretch", hide_index=True, on_select="rerun", selection_mode="single-row",
                      key="climbs_tbl", column_config={
                          "key": None, "start": st.column_config.DatetimeColumn("data", format="DD/MM/YYYY"),
                          "gain_m": "desnivell (m)", "vam_m_h": "VAM (m/h)", "alt_start": "alt. inici",
                          "alt_end": "alt. final"})
    st.caption("Selecciona una fila per obrir l'activitat.")
    _open_from_table(ev, top)
