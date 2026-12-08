"""Paleta i plantilla Plotly (paleta de referència validada, mode clar i fosc)."""
from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# Ordre fix de les ranures categòriques (validat per a daltonisme, ranures adjacents).
CATEGORICAL = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
}
OTHER = {"light": "#9c9c9c", "dark": "#666666"}
SEQUENTIAL_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
CHROME = {
    "light": {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2"},
    "dark": {"surface": "#191919", "ink": "#efefef", "ink2": "#9c9c9c", "grid": "#303030", "axis": "#474747"},
}
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'
MAX_CATEGORIES = 7  # la resta es plega a «Altres»


def register(mode: str) -> str:
    c = CHROME[mode]
    name = f"suunto_{mode}"
    axis = dict(gridcolor=c["grid"], gridwidth=1, linecolor=c["axis"], zeroline=False,
                tickfont=dict(color=c["ink2"], size=12), title=dict(font=dict(color=c["ink2"], size=12)),
                showline=True, ticks="", automargin=True)
    pio.templates[name] = go.layout.Template(layout=dict(
        font=dict(family=FONT, color=c["ink"], size=13),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        colorway=CATEGORICAL[mode],
        xaxis=axis, yaxis=axis,
        hovermode="x unified",
        hoverlabel=dict(font=dict(family=FONT, size=12)),
        title=dict(x=0, xref="paper", y=0.98, yref="container", yanchor="top",
                   font=dict(size=15, color=c["ink"])),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0,
                    font=dict(color=c["ink2"], size=12), title=dict(text="")),
        margin=dict(l=56, r=16, t=76, b=40),
        bargap=0.15,
    ))
    return name


def activity_colors(activities_by_frequency: list[str], mode: str) -> dict[str, str]:
    """Color per activitat, fix per a tot el conjunt de dades (no depèn del filtre)."""
    pal = CATEGORICAL[mode]
    colors = {a: pal[i] for i, a in enumerate(activities_by_frequency[:MAX_CATEGORIES])}
    colors["Altres"] = OTHER[mode]
    return colors
