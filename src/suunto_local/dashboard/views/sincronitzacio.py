"""Estat de la còpia local i historial de sincronitzacions."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from suunto_local.dashboard import common as cm
from suunto_local.dashboard import data


def render() -> None:
    cm.require_db()
    st.title("Sincronització")
    k = data.counts(cm.DB)
    c = st.columns(4)
    c[0].metric("Entrenaments", k["workouts"])
    c[1].metric("Amb mostres de 1 s", k["with_samples"])
    pend = cm.query("SELECT COUNT(*) n FROM workouts WHERE deleted=0 AND (sml_status IS NULL OR "
                    "sml_status NOT IN ('ok','none') OR fit_status IS NULL OR fit_status NOT IN ('ok','none'))")["n"][0]
    c[2].metric("Pendents o amb error", int(pend))
    c[3].metric("Darrera dada 24/7", (k["last_wellness"] or "—")[:16].replace("T", " "))
    if cm.CFG.session_file.exists():
        try:
            saved = json.loads(cm.CFG.session_file.read_text()).get("saved_at", "")
            age = (pd.Timestamp.now(tz="UTC") - pd.Timestamp(saved)).days
            if age >= 25:
                st.warning(f"La sessió es va iniciar fa {age} dies i caduca cap als 30. Renova-la amb `scripts/login.sh`.")
            else:
                st.caption(f"Sessió iniciada fa {age} dies (caduca cap als 30).")
        except (ValueError, OSError):
            pass
    else:
        st.error("No hi ha sessió. Executa `scripts/login.sh`.")
    st.subheader("Execucions")
    runs = data.sync_runs(cm.DB)
    st.dataframe(runs, width="stretch", hide_index=True)
    st.caption("Per sincronitzar ara: `suunto-local sync` (o `systemctl --user start suunto-local-sync.service`).")
