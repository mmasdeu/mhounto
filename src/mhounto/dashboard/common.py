"""Peces compartides entre pàgines: configuració, càrrega amb memòria cau, filtre de període i gràfics."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from mhounto.config import load_config
from mhounto.db import connect_readonly
from mhounto.dashboard import data, theme

CFG = load_config()
DB = CFG.db_path
MODE = "dark" if getattr(getattr(st.context, "theme", None), "type", "light") == "dark" else "light"
TEMPLATE = theme.register(MODE)
C = theme.CHROME[MODE]
PAL = theme.CATEGORICAL[MODE]
S1, S2 = PAL[0], PAL[1]
ZONE_COLORS = theme.SEQUENTIAL_BLUE[1:6]  # Z1..Z5, rampa ordinal d'un sol to


# ------------------------------------------------------------- memòria cau
# Incrementa-ho quan canviï el format dels DataFrames que es desen a la memòria cau: així
# un tauler ja obert no reutilitza dades amb columnes antigues després d'actualitzar el codi.
DATA_VERSION = 3

GCOL = "color_grup"  # columna amb l'etiqueta que determina el color (activitat o família)
PALETTES = {"suunto": "Suunto (per activitat)", "families": "Accessible (per família)"}


def palette() -> str:
    """Paleta triada a Diari → Preferències (per defecte, la de Suunto per activitat)."""
    from mhounto.local_store import LocalStore

    try:
        p = LocalStore(DB).get_setting("palette", "suunto")
    except Exception:  # noqa: BLE001
        p = "suunto"
    return p if p in PALETTES else "suunto"


@st.cache_data(ttl=300)
def _workouts(version: int, pal: str) -> pd.DataFrame:
    df = data.workouts(DB)
    if not df.empty:
        df[GCOL] = df["activitat"] if pal == "suunto" else df["familia"]
    return df


def workouts() -> pd.DataFrame:
    return _workouts(DATA_VERSION, palette())


@st.cache_data(ttl=300)
def _group_style(version: int, pal: str, mode: str) -> dict:
    df = _workouts(version, pal)
    if pal == "families" or df.empty:
        colors = theme.family_colors(mode)
        return {"colors": colors, "order": theme.FAMILIES + [theme.OTHER_FAMILY], "hollow": {theme.OTHER_FAMILY}}
    first = df.drop_duplicates("activitat").set_index("activitat")
    colors, hollow = {}, set()
    for label, r in first.iterrows():
        col, _ = theme.suunto_activity_color(r["activity_id"], r["tipus"])
        colors[label] = col
        if col == theme.SUUNTO_GREY:
            hollow.add(label)  # el gris de Suunto («altres») es dibuixa buit, com «Altres» a la paleta de famílies
    order = list(df["activitat"].value_counts().index)  # per freqüència a tot l'historial: colors i ordre estables
    return {"colors": colors, "order": order, "hollow": hollow}


def group_colors() -> dict[str, str]:
    return _group_style(DATA_VERSION, palette(), MODE)["colors"]


def group_order(present=None) -> list[str]:
    order = _group_style(DATA_VERSION, palette(), MODE)["order"]
    return order if present is None else [g for g in order if g in set(present)]


def is_hollow(group: str) -> bool:
    return group in _group_style(DATA_VERSION, palette(), MODE)["hollow"]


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


@st.cache_data(ttl=300, show_spinner=False)
def osm_available() -> bool:
    """Hi ha connexió amb els servidors de tessel·les d'OpenStreetMap? (es comprova cada 5 min).

    Es demana la tessel·la mundial 0/0/0, que no revela cap ubicació."""
    import urllib.request

    req = urllib.request.Request("https://tile.openstreetmap.org/0/0/0.png", method="HEAD",
                                 headers={"User-Agent": "MhoUnto/0.1 (personal dashboard)"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as r:
            return 200 <= r.status < 400
    except Exception:  # noqa: BLE001  (sense xarxa, DNS, temps esgotat...)
        return False


def map_view(lat, lon, pad: float = 0.12) -> dict:
    """Centre i zoom d'un mapa de tessel·les perquè hi càpiga l'extensió de les coordenades donades."""
    import math

    la0, la1 = float(min(lat)), float(max(lat))
    lo0, lo1 = float(min(lon)), float(max(lon))
    dlat = max((la1 - la0) * (1 + pad), 1e-4)
    dlon = max((lo1 - lo0) * (1 + pad), 1e-4)
    # amplada útil ≈ 900 px i alçada ≈ 520 px; 256 px per tessel·la a zoom 0
    z_lon = math.log2(900 * 360 / (256 * dlon))
    z_lat = math.log2(520 * 170 / (256 * dlat * 1.0 / max(0.2, math.cos(math.radians((la0 + la1) / 2)))))
    return dict(center=dict(lat=(la0 + la1) / 2, lon=(lo0 + lo1) / 2), zoom=max(1.0, min(16.0, min(z_lon, z_lat))))


def osm_toggle(container, key: str, label: str = "Mapa OSM") -> bool:
    """Commutador del fons d'OpenStreetMap: actiu per defecte si hi ha connexió."""
    online = osm_available()
    return container.toggle(
        label, value=online, key=key, disabled=not online,
        help=("Fons d'OpenStreetMap. El navegador en demana les tessel·les de la zona visible, i això revela "
              "la zona a OpenStreetMap. Desactiva'l per dibuixar el traçat sense cap connexió externa.")
        if online else "Sense connexió amb OpenStreetMap: es dibuixa el traçat sense fons de mapa.")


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
        st.info("Encara no hi ha dades. Executa `mhounto sync --all` després de `scripts/login.sh`.")
        st.stop()
