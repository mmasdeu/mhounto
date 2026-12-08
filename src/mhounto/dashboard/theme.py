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


# --------------------------------------------------------------------------
# Famílies d'activitat (com el calendari de l'app de Suunto, que acoloreix per
# grups). 7 famílies amb color + «Altres» (anell buit). Paleta cercada i validada
# amb validate_palette.js --pairs all (en un calendari qualsevol parell pot
# quedar de costat): clar CVD ≥12,4 / normal ≥23,2; fosc CVD ≥10,4 / normal ≥18,9.
FAMILIES = ["Córrer", "Bicicleta", "Aigua", "Muntanya i caminar", "Força i gimnàs", "Escalada", "Neu"]
FAMILY_COLORS = {
    "light": dict(zip(FAMILIES, ["#e9536a", "#2d35d4", "#26bfee", "#44600d", "#b0b71d", "#8f1379", "#a568f9"])),
    "dark": dict(zip(FAMILIES, ["#e81066", "#0450e6", "#2fa8c5", "#147811", "#c18f16", "#9722a7", "#9877f8"])),
}
OTHER_FAMILY = "Altres"
_FAMILY_OF = {
    "Córrer": {"RUNNING", "TRAIL_RUNNING", "TREADMILL", "TRACK_RUNNING", "VERTICAL_RUN", "ORIENTEERING",
               "TRACK_AND_FIELD", "OBSTACLE_RACING"},
    "Bicicleta": {"CYCLING", "MOUNTAIN_BIKING", "INDOOR_CYCLING", "GRAVEL_CYCLING", "E_BIKING", "E_MTB",
                  "CYCLOCROSS", "HAND_CYCLING"},
    "Aigua": {"SWIMMING", "OPENWATER_SWIMMING", "PADDLING", "ROWING", "KAYAKING", "CANOEING", "SUP", "SURFING",
              "KITESURFING_KITING", "WINDSURFING", "SAILING", "SNORKELING", "SCUBADIVING", "FREEDIVING",
              "SPEARFISHING", "MERMAIDING", "SWIMRUN", "AQUATHLON", "WATER_SPORTS"},
    "Muntanya i caminar": {"WALKING", "HIKING", "MOUNTAINEERING", "TREKKING", "NORDIC_WALKING", "SNOWSHOEING"},
    "Força i gimnàs": {"CIRCUIT_TRAINING", "CROSSFIT", "GYM", "AEROBICS", "INDOOR", "INDOOR_ROWING", "KETTLEBELL",
                       "CALISTHENICS", "CROSSTRAINER", "YOGA", "NEW_YOGA", "PILATES", "STRETCHING", "FITNESS_CLASS",
                       "OUTDOOR_GYM", "JUMP_ROPE", "GYMNASTICS"},
    "Escalada": {"CLIMBING"},
    "Neu": {"SKI_TOURING", "SKI_MOUNTAINEERING", "DOWNHILL_SKIING", "CROSS_COUNTRY_SKIING", "CLASSIC_SKIING",
            "SKATE_SKIING", "SNOWBOARDING", "SPLIT_BOARDING", "TELEMARKSKIING", "BACKCOUNTRY_SKIING", "BIATHLON",
            "ROLLER_SKIING", "ICE_SKATING"},
}
_NAME_TO_FAMILY = {n: f for f, names in _FAMILY_OF.items() for n in names}


def family_of(activity_enum_name: str) -> str:
    return _NAME_TO_FAMILY.get(activity_enum_name, OTHER_FAMILY)


def family_colors(mode: str) -> dict[str, str]:
    """Color per família, amb «Altres» en el gris de text secundari (es dibuixa com un anell buit)."""
    return {**FAMILY_COLORS[mode], OTHER_FAMILY: CHROME[mode]["ink2"]}


# --------------------------------------------------------------------------
# Paleta de Suunto / Sports Tracker per tipus d'activitat.
# Font: CSS públic de l'aplicació web de Sports Tracker (app germana de Suunto, mateixos IDs
# d'activitat): classes .activity-color-<id> a https://www.sports-tracker.com/styles/*.style.css
# (consultat el 2026-12-08). Només defineix els IDs 0–48; la resta hi surt en gris (#c1c1c1).
SUUNTO_ACTIVITY_COLORS: dict[int, str] = {
    0: "#ffc634",
    1: "#ec2a2a",
    2: "#00aff2",
    3: "#00ddfc",
    10: "#bddf25",
    11: "#fa9200",
    12: "#c888f1",
    13: "#1ddebf",
    14: "#00bfe8",
    15: "#886efc",
    16: "#38c443",
    17: "#f07ac4",
    18: "#5e69f5",
    19: "#c61a4d",
    20: "#ec66a5",
    21: "#23a6d4",
    22: "#56b3de",
    23: "#b0325e",
    24: "#76aa2d",
    25: "#bfa370",
    26: "#606060",
    27: "#4066c3",
    28: "#1ca8cc",
    29: "#e8ab2c",
    30: "#21a8ca",
    31: "#2ac1cb",
    32: "#da4593",
    33: "#009f16",
    34: "#c61a4d",
    35: "#c61a4d",
    36: "#c61a4d",
    37: "#c61a4d",
    38: "#c61a4d",
    39: "#c61a4d",
    40: "#c61a4d",
    41: "#c61a4d",
    42: "#c61a4d",
    43: "#c61a4d",
    44: "#c61a4d",
    45: "#c61a4d",
    46: "#c61a4d",
    47: "#c61a4d",
    48: "#c61a4d",
}
SUUNTO_GREY = "#c1c1c1"

# IDs sense color propi: es deriva del color de l'activitat més propera de la paleta (derivació
# de MhoUnto, no de Suunto), amb un desplaçament de lluminositat perquè no coincideixi amb la base.
DERIVED_FROM: dict[str, tuple[int, float]] = {
    "INDOOR_CYCLING": (2, -0.14), "GRAVEL_CYCLING": (2, 0.10), "E_BIKING": (2, -0.24), "CYCLOCROSS": (2, 0.18),
    "E_MTB": (10, -0.18), "HAND_CYCLING": (2, -0.30),
    "TREADMILL": (1, -0.16), "TRACK_RUNNING": (1, 0.12), "VERTICAL_RUN": (1, -0.26), "ORIENTEERING": (22, -0.16),
    "OBSTACLE_RACING": (1, 0.20), "TRACK_AND_FIELD": (1, 0.08),
    "MOUNTAINEERING": (11, -0.18), "TREKKING": (11, 0.12), "SNOWSHOEING": (11, -0.28),
    "CIRCUIT_TRAINING": (32, 0.0), "CROSSFIT": (23, 0.10), "AEROBICS": (32, -0.16), "INDOOR_ROWING": (15, -0.14),
    "KETTLEBELL": (23, -0.12), "CALISTHENICS": (20, -0.14), "CROSSTRAINER": (20, 0.10), "YOGA": (17, -0.14),
    "NEW_YOGA": (17, -0.14), "PILATES": (17, 0.10), "STRETCHING": (17, 0.16), "JUMP_ROPE": (20, -0.24),
    "GYMNASTICS": (32, 0.12), "FITNESS_CLASS": (32, 0.0),
    "OPENWATER_SWIMMING": (21, -0.16), "SWIMRUN": (21, 0.12), "AQUATHLON": (21, -0.24), "KAYAKING": (14, -0.14),
    "CANOEING": (14, 0.12), "SUP": (14, -0.24), "SURFING": (28, 0.12), "KITESURFING_KITING": (28, -0.14),
    "WINDSURFING": (28, -0.24), "SAILING": (28, 0.18), "SNORKELING": (21, 0.18), "SCUBADIVING": (28, -0.30),
    "FREEDIVING": (21, -0.30), "SPEARFISHING": (28, -0.20), "MERMAIDING": (21, 0.24), "WATER_SPORTS": (28, 0.0),
    "SKI_MOUNTAINEERING": (31, -0.16), "BACKCOUNTRY_SKIING": (31, 0.12), "SPLIT_BOARDING": (30, -0.16),
    "TELEMARKSKIING": (13, -0.16), "CLASSIC_SKIING": (3, -0.14), "SKATE_SKIING": (3, 0.10), "BIATHLON": (3, -0.24),
    "ROLLER_SKIING": (3, -0.30), "ICE_SKATING": (12, -0.14),
    "TRIATHLON": (21, -0.10), "DUATHLON": (1, -0.08),
    "PADEL": (19, 0.12), "FUTSAL": (33, 0.12), "FIELD_HOCKEY": (19, -0.12), "ICE_HOCKEY": (19, -0.18),
    "FRISBEE_GOLF": (16, -0.14),
}


def _srgb_to_oklab(hex_color: str) -> tuple[float, float, float]:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    l = 0.4122214708 * lin[0] + 0.5363325363 * lin[1] + 0.0514459929 * lin[2]
    m = 0.2119034982 * lin[0] + 0.6806995451 * lin[1] + 0.1073969566 * lin[2]
    s = 0.0883024619 * lin[0] + 0.2817188376 * lin[1] + 0.6299787005 * lin[2]
    l_, m_, s_ = (x ** (1 / 3) for x in (l, m, s))
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def _oklab_to_hex(L: float, a: float, b: float) -> str:
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
           -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    out = []
    for c in rgb:
        c = min(1.0, max(0.0, c))
        c = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        out.append(round(c * 255))
    return "#" + "".join(f"{v:02x}" for v in out)


def shade(hex_color: str, dL: float) -> str:
    """Desplaça la lluminositat OKLab (dL < 0 enfosqueix)."""
    L, a, b = _srgb_to_oklab(hex_color)
    return _oklab_to_hex(min(0.95, max(0.2, L + dL)), a, b)


def suunto_activity_color(activity_id: int | None, enum_name: str) -> tuple[str, bool]:
    """(color, derivat?) segons la paleta de Suunto / Sports Tracker."""
    if activity_id is not None and int(activity_id) in SUUNTO_ACTIVITY_COLORS:
        return SUUNTO_ACTIVITY_COLORS[int(activity_id)], False
    if enum_name in DERIVED_FROM:
        base, dL = DERIVED_FROM[enum_name]
        return (shade(SUUNTO_ACTIVITY_COLORS[base], dL) if dL else SUUNTO_ACTIVITY_COLORS[base]), True
    return SUUNTO_GREY, True
