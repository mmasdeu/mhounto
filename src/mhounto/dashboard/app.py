"""Tauler local de MhoUnto (Streamlit + Plotly). Només escolta a 127.0.0.1."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

st.set_page_config(page_title="MhoUnto", page_icon="⌚", layout="wide")
st.logo(str(Path(__file__).parent / "assets" / "mhounto.svg"), size="large")

from mhounto.dashboard.nav import PAGES  # noqa: E402  (set_page_config ha d'anar primer)

st.navigation(PAGES).run()
