"""
Team color themes for the site: a visitor picks the team they support and the UI takes its colors.

Each team has a primary and a secondary color (the clubs' published brand colors). Brand colors were made
for jerseys, not for a dark interface, so every theme is derived with WCAG 2.1 contrast guards:

- ``accent``      button fills and highlights: a team color with at least 3:1 against the page.
- ``accent_ink``  text on an accent fill: white or the page color, whichever reads, at least 4.5:1.
- ``accent_text`` accent-colored text on the page and on cards: lightened until it reaches 4.5:1.
- ``bar``         a team's segment in a probability bar: at least 3:1 against a card.

A color that fails is lightened toward white step by step, so it keeps its hue.

The whole palette follows the team, not only the accents: the page (``boards``), cards (``surface``,
``surface_2``), the header band (``head_top``), text (``ice``, ``muted``) and links are dark and light shades
of the team's hue (Devils pages are deep red, Stars pages deep green). Signal colors (win, loss, the live
red) keep their meaning and are only lightened where a team's cards would make them hard to read.
"""
import colorsys
from typing import Dict, Optional, Tuple

BOARDS = "#0B1622"       # page background ("rink boards")
SURFACE = "#152536"      # cards
INK_LIGHT = "#FFFFFF"

# The neutral palette, exactly as in static/css/tokens.css (test_neutral_palette_is_the_one_in_tokens_css).
NEUTRAL = {
    "boards": BOARDS, "surface": SURFACE, "surface_2": "#1C3046", "head_top": SURFACE,
    "ice": "#F4F7FA", "muted": "#9AA8BA", "link": "#4DA3FF",
    "goal_red_text": "#FF5468", "win": "#3DDC97", "loss": "#FF7A85",
}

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

def _hls(h: float, lightness: float, saturation: float) -> str:
    return _hex(c * 255 for c in colorsys.hls_to_rgb(h, lightness, saturation))


def _is_chromatic(color: str) -> bool:
    """False for colors that are nearly black, white or gray."""
    _, light, s = colorsys.rgb_to_hls(*(c / 255 for c in _rgb(color)))
    return s >= 0.25 and 0.09 <= light <= 0.92


def _team_hue(primary: str, secondary: str) -> Tuple[float, float]:
    """(hue, saturation) of the team color the page is tinted with: the primary, unless it is nearly black,
    white or gray (Seattle's navy is almost black, so its sea blue is used). Gray teams get a neutral page."""
    for color in (primary, secondary):
        if _is_chromatic(color):
            h, _, s = colorsys.rgb_to_hls(*(c / 255 for c in _rgb(color)))
            return h, s
    return 0.0, 0.0


def _palette(primary: str, secondary: str) -> Dict[str, str]:
    h, s = _team_hue(primary, secondary)
    boards = _hls(h, 0.075, min(s, 0.65))
    surface = _hls(h, 0.125, min(s, 0.5))
    surface_2 = _hls(h, 0.17, min(s, 0.42))
    p = {
        "boards": boards, "surface": surface, "surface_2": surface_2,
        "head_top": _hls(h, 0.21, min(s, 0.7)),
        "ice": _hls(h, 0.965, min(s, 0.4)),
        "muted": _lighten_until(_hls(h, 0.72, min(s, 0.25)), surface_2, 4.5),
    }
    for key in ("goal_red_text", "win", "loss"):
        p[key] = _lighten_until(NEUTRAL[key], surface_2, 4.5)
    return p


def theme(abbrev: Optional[str]) -> Dict[str, str]:
    known = (abbrev or "") in TEAM_COLORS
    primary, secondary = TEAM_COLORS.get(abbrev or "", DEFAULT_COLORS)
    palette = _palette(primary, secondary) if known else dict(NEUTRAL)
    boards, surface = palette["boards"], palette["surface"]
    visible = [c for c in (primary, secondary) if contrast(c, boards) >= 3.0]
    if known and primary not in visible and not any(_is_chromatic(c) for c in visible) and _is_chromatic(primary):
        visible = []          # Stars green beats their gray, Leafs blue beats white: lighten the primary instead
    accent = visible[0] if visible else _lighten_until(primary, boards, 3.0)
    ink = max((INK_LIGHT, boards), key=lambda c: contrast(c, accent))
    if contrast(ink, accent) < 4.5:                  # mid-tone fill: lighten until dark text reads
        accent = _lighten_until(accent, boards, 7.0)
        ink = boards
    accent_text = _lighten_until(accent, palette["surface_2"] if known else surface, 4.5)
    if known:
        palette["link"] = accent_text                # links and the focus ring take the team color too
    return {
        "primary": primary,
        "secondary": secondary,
        "accent": accent,
        "accent_ink": ink,
        "accent_text": accent_text,
        "bar": _lighten_until(accent, surface, 3.0),
        **palette,
    }


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def _vars(t: Dict[str, str]) -> str:
    return (f"--accent:{t['accent']};--accent-ink:{t['accent_ink']};--accent-text:{t['accent_text']};"
            f"--accent-bar:{t['bar']};--team-primary:{t['primary']};--team-secondary:{t['secondary']};"
            f"--boards:{t['boards']};--surface:{t['surface']};--surface-2:{t['surface_2']};"
            f"--head-top:{t['head_top']};--line:{_rgba(t['ice'], 0.10)};--line-strong:{_rgba(t['ice'], 0.22)};"
            f"--ice:{t['ice']};--muted:{t['muted']};--link:{t['link']};--goal-red-text:{t['goal_red_text']};"
            f"--win:{t['win']};--loss:{t['loss']}")


def theme_css() -> str:
    """CSS custom properties for the neutral default and every team (``<html data-team="NJD">``)."""
    rules = [":root{" + _vars(theme(None)) + "}"]
    rules += [f':root[data-team="{a}"]{{{_vars(theme(a))}}}' for a in sorted(TEAM_COLORS)]
    return "\n".join(rules)


def bar_colors() -> Dict[str, str]:
    """Abbreviation -> probability-bar color, for the browser."""
    return {a: theme(a)["bar"] for a in TEAM_COLORS}
