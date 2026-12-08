"""Tauler local de suunto-local (Streamlit + Plotly). Només escolta a 127.0.0.1."""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="suunto-local", page_icon="⌚", layout="wide")

from suunto_local.dashboard.views import (  # noqa: E402  (set_page_config ha d'anar primer)
    benestar, comparar, dia, entrenaments, mapa, progres, records, resum, sincronitzacio,
)

pages = {
    "Entrenament": [
        st.Page(resum.render, title="Resum", icon=":material/dashboard:", url_path="resum", default=True),
        st.Page(entrenaments.render, title="Entrenaments", icon=":material/directions_run:", url_path="entrenaments"),
        st.Page(progres.render, title="Progrés", icon=":material/trending_up:", url_path="progres"),
        st.Page(records.render, title="Rècords", icon=":material/emoji_events:", url_path="records"),
        st.Page(comparar.render, title="Comparar", icon=":material/compare_arrows:", url_path="comparar"),
        st.Page(mapa.render, title="Mapa de calor", icon=":material/map:", url_path="mapa"),
    ],
    "Benestar": [
        st.Page(dia.render, title="Dia", icon=":material/today:", url_path="dia"),
        st.Page(benestar.render_activity, title="Activitat 24/7", icon=":material/favorite:", url_path="activitat"),
        st.Page(benestar.render_sleep, title="Recuperació i son", icon=":material/bedtime:", url_path="son"),
    ],
    "Sistema": [
        st.Page(sincronitzacio.render, title="Sincronització", icon=":material/sync:", url_path="sync"),
    ],
}

st.navigation(pages).run()
