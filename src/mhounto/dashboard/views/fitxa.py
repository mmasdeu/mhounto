"""Fitxa d'una activitat (s'obre des del calendari o des de la llista d'entrenaments)."""
from __future__ import annotations

import streamlit as st

from mhounto.dashboard import common as cm
from mhounto.dashboard.views.entrenaments import workout_detail


def render() -> None:
    from mhounto.dashboard import nav  # import diferit: nav importa aquest mòdul

    cm.require_db()
    W = cm.workouts()
    key = st.query_params.get("key")
    origin = st.query_params.get("from", "calendari")
    back_page = nav.ORIGINS.get(origin, nav.CALENDARI)

    def go_back() -> None:
        st.session_state["nav_nonce"] = st.session_state.get("nav_nonce", 0) + 1

    hit = W[W["key"] == key] if key else W.iloc[0:0]
    if hit.empty:
        st.page_link(back_page, label="Torna", icon=":material/arrow_back:")
        st.warning("No s'ha trobat l'activitat.")
        return
    w = hit.iloc[0]
    # Navegació cronològica entre activitats (W està ordenat del més nou al més antic).
    i = int(W.index.get_loc(hit.index[0]))
    newer = W.iloc[i - 1]["key"] if i > 0 else None
    older = W.iloc[i + 1]["key"] if i + 1 < len(W) else None

    c1, c2, c3 = st.columns([2, 1, 1], vertical_alignment="center")
    if c1.button(f"Torna a {back_page.title.lower()}", icon=":material/arrow_back:"):
        go_back()
        if origin == "calendari":
            # el calendari s'obre al mes de l'activitat
            st.session_state["cal_month"] = w["start"].date().replace(day=1)
        st.switch_page(back_page)
    if c2.button("Anterior", icon=":material/chevron_left:", disabled=older is None, width="stretch",
                 help="Activitat anterior"):
        st.switch_page(nav.FITXA, query_params={"key": older, "from": origin})
    if c3.button("Següent", icon=":material/chevron_right:", disabled=newer is None, width="stretch",
                 help="Activitat següent"):
        st.switch_page(nav.FITXA, query_params={"key": newer, "from": origin})

    workout_detail(w, heading="title")
