"""Diari local: cerca d'activitats amb notes i etiquetes, material, anotacions de dies i zones pròpies.

Tot es desa només a la base de dades local (cap canvi al compte de Suunto).
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import streamlit as st

from mhounto import analytics
from mhounto.dashboard import common as cm
from mhounto.dashboard import theme
from mhounto.local_store import DAY_KINDS, GEAR_KINDS, LocalStore

STORE = LocalStore(cm.DB)


def _parse_pace(txt: str) -> float | None:
    """'5:30' -> 5.5 (min/km)."""
    try:
        m, s = txt.strip().split(":")
        return int(m) + int(s) / 60
    except (ValueError, AttributeError):
        return None


def tab_activities(W: pd.DataFrame) -> None:
    notes = STORE.notes_frame()
    df = W.merge(notes, on="key", how="left")
    df["tags"] = df["tags"].map(lambda t: t if isinstance(t, list) else [])
    df["note"] = df["note"].fillna("")
    raw = cm.query("SELECT key, json_extract(raw,'$.workoutName') AS nom, "
                   "json_extract(raw,'$.description') AS descripcio FROM workouts")
    df = df.merge(raw, on="key", how="left")
    c1, c2, c3 = st.columns([2, 1, 1])
    q = c1.text_input("Cerca (notes, nom, descripció)", key="diari_q")
    tags = c2.multiselect("Etiquetes", STORE.all_tags(), key="diari_tags")
    only_notes = c3.toggle("Només amb notes", key="diari_only")
    if q:
        ql = q.lower()
        df = df[df["note"].str.lower().str.contains(ql, regex=False)
                | df["nom"].fillna("").str.lower().str.contains(ql, regex=False)
                | df["descripcio"].fillna("").str.lower().str.contains(ql, regex=False)]
    if tags:
        df = df[df["tags"].map(lambda t: set(tags) <= set(t))]
    if only_notes:
        df = df[(df["note"] != "") | (df["tags"].map(len) > 0)]
    view = df.assign(etiquetes=df["tags"].map(lambda t: ", ".join(t))).reset_index(drop=True)
    ev = st.dataframe(cm.rnd(view[["start", "activitat", "hores", "km", "ascent_m", "nom", "note", "etiquetes", "key"]], 2),
                      width="stretch", hide_index=True, height=420, on_select="rerun", selection_mode="single-row",
                      key=f"diari_tbl_{st.session_state.get('nav_nonce', 0)}",
                      column_config={"key": None, "start": st.column_config.DatetimeColumn("inici", format="DD/MM/YYYY HH:mm"),
                                     "note": "notes", "ascent_m": "desnivell (m)"})
    st.caption(f"{len(view)} activitats. Selecciona'n una per obrir la fitxa (allà pots editar les notes i etiquetes).")
    rows = ev.selection.rows if ev and ev.selection else []
    if rows:
        from mhounto.dashboard import nav
        nav.open_workout(view.iloc[rows[0]]["key"], "diari")


def tab_gear(W: pd.DataFrame) -> None:
    g = STORE.gear()
    if not g.empty:
        assign = STORE.gear_assignments(W)
        use = assign.merge(W[["key", "km", "hores", "start"]], on="key").groupby("gear_id").agg(
            activitats=("key", "count"), km=("km", "sum"), hores=("hores", "sum"), darrer_us=("start", "max"))
        g = g.merge(use, left_on="id", right_index=True, how="left").fillna({"activitats": 0, "km": 0, "hores": 0})
        g["km_totals"] = g["km"] + g["start_km"]
        g["estat"] = g["retired_day"].map(lambda d: f"retirat {d}" if pd.notna(d) and d else "en ús")
        g["famílies"] = g["families"].map(lambda f: ", ".join(f))
        st.dataframe(cm.rnd(g[["name", "kind", "famílies", "since_day", "estat", "activitats", "km_totals", "hores",
                               "darrer_us"]], 1), width="stretch", hide_index=True,
                     column_config={"name": "material", "kind": "tipus", "since_day": "des de",
                                    "km_totals": "km totals", "darrer_us": st.column_config.DatetimeColumn(
                                        "darrer ús", format="DD/MM/YYYY")})
        st.caption("L'ús es calcula amb l'assignació per defecte (famílies i dates) o amb l'assignació explícita "
                   "feta a la pestanya «Notes» de cada fitxa. Els km totals inclouen els km inicials.")
        c1, c2, c3 = st.columns([2, 1, 1], vertical_alignment="bottom")
        gid = c1.selectbox("Material", list(g["id"]), format_func=dict(zip(g["id"], g["name"])).get, key="gear_sel")
        if c2.button("Retira avui", width="stretch"):
            STORE.retire_gear(int(gid), date.today().isoformat())
            st.rerun()
        if c3.button("Esborra", width="stretch"):
            STORE.delete_gear(int(gid))
            st.rerun()
    else:
        st.info("Encara no has registrat cap material.")
    with st.form("gear_new", clear_on_submit=True):
        st.markdown("**Afegeix material**")
        c1, c2 = st.columns(2)
        name = c1.text_input("Nom", placeholder="p. ex. Sabatilles trail vermelles")
        kind = c2.selectbox("Tipus", GEAR_KINDS)
        fams = st.multiselect("S'assigna per defecte a", theme.FAMILIES, placeholder="Famílies d'activitat")
        c3, c4 = st.columns(2)
        since = c3.date_input("Des del dia", value=None)
        start_km = c4.number_input("Km inicials", min_value=0.0, step=10.0)
        if st.form_submit_button("Afegeix", icon=":material/add:") and name.strip():
            try:
                STORE.add_gear(name, kind, fams, since.isoformat() if since else None, start_km)
                st.rerun()
            except Exception as e:  # noqa: BLE001  (p. ex. nom repetit)
                st.error(f"No s'ha pogut afegir: {e}")


def tab_day_notes() -> None:
    with st.form("day_note", clear_on_submit=True):
        c1, c2 = st.columns(2)
        rng = c1.date_input("Dies", (date.today(), date.today()))
        kind = c2.selectbox("Tipus", DAY_KINDS)
        note = st.text_input("Nota", placeholder="p. ex. grip, esquinç de turmell, viatge de feina…")
        if st.form_submit_button("Afegeix", icon=":material/add:"):
            d0, d1 = (rng if isinstance(rng, tuple) and len(rng) == 2 else (rng, rng))
            STORE.add_day_note(d0.isoformat(), d1.isoformat(), kind, note)
            st.rerun()
    notes = STORE.day_notes()
    if notes.empty:
        st.caption("Les anotacions es mostren com a franges als gràfics de càrrega d'entrenament (Progrés).")
        return
    st.dataframe(notes[["day_from", "day_to", "kind", "note"]], width="stretch", hide_index=True,
                 column_config={"day_from": "des de", "day_to": "fins a", "kind": "tipus", "note": "nota"})
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    nid = c1.selectbox("Anotació", list(notes["id"]),
                       format_func=lambda i: " · ".join(str(x) for x in notes.set_index("id").loc[i, ["day_from", "kind", "note"]]),
                       key="dn_sel")
    if c2.button("Esborra", key="dn_del", width="stretch"):
        STORE.delete_day_note(int(nid))
        st.rerun()


def tab_preferences() -> None:
    st.markdown("**Colors de les activitats**")
    cur = cm.palette()
    keys = list(cm.PALETTES)
    choice = st.radio("Paleta", keys, index=keys.index(cur), format_func=cm.PALETTES.get, horizontal=True,
                      label_visibility="collapsed", key="pref_palette")
    st.caption(
        "**Suunto**: un color per activitat, el de l'aplicació web de Sports Tracker (app germana de Suunto, "
        "mateixos identificadors d'activitat). Les activitats sense color propi en aquella paleta fan servir un to "
        "derivat de l'activitat més propera (p. ex. ciclisme indoor a partir del ciclisme). "
        "**Accessible**: 7 famílies d'activitat amb una paleta validada per a daltonisme (tots els parells "
        "distingibles), recomanada si et costa diferenciar colors.")
    if choice != cur:
        STORE.set_setting("palette", choice)
        st.cache_data.clear()
        st.rerun()
    with st.expander("Veure els colors de les teves activitats"):
        W = cm.workouts()
        colors = cm.group_colors()
        groups = cm.group_order(W[cm.GCOL]) if not W.empty else []
        chips = "".join(
            f"<span style='display:inline-flex;align-items:center;margin:0 14px 6px 0;font-size:13px'>"
            f"<span style='width:14px;height:14px;border-radius:50%;margin-right:6px;"
            f"background:{cm.C['surface'] if cm.is_hollow(g) else colors[g]};border:2px solid {colors[g]}'></span>{g}</span>"
            for g in groups)
        st.markdown(chips, unsafe_allow_html=True)
    st.divider()
    tab_zones()


def tab_zones() -> None:
    st.markdown("**Zones de FC** (límit inferior de cada zona, en bpm)")
    current = STORE.get_setting("hr_zones")
    if not current:
        # proposta inicial: els límits de l'última activitat amb zones calculades pel rellotge
        r = cm.query("SELECT raw FROM workouts WHERE raw LIKE '%IntensityExtension%' ORDER BY start_ms DESC LIMIT 1")
        current = []
        if not r.empty:
            z = analytics.hr_zones(json.loads(r["raw"][0]))
            current = [float(x) for x in z["limit_inferior"].iloc[1:] if x]
        current = current if len(current) == 4 else [120.0, 140.0, 155.0, 170.0]
    cols = st.columns(4)
    hrz = [cols[i].number_input(f"Z{i + 2} des de", 60.0, 230.0, float(current[i]), step=1.0, key=f"hrz{i}")
           for i in range(4)]
    st.markdown("**Zones de ritme per córrer** (límit de cada zona, en min/km; de més lent a més ràpid)")
    pz = STORE.get_setting("pace_zones") or [6.5, 5.75, 5.0, 4.5]
    cols = st.columns(4)
    paces = [cols[i].text_input(f"Z{i + 2} més ràpid que", cm.fmt_pace(pz[i]).replace(" /km", ""), key=f"pz{i}")
             for i in range(4)]
    if st.button("Desa les zones", icon=":material/save:"):
        parsed = [_parse_pace(p) for p in paces]
        if sorted(hrz) != hrz or len(set(hrz)) < 4:
            st.error("Els límits de FC han de ser creixents.")
        elif None in parsed or sorted(parsed, reverse=True) != parsed:
            st.error("Els ritmes han de tenir el format m:ss i anar de més lent a més ràpid.")
        else:
            STORE.set_setting("hr_zones", hrz)
            STORE.set_setting("pace_zones", parsed)
            st.cache_data.clear()
            st.toast("Zones desades")
    st.caption("Les zones pròpies es calculen amb les mostres de 1 s de cada activitat (pestanya «Zones» de la fitxa), "
               "al costat de les zones que va calcular el rellotge.")


def render() -> None:
    cm.require_db()
    st.title("Diari")
    W = cm.workouts()
    tabs = st.tabs(["Activitats", "Material", "Anotacions", "Preferències"])
    with tabs[0]:
        tab_activities(W)
    with tabs[1]:
        tab_gear(W)
    with tabs[2]:
        tab_day_notes()
    with tabs[3]:
        tab_preferences()
    st.caption("Tot el que escrius aquí es desa només a l'ordinador; no es modifica res al compte de Suunto.")
