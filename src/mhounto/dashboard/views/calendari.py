"""Calendari d'activitats a l'estil de l'app de Suunto (vista mensual i anual).

Mes: cada dia mostra les seves activitats (nom i durada) amb la franja del color de la
seva família; opcionalment, cercles amb l'ÀREA proporcional a la durada. Any: un cercle per dia (color de
l'activitat principal, àrea proporcional a les hores del dia). «Altres» es dibuixa
com un anell buit (forma, no només color). Clicant una activitat s'obre la seva fitxa.
"""
from __future__ import annotations

import calendar as pycal
import math
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from mhounto.dashboard import common as cm

MONTHS = ["gener", "febrer", "març", "abril", "maig", "juny", "juliol", "agost", "setembre", "octubre",
          "novembre", "desembre"]
WEEKDAYS = ["Dl", "Dt", "Dc", "Dj", "Dv", "Ds", "Dg"]
ROW_PX = 112
REF_HOURS = 4.0      # durada que omple el diàmetre màxim
MAX_D_PX = 60.0      # diàmetre màxim (1 entrenament al dia)
MIN_D_PX = 13.0      # mínim llegible (inclou l'anella de 2 px)
# Posicions dins la cel·la (desplaçament en unitats de cel·la) segons el nombre d'entrenaments del dia.
SLOTS = {1: [(0, 0.08)], 2: [(-0.2, 0.08), (0.2, 0.08)],
         3: [(-0.2, -0.05), (0.2, -0.05), (0, 0.24)], 4: [(-0.2, -0.05), (0.2, -0.05), (-0.2, 0.24), (0.2, 0.24)]}


def diameter(hours: float, n_in_day: int) -> float:
    """Àrea ∝ durada: d = D·√(h/h_ref), reduït si hi ha diversos entrenaments al dia."""
    scale = 1.0 if n_in_day == 1 else 0.68 if n_in_day == 2 else 0.55
    d = MAX_D_PX * scale * math.sqrt(max(hours, 0) / REF_HOURS)
    return float(min(max(d, MIN_D_PX), MAX_D_PX * scale * 1.15))


def month_figure(W: pd.DataFrame, year: int, month: int, colors: dict[str, str]) -> tuple[go.Figure, pd.DataFrame]:
    weeks = pycal.Calendar(firstweekday=0).monthdatescalendar(year, month)
    pos = {d: (wd, r) for r, wk in enumerate(weeks) for wd, d in enumerate(wk)}
    first, last = weeks[0][0], weeks[-1][-1]
    m = W[(W["start"].dt.date >= first) & (W["start"].dt.date <= last)].sort_values("start").copy()
    m["dia"] = m["start"].dt.date
    m["n_dia"] = m.groupby("dia")["key"].transform("count").clip(upper=4)
    m["idx"] = m.groupby("dia").cumcount()
    m = m[m["idx"] < 4]  # com a molt 4 cercles per dia (el màxim de l'historial)

    xs, ys = [], []
    for d, n, i in zip(m["dia"], m["n_dia"], m["idx"]):
        wd, r = pos[d]
        dx, dy = SLOTS[int(n)][int(i)]
        xs.append(wd + dx)
        ys.append(r + dy)
    m["x"], m["y"] = xs, ys
    m["d_px"] = [diameter(h, int(n)) for h, n in zip(m["hores"], m["n_dia"])]
    m["hover"] = [f"{s:%a %d/%m %H:%M}<br><b>{a}</b><br>{cm.fmt_dur(t)}" + (f" · {k:.1f} km" if k and k > 0 else "")
                  for s, a, t, k in zip(m["start"], m["activitat"], m["total_time_s"], m["km"].fillna(0))]

    fig = go.Figure()
    today = date.today()
    shapes, ann = [], []
    for d, (wd, r) in pos.items():
        out = d.month != month
        shapes.append(dict(type="rect", x0=wd - 0.5, x1=wd + 0.5, y0=r - 0.5, y1=r + 0.5, layer="below",
                           line=dict(color=cm.C["grid"], width=1),
                           fillcolor=cm.C["surface"] if not out else "rgba(0,0,0,0)"))
        ann.append(dict(x=wd - 0.44, y=r - 0.44, text=f"<b>{d.day}</b>" if d == today else str(d.day),
                        showarrow=False, xanchor="left", yanchor="top",
                        font=dict(size=12, color=cm.C["ink"] if not out else cm.C["axis"])))
        if d == today:
            shapes.append(dict(type="rect", x0=wd - 0.5, x1=wd + 0.5, y0=r - 0.5, y1=r + 0.5,
                               line=dict(color=cm.C["ink"], width=2), layer="above"))
    # columna de totals setmanals
    for r, wk in enumerate(weeks):
        h = W[(W["start"].dt.date >= wk[0]) & (W["start"].dt.date <= wk[-1])]["hores"].sum()
        ann.append(dict(x=7.15, y=r, text=f"{h:.1f} h" if h else "—", showarrow=False, xanchor="center",
                        font=dict(size=12, color=cm.C["ink2"])))

    order = cm.group_order(m[cm.GCOL])
    for fam in order:
        g = m[m[cm.GCOL] == fam]
        hollow = cm.is_hollow(fam)
        # Entrada de llegenda pròpia, sempre opaca (Plotly agafaria l'opacitat del primer punt).
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=fam, legendgroup=fam, hoverinfo="skip",
                                 marker=dict(size=10, color=cm.C["surface"] if hollow else colors[fam],
                                             line=dict(color=colors[fam], width=2 if hollow else 0))))
        fig.add_trace(go.Scatter(
            x=g["x"], y=g["y"], mode="markers", name=fam, legendgroup=fam, showlegend=False,
            customdata=g["key"], hovertext=g["hover"],
            hovertemplate="%{hovertext}<extra></extra>",
            marker=dict(size=g["d_px"], sizemode="diameter",
                        color=cm.C["surface"] if hollow else colors[fam],
                        line=dict(color=colors[fam] if hollow else cm.C["surface"], width=2.5 if hollow else 2),
                        opacity=[1.0 if d.month == month else 0.35 for d in g["dia"]]),
            selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=0.35)),
        ))
    fig.update_xaxes(range=[-0.5, 7.6], tickvals=list(range(7)) + [7.15], ticktext=WEEKDAYS + ["Setmana"],
                     side="top", showgrid=False, showline=False, zeroline=False, fixedrange=True)
    fig.update_yaxes(range=[len(weeks) - 0.5, -0.5], showticklabels=False, showgrid=False, showline=False,
                     zeroline=False, fixedrange=True)
    cm.fig_done(fig, ROW_PX * len(weeks) + 110, shapes=shapes, annotations=ann, hovermode="closest",
                margin=dict(l=8, r=8, t=90, b=8), clickmode="event+select", dragmode=False)
    fig.update_layout(legend=dict(orientation="h", x=0, xanchor="left", y=1.0, yref="container", yanchor="top",
                                  itemsizing="constant"))
    return fig, m


# ---------------------------------------------------------------- vista anual
YEAR_COLS = 4
BLOCK_W, BLOCK_H = 8.2, 8.4   # amplada i alçada d'un mes (en cel·les), amb separació
HEADER = 1.9                  # espai per al nom del mes i els dies de la setmana
Y_MAX_D, Y_MIN_D = 22.0, 8.0  # diàmetre (px) d'un dia de 4 h o més / mínim llegible


def year_figure(W: pd.DataFrame, year: int, colors: dict[str, str]) -> tuple[go.Figure, pd.DataFrame]:
    y = W[W["start"].dt.year == year].copy()
    y["dia"] = y["start"].dt.date
    days = (y.sort_values("total_time_s", ascending=False)
             .groupby("dia")
             .agg(hores=("hores", "sum"), n=("key", "count"), key=("key", "first"),
                  familia=(cm.GCOL, "first"), activitat=("activitat", "first"),
                  llista=("activitat", lambda s: list(s)), durades=("total_time_s", lambda s: list(s)))
             .reset_index())
    cal = pycal.Calendar(firstweekday=0)
    pos = {}
    shapes, ann, empty_x, empty_y = [], [], [], []
    for mth in range(1, 13):
        bx = ((mth - 1) % YEAR_COLS) * BLOCK_W
        by = ((mth - 1) // YEAR_COLS) * BLOCK_H
        ann.append(dict(x=bx - 0.45, y=by + 0.15, text=f"<b>{MONTHS[mth - 1].capitalize()}</b>", showarrow=False,
                        xanchor="left", yanchor="top", font=dict(size=13, color=cm.C["ink"])))
        for wd, lab in enumerate(WEEKDAYS):
            ann.append(dict(x=bx + wd, y=by + 1.2, text=lab, showarrow=False, font=dict(size=9, color=cm.C["ink2"])))
        for r, wk in enumerate(cal.monthdatescalendar(year, mth)):
            for wd, d in enumerate(wk):
                if d.month != mth:
                    continue
                pos[d] = (bx + wd, by + HEADER + r)
                empty_x.append(bx + wd)
                empty_y.append(by + HEADER + r)
    fig = go.Figure()
    # punt tènue per a cada dia del mes (la graella), sota els cercles d'activitat
    fig.add_trace(go.Scatter(x=empty_x, y=empty_y, mode="markers", hoverinfo="skip", showlegend=False,
                             marker=dict(size=4, color=cm.C["grid"])))
    today = date.today()
    if today in pos:
        x0, y0 = pos[today]
        shapes.append(dict(type="rect", x0=x0 - 0.5, x1=x0 + 0.5, y0=y0 - 0.5, y1=y0 + 0.5,
                           line=dict(color=cm.C["ink"], width=1.5)))
    days["x"] = [pos[d][0] for d in days["dia"]]
    days["y"] = [pos[d][1] for d in days["dia"]]
    days["d_px"] = [min(max(Y_MAX_D * math.sqrt(h / REF_HOURS), Y_MIN_D), Y_MAX_D * 1.15) for h in days["hores"]]
    days["hover"] = [f"{d:%a %d/%m}<br>" + "<br>".join(f"<b>{a}</b> · {cm.fmt_dur(t)}" for a, t in zip(ll, dd))
                     + ("<br><i>clica per veure el mes</i>" if n > 1 else "")
                     for d, ll, dd, n in zip(days["dia"], days["llista"], days["durades"], days["n"])]
    order = cm.group_order(days["familia"])
    for fam in order:
        g = days[days["familia"] == fam]
        hollow = cm.is_hollow(fam)
        fig.add_trace(go.Scatter(
            x=g["x"], y=g["y"], mode="markers", name=fam, hovertext=g["hover"],
            customdata=list(zip(g["key"], g["n"], [str(d) for d in g["dia"]])),
            hovertemplate="%{hovertext}<extra></extra>",
            marker=dict(size=g["d_px"], sizemode="diameter", opacity=1,
                        color=cm.C["surface"] if hollow else colors[fam],
                        line=dict(color=colors[fam] if hollow else cm.C["surface"], width=2 if hollow else 1)),
            selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1)),
        ))
    rows = math.ceil(12 / YEAR_COLS)
    fig.update_xaxes(range=[-0.7, YEAR_COLS * BLOCK_W - 1.0], visible=False, fixedrange=True)
    fig.update_yaxes(range=[rows * BLOCK_H - 0.6, -0.4], visible=False, fixedrange=True,
                     scaleanchor="x", scaleratio=1)
    cm.fig_done(fig, 860, shapes=shapes, annotations=ann, hovermode="closest", dragmode=False,
                margin=dict(l=8, r=8, t=40, b=8), clickmode="event+select")
    fig.update_layout(legend=dict(orientation="h", x=0, xanchor="left", y=1.0, yref="container", yanchor="top",
                                  itemsizing="constant"))
    return fig, y


# ------------------------------------------------- vista mensual amb activitats
MAX_PER_DAY = 4


def _css_month(colors: dict[str, str], keys_by_family: dict[str, list[str]], today_key: str | None) -> str:
    """Estil de les cel·les i de cada activitat (franja del color de la família, text en tinta)."""
    ink, ink2, grid, surface = cm.C["ink"], cm.C["ink2"], cm.C["grid"], cm.C["surface"]
    css = [f"""
    div[class*="st-key-calday_"] {{ border:1px solid {grid}; border-radius:6px; padding:4px 5px 5px 5px;
        background:{surface}; min-height:118px; gap:3px !important; }}
    div[class*="st-key-calday_out_"] {{ background:transparent; opacity:.45; }}
    div[class*="st-key-calday_"] p {{ margin:0; }}
    div[class*="st-key-calday_"] [data-testid="stMarkdownContainer"] {{ margin:0 !important; }}
    div[class*="st-key-calday_"] [data-testid="stElementContainer"]:has(.cal-daynum) {{
        height:18px; min-height:18px; margin-bottom:2px; overflow:visible; }}
    .cal-daynum {{ display:block; height:16px; line-height:16px; }}
    div[class*="st-key-calact_"] button {{ width:100%; min-height:0; padding:2px 6px; justify-content:flex-start;
        border:none; border-radius:4px; color:{ink}; }}
    div[class*="st-key-calact_"] button > div, div[class*="st-key-calact_"] button [data-testid="stMarkdownContainer"] {{
        justify-content:flex-start !important; width:100%; text-align:left; }}
    div[class*="st-key-calact_"] button p {{ font-size:12px; line-height:1.25; text-align:left;
        white-space:normal; overflow-wrap:anywhere; }}
    div[class*="st-key-calact_"] button:hover {{ filter:brightness(0.95); }}
    .cal-daynum {{ font-size:12px; color:{ink2}; }}
    .cal-week {{ font-size:12px; color:{ink2}; text-align:center; padding-top:46px; }}
    """]
    if today_key:
        css.append(f"div.st-key-{today_key} {{ border:2px solid {ink}; }}")
    for fam, keys in keys_by_family.items():
        col = colors[fam]
        other = cm.is_hollow(fam)
        sel = ", ".join(f"div.st-key-calact_{k} button" for k in keys)
        css.append(f"{sel} {{ background:{col}1f; border-left:4px {'dotted' if other else 'solid'} {col}; }}")
    return "<style>" + "\n".join(css) + "</style>"


def month_grid(W: pd.DataFrame, year: int, month: int, colors: dict[str, str]) -> str | None:
    """Graella del mes amb un botó per activitat (nom i durada). Retorna la clau clicada, si n'hi ha."""
    weeks = pycal.Calendar(firstweekday=0).monthdatescalendar(year, month)
    first, last = weeks[0][0], weeks[-1][-1]
    m = W[(W["start"].dt.date >= first) & (W["start"].dt.date <= last)].sort_values("start")
    by_day = {d: g for d, g in m.groupby(m["start"].dt.date)}
    today = date.today()
    keys_by_family: dict[str, list[str]] = {}
    for fam, g in m.groupby(cm.GCOL):
        keys_by_family[fam] = list(g["key"])
    today_key = f"calday_in_{today:%Y%m%d}" if first <= today <= last and today.month == month else None
    st.html(_css_month(colors, keys_by_family, today_key))

    head = st.columns([1] * 7 + [0.55], gap="small")
    for i, lab in enumerate(WEEKDAYS + ["Setmana"]):
        head[i].markdown(f"<div class='cal-daynum' style='text-align:center'>{lab}</div>", unsafe_allow_html=True)
    clicked = None
    for wk in weeks:
        cols = st.columns([1] * 7 + [0.55], gap="small")
        for i, d in enumerate(wk):
            inside = d.month == month
            box = cols[i].container(key=f"calday_{'in' if inside else 'out'}_{d:%Y%m%d}")
            num = f"<b>{d.day}</b>" if d == today else str(d.day)
            box.markdown(f"<span class='cal-daynum'>{num}</span>", unsafe_allow_html=True)
            g = by_day.get(d)
            if g is None:
                continue
            for r in list(g.itertuples())[:MAX_PER_DAY]:
                dist = f" · {r.km:.1f} km" if pd.notna(r.km) and r.km > 0 else ""
                tip = (f"{r.start:%H:%M} · {r.activitat} · {cm.fmt_dur(r.total_time_s)}{dist}"
                       + (f" · ↑{r.ascent_m:.0f} m" if pd.notna(r.ascent_m) and r.ascent_m > 0 else ""))
                if box.button(f"{r.activitat}  \n{cm.fmt_dur(r.total_time_s)}", key=f"calact_{r.key}", help=tip,
                              width="stretch"):
                    clicked = r.key
            if len(g) > MAX_PER_DAY:
                box.caption(f"+{len(g) - MAX_PER_DAY} més")
        h = W[(W["start"].dt.date >= wk[0]) & (W["start"].dt.date <= wk[-1])]["hores"].sum()
        cols[7].markdown(f"<div class='cal-week'>{h:.1f} h</div>" if h else "<div class='cal-week'>—</div>",
                         unsafe_allow_html=True)
    # llegenda de famílies presents
    fams = cm.group_order(keys_by_family)
    if fams:
        items = "".join(
            f"<span style='display:inline-flex;align-items:center;margin-right:16px;font-size:12px;color:{cm.C['ink2']}'>"
            f"<span style='width:14px;height:10px;border-radius:2px;margin-right:6px;"
            f"background:{colors[f]}1f;border-left:4px {'dotted' if cm.is_hollow(f) else 'solid'} {colors[f]}'></span>{f}</span>"
            for f in fams)
        st.markdown(f"<div style='margin-top:6px'>{items}</div>", unsafe_allow_html=True)
    return clicked


def _clicked(ev) -> list:
    pts = (ev.selection.points if ev and getattr(ev, "selection", None) else []) or []
    return [p.get("customdata") for p in pts if p.get("customdata") is not None]


def _summary(df: pd.DataFrame, label: str) -> None:
    k = st.columns(4)
    k[0].metric("Entrenaments", len(df))
    k[1].metric("Temps", cm.fmt_h(df["hores"].sum()))
    k[2].metric("Distància (km)", f"{df['km'].sum():,.0f}".replace(",", "."))
    k[3].metric("Desnivell + (m)", f"{df['ascent_m'].sum():,.0f}".replace(",", "."))


def _by_activity(df: pd.DataFrame, label: str) -> None:
    if df.empty:
        return
    t = (df.groupby(["familia", "activitat"])
           .agg(entrenaments=("key", "count"), hores=("hores", "sum"), km=("km", "sum"),
                desnivell_m=("ascent_m", "sum"))
           .reset_index().sort_values("hores", ascending=False))
    with st.expander(f"Resum {label} per activitat"):
        st.dataframe(cm.rnd(t, 1), width="stretch", hide_index=True)


def render() -> None:
    from mhounto.dashboard import nav  # import diferit: nav importa aquest mòdul

    cm.require_db()
    W = cm.workouts()
    st.title("Calendari")
    if W.empty:
        st.info("Cap entrenament.")
        return
    if "cal_month" not in st.session_state:
        last = W["start"].max()
        st.session_state["cal_month"] = date(last.year, last.month, 1)
    if "cal_mode_next" in st.session_state:  # canvi de vista demanat per un clic (abans de crear el widget)
        st.session_state["cal_mode"] = st.session_state.pop("cal_mode_next")
    if not st.session_state.get("cal_mode"):
        st.session_state["cal_mode"] = "Mes"
    nonce = st.session_state.get("nav_nonce", 0)

    def shift(n: int) -> None:
        d = st.session_state["cal_month"]
        step = 12 if st.session_state.get("cal_mode") == "Any" else 1
        y, mth = divmod(d.year * 12 + d.month - 1 + n * step, 12)
        st.session_state["cal_month"] = date(y, mth + 1, 1)

    def to_today() -> None:
        t = date.today()
        st.session_state["cal_month"] = date(t.year, t.month, 1)

    cur = st.session_state["cal_month"]
    yearly = st.session_state["cal_mode"] == "Any"
    c0, c1, c2, c3, c4 = st.columns([1.3, 0.7, 3, 0.7, 1], vertical_alignment="center")
    c0.segmented_control("Vista", ["Mes", "Any"], key="cal_mode", label_visibility="collapsed")
    c1.button("◀", on_click=shift, args=(-1,), width="stretch", help="Any anterior" if yearly else "Mes anterior")
    title = str(cur.year) if yearly else f"{MONTHS[cur.month - 1].capitalize()} {cur.year}"
    c2.markdown(f"<h3 style='text-align:center;margin:0'>{title}</h3>", unsafe_allow_html=True)
    c3.button("▶", on_click=shift, args=(1,), width="stretch", help="Any següent" if yearly else "Mes següent")
    c4.button("Avui", on_click=to_today, width="stretch")

    colors = cm.group_colors()
    if yearly:
        fig, y = year_figure(W, cur.year, colors)
        _summary(y, "de l'any")
        ev = st.plotly_chart(fig, width="stretch", theme=None, key=f"caly_{cur.year}_{nonce}", on_select="rerun",
                             selection_mode="points", config={"displayModeBar": False})
        st.caption("Un cercle per dia: color de l'activitat principal, àrea proporcional a les hores del dia "
                   "(cercle gran ≈ 4 h). Clica un dia per obrir l'activitat; si n'hi ha diverses, s'obre el mes.")
        _by_activity(y, "de l'any")
        hits = [c for c in _clicked(ev) if isinstance(c, (list, tuple)) and len(c) == 3]
        if hits:
            key, n, day = hits[0]
            if int(n) == 1:
                nav.open_workout(key, "calendari")
            else:
                d = date.fromisoformat(day)
                st.session_state["nav_nonce"] = nonce + 1
                st.session_state["cal_month"] = d.replace(day=1)
                st.session_state["cal_mode_next"] = "Mes"
                st.rerun()
        return

    inm = W[(W["start"].dt.year == cur.year) & (W["start"].dt.month == cur.month)]
    _summary(inm, "del mes")
    style = st.segmented_control("Mostra", ["Activitats", "Cercles"], default="Activitats", key="cal_style",
                                 label_visibility="collapsed") or "Activitats"
    if style == "Activitats":
        clicked = month_grid(W, cur.year, cur.month, colors)
        st.caption("Cada activitat porta la franja del seu color (Diari → Preferències). Clica-la per obrir-ne la fitxa; "
                   "passa-hi el ratolí per veure'n el detall.")
        _by_activity(inm, "del mes")
        if clicked:
            nav.open_workout(clicked, "calendari")
        return
    fig, m = month_figure(W, cur.year, cur.month, colors)
    ev = st.plotly_chart(fig, width="stretch", theme=None, key=f"cal_{cur:%Y%m}_{nonce}", on_select="rerun",
                         selection_mode="points", config={"displayModeBar": False})
    st.caption("L'àrea de cada cercle és proporcional a la durada de l'entrenament (cercle gran ≈ 4 h). "
               "Clica una activitat per obrir-ne la fitxa.")
    _by_activity(inm, "del mes")
    keys = [c for c in _clicked(ev) if isinstance(c, str)]
    if keys:
        nav.open_workout(keys[0], "calendari")
