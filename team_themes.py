"""
Team color themes for the site: a visitor picks the team they support and the UI takes its colors.

Each team has a primary and a secondary color (the clubs' published brand colors). Brand colors were made
for jerseys, not for a dark interface, so every theme is derived with WCAG 2.1 contrast guards:

- ``accent``      button fills and highlights: a team color with at least 3:1 against the page.
- ``accent_ink``  text on an accent fill: white or the page color, whichever reads, at least 4.5:1.
- ``accent_text`` accent-colored text on the page and on cards: lightened until it reaches 4.5:1.
- ``bar``         a team's segment in a probability bar: at least 3:1 against a card.

A color that fails is lightened toward white step by step, so it keeps its hue.
"""
from typing import Dict, Optional, Tuple

BOARDS = "#0B1622"       # page background ("rink boards")
SURFACE = "#152536"      # cards
INK_LIGHT = "#FFFFFF"

# Neutral theme, used until a visitor picks a team: goal-light red.
DEFAULT_COLORS = ("#E4002B", "#4DA3FF")

# Abbreviation -> (primary, secondary)
TEAM_COLORS: Dict[str, Tuple[str, str]] = {
    "ANA": ("#FC4C02", "#000000"),
    "BOS": ("#FFB81C", "#000000"),
    "BUF": ("#003087", "#FFB81C"),
    "CGY": ("#C8102E", "#F1BE48"),
    "CAR": ("#CE1126", "#000000"),
    "CHI": ("#CF0A2C", "#000000"),
    "COL": ("#6F263D", "#236192"),
    "CBJ": ("#002654", "#CE1126"),
    "DAL": ("#006847", "#8F8F8C"),
    "DET": ("#CE1126", "#FFFFFF"),
    "EDM": ("#041E42", "#FF4C00"),
    "FLA": ("#041E42", "#C8102E"),
    "LAK": ("#111111", "#A2AAAD"),
    "MIN": ("#154734", "#A6192E"),
    "MTL": ("#AF1E2D", "#192168"),
    "NSH": ("#FFB81C", "#041E42"),
    "NJD": ("#CE1126", "#000000"),
    "NYI": ("#00539B", "#F47D30"),
    "NYR": ("#0038A8", "#CE1126"),
    "OTT": ("#C52032", "#000000"),
    "PHI": ("#F74902", "#000000"),
    "PIT": ("#FCB514", "#000000"),
    "SJS": ("#006D75", "#EA7200"),
    "SEA": ("#001628", "#99D9D9"),
    "STL": ("#002F87", "#FCB514"),
    "TBL": ("#002868", "#FFFFFF"),
    "TOR": ("#00205B", "#FFFFFF"),
    "UTA": ("#69B3E7", "#090909"),
    "VAN": ("#00205B", "#00843D"),
    "VGK": ("#B4975A", "#333F42"),
    "WSH": ("#C8102E", "#041E42"),
    "WPG": ("#041E42", "#AC162C"),
}


# ---- color math (WCAG 2.1 relative luminance) ----------------------------

def _rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02X}" for c in rgb)


def luminance(hex_color: str) -> float:
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in _rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _lighten_until(color: str, against: str, ratio: float) -> str:
    """Mix ``color`` toward white in 5% steps until it reaches ``ratio`` against ``against``."""
    r, g, b = _rgb(color)
    for step in range(21):
        t = step / 20
        candidate = _hex((r + (255 - r) * t, g + (255 - g) * t, b + (255 - b) * t))
        if contrast(candidate, against) >= ratio:
            return candidate
    return INK_LIGHT


# ---- themes -------------------------------------------------------------

def theme(abbrev: Optional[str]) -> Dict[str, str]:
    primary, secondary = TEAM_COLORS.get(abbrev or "", DEFAULT_COLORS)
    visible = [c for c in (primary, secondary) if contrast(c, BOARDS) >= 3.0]
    accent = visible[0] if visible else _lighten_until(primary, BOARDS, 3.0)
    ink = max((INK_LIGHT, BOARDS), key=lambda c: contrast(c, accent))
    if contrast(ink, accent) < 4.5:                  # mid-tone fill: lighten until dark text reads
        accent = _lighten_until(accent, BOARDS, 7.0)
        ink = BOARDS
    return {
        "primary": primary,
        "secondary": secondary,
        "accent": accent,
        "accent_ink": ink,
        "accent_text": _lighten_until(accent, SURFACE, 4.5),
        "bar": _lighten_until(accent, SURFACE, 3.0),
    }


def _vars(t: Dict[str, str]) -> str:
    return (f"--accent:{t['accent']};--accent-ink:{t['accent_ink']};--accent-text:{t['accent_text']};"
            f"--accent-bar:{t['bar']};--team-primary:{t['primary']};--team-secondary:{t['secondary']}")


def theme_css() -> str:
    """CSS custom properties for the neutral default and every team (``<html data-team="NJD">``)."""
    rules = [":root{" + _vars(theme(None)) + "}"]
    rules += [f':root[data-team="{a}"]{{{_vars(theme(a))}}}' for a in sorted(TEAM_COLORS)]
    return "\n".join(rules)


def bar_colors() -> Dict[str, str]:
    """Abbreviation -> probability-bar color, for the browser."""
    return {a: theme(a)["bar"] for a in TEAM_COLORS}
