"""Peces compartides entre pàgines: configuració, càrrega amb memòria cau, filtre de període i gràfics."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from suunto_local.config import load_config
from suunto_local.db import connect_readonly
from suunto_local.dashboard import data, theme

CFG = load_config()
DB = CFG.db_path
MODE = "dark" if getattr(getattr(st.context, "theme", None), "type", "light") == "dark" else "light"
TEMPLATE = theme.register(MODE)
C = theme.CHROME[MODE]
PAL = theme.CATEGORICAL[MODE]
S1, S2 = PAL[0], PAL[1]
ZONE_COLORS = theme.SEQUENTIAL_BLUE[1:6]  # Z1..Z5, rampa ordinal d'un sol to


# ------------------------------------------------------------- memòria cau
@st.cache_data(ttl=300)
def workouts() -> pd.DataFrame:
    return data.workouts(DB)


@st.cache_data(ttl=300)
def samples(key: str) -> pd.DataFrame:
    return data.samples(DB, key)


@st.cache_data(ttl=300)
def events(key: str) -> pd.DataFrame:
    return data.events(DB, key)


@st.cache_data(ttl=300)
def raw_workout(key: str) -> dict:
    con = connect_readonly(DB)
    try:
        r = con.execute("SELECT raw FROM workouts WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else {}
    finally:
        con.close()


@st.cache_data(ttl=300)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    con = connect_readonly(DB)
    try:
        return pd.read_sql_query(sql, con, params=params)
    finally:
        con.close()


@st.cache_data(ttl=300)
def activity(since: str) -> pd.DataFrame:
    return data.wellness_activity(DB, since)


@st.cache_data(ttl=300)
def recovery(since: str) -> pd.DataFrame:
    return data.wellness_recovery(DB, since)


@st.cache_data(ttl=300)
def sleep(since: str) -> pd.DataFrame:
    return data.sleep(DB, since)


def activity_colors() -> dict[str, str]:
    w = workouts()
    return theme.activity_colors(data.activity_order(w), MODE) if not w.empty else {}


# ---------------------------------------------------------------- període
def period_sidebar() -> tuple[date, date]:
    with st.sidebar:
        preset = st.radio("Període", ["30 dies", "90 dies", "1 any", "3 anys", "Tot", "Personalitzat"],
                          index=2, key="periode")
        today = date.today()
        days = {"30 dies": 30, "90 dies": 90, "1 any": 365, "3 anys": 3 * 365}
        if preset in days:
            d0, d1 = today - timedelta(days=days[preset]), today
        elif preset == "Tot":
            w = workouts()
            first = w["start"].min().date() if not w.empty else today - timedelta(days=3650)
            d0, d1 = min(first, today - timedelta(days=365 * 6)), today
        else:
            rng = st.date_input("Interval", (today - timedelta(days=90), today), key="interval")
            d0, d1 = rng if isinstance(rng, tuple) and len(rng) == 2 else (today - timedelta(days=90), today)
        st.caption(f"{d0:%d/%m/%Y} – {d1:%d/%m/%Y}")
        if st.button("Recarrega dades"):
            st.cache_data.clear()
    return d0, d1


def in_range(s: pd.Series, d0: date, d1: date) -> pd.Series:
    return (s >= pd.Timestamp(d0)) & (s < pd.Timestamp(d1) + pd.Timedelta(days=1))


# ---------------------------------------------------------------- gràfics
def fig_done(fig: go.Figure, height: int = 320, **layout) -> go.Figure:
    fig.update_layout(template=TEMPLATE, height=height, barcornerradius=4, legend_title_text="", **layout)
    if not layout.get("title"):
        fig.update_layout(margin_t=40)
    return fig


def show(fig: go.Figure, table: pd.DataFrame | None = None, key: str | None = None) -> None:
    st.plotly_chart(fig, width="stretch", theme=None, key=key,
                    config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})
    if table is not None:
        with st.expander("Taula de dades"):
            st.dataframe(table, width="stretch", hide_index=True)


def rnd(df: pd.DataFrame, n: int = 1) -> pd.DataFrame:
    return df.round({c: n for c in df.select_dtypes("number").columns})


def fill_days(df: pd.DataFrame, col: str) -> pd.DataFrame:
    if df.empty:
        return df
    return df.set_index(col).asfreq("D").reset_index()


def fmt_h(h: float) -> str:
    if h is None or pd.isna(h):
        return "—"
    return f"{int(h)} h {int(round((h % 1) * 60)):02d} min"


def fmt_dur(s: float) -> str:
    if s is None or pd.isna(s):
        return "—"
    s = int(round(s))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def fmt_pace(min_per_km: float) -> str:
    if min_per_km is None or pd.isna(min_per_km) or min_per_km <= 0 or min_per_km > 60:
        return "—"
    m = int(min_per_km)
    return f"{m}:{int(round((min_per_km - m) * 60)):02d} /km"


def workout_label(row) -> str:
    km = f" · {row['km']:.1f} km" if pd.notna(row.get("km")) and row["km"] > 0 else ""
    return f"{row['start']:%d/%m/%Y %H:%M} · {row['activitat']}{km}"


def require_db() -> None:
    if not Path(DB).exists():
        st.info("Encara no hi ha dades. Executa `suunto-local sync --all` després de `scripts/login.sh`.")
        st.stop()
