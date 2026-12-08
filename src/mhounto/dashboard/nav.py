"""Definició única de les pàgines (les vistes hi accedeixen per navegar amb st.switch_page)."""
from __future__ import annotations

import streamlit as st

from mhounto.dashboard.views import (
    benestar, calendari, comparar, dia, diari, entrenaments, fitxa, mapa, progres, records, resum, sincronitzacio,
)

MAPA = st.Page(mapa.render, title="Mapa de calor", icon=":material/map:", url_path="mapa")
RECORDS = st.Page(records.render, title="Rècords", icon=":material/emoji_events:", url_path="records")
DIARI = st.Page(diari.render, title="Diari", icon=":material/edit_note:", url_path="diari")
RESUM = st.Page(resum.render, title="Resum", icon=":material/dashboard:", url_path="resum", default=True)
CALENDARI = st.Page(calendari.render, title="Calendari", icon=":material/calendar_month:", url_path="calendari")
ENTRENAMENTS = st.Page(entrenaments.render, title="Entrenaments", icon=":material/directions_run:",
                       url_path="entrenaments")
# Fitxa d'una activitat: no surt al menú; s'hi arriba clicant una activitat (/fitxa?key=...).
FITXA = st.Page(fitxa.render, title="Activitat", icon=":material/fitness_center:", url_path="fitxa",
                visibility="hidden")

PAGES = {
    "Entrenament": [
        RESUM, CALENDARI, ENTRENAMENTS, DIARI,
        st.Page(progres.render, title="Progrés", icon=":material/trending_up:", url_path="progres"),
        RECORDS,
        st.Page(comparar.render, title="Comparar", icon=":material/compare_arrows:", url_path="comparar"),
        MAPA,
        FITXA,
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

ORIGINS = {"calendari": CALENDARI, "entrenaments": ENTRENAMENTS, "mapa": MAPA, "records": RECORDS, "diari": DIARI}


def open_workout(key: str, origin: str) -> None:
    """Obre la fitxa d'una activitat recordant d'on venim (per al botó «Torna»)."""
    st.session_state["nav_nonce"] = st.session_state.get("nav_nonce", 0) + 1  # buida la selecció d'origen
    st.switch_page(FITXA, query_params={"key": key, "from": origin})
