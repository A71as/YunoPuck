"""
Team color themes for the site: a visitor picks the team they support and the UI takes its colors.

Each team has a primary and a secondary color (the clubs' published brand colors). Brand colors were made
for jerseys, not for a dark interface, so every theme is derived with WCAG 2.1 contrast guards:

- ``accent``      button fills and highlights: a team color with at least 3:1 against the page.
- ``accent_ink``  text on an accent fill: white or the page color, whichever reads, at least 4.5:1.
- ``accent_text`` accent-colored text on the page and on cards: lightened until it reaches 4.5:1.
- ``bar``         a team's segment in a probability bar: at least 3:1 against a card.

A color that fails is lightened toward white step by step, so it keeps its hue.

Color blocking (D28): one hue in light and dark shades made teams that share a hue hard to tell apart, so a
team is several of its own colors, each owning a fixed place, like a jersey:

- ``band``      the nav, filled with one team color, with readable ink (``band_ink``, ``band_muted``) and a mark
                color for the wordmark and the active link (``band_mark``).
- ``stripe_1``, ``stripe_2``  hem stripes under the band.
- ``ground``    the color the page and cards are dark shades of (``boards``, ``surface``, ``surface_2``,
                ``head_top``); black, gray or silver gives a neutral page.
- ``accent``    buttons, links and highlights, kept readable by the guards above.

Every color comes from the club's palette (``TEAM_PALETTES``). Clubs that share colors (Devils and Hurricanes,
Sabres and Blues) are told apart by which color goes where; ``look_distance`` measures it and the tests keep every
pair apart. Signal colors (win, loss, the live red) keep their meaning and are only lightened where a team's
cards would make them hard to read.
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


# Each club's published palette (primary first). Looks may use only these.
TEAM_PALETTES: Dict[str, Tuple[str, ...]] = {
    "ANA": ("#FC4C02", "#B9975B", "#C1C6C8", "#111111"),
    "BOS": ("#FFB81C", "#111111", "#FFFFFF", "#8F8F8C"),
    "BUF": ("#003087", "#FFB81C", "#A2AAAD", "#FFFFFF"),
    "CGY": ("#C8102E", "#F1BE48", "#111111", "#FFFFFF"),
    "CAR": ("#CE1126", "#111111", "#A4A9AD", "#FFFFFF"),
    "CHI": ("#CF0A2C", "#111111", "#FFFFFF"),
    "COL": ("#6F263D", "#236192", "#A2AAAD", "#111111"),
    "CBJ": ("#002654", "#CE1126", "#A4A9AD", "#FFFFFF"),
    "DAL": ("#006847", "#8F8F8C", "#111111", "#FFFFFF"),
    "DET": ("#CE1126", "#FFFFFF"),
    "EDM": ("#041E42", "#FF4C00", "#FFFFFF"),
    "FLA": ("#041E42", "#C8102E", "#B9975B", "#FFFFFF"),
    "LAK": ("#111111", "#A2AAAD", "#FFFFFF"),
    "MIN": ("#154734", "#A6192E", "#EAAA00", "#DDCBA4"),
    "MTL": ("#AF1E2D", "#192168", "#FFFFFF"),
    "NSH": ("#FFB81C", "#041E42", "#FFFFFF"),
    "NJD": ("#CE1126", "#111111", "#FFFFFF"),
    "NYI": ("#00539B", "#F47D30", "#FFFFFF"),
    "NYR": ("#0038A8", "#CE1126", "#FFFFFF"),
    "OTT": ("#C52032", "#111111", "#C2912C", "#FFFFFF"),
    "PHI": ("#F74902", "#111111", "#FFFFFF"),
    "PIT": ("#FCB514", "#111111", "#FFFFFF"),
    "SJS": ("#006D75", "#EA7200", "#111111", "#FFFFFF"),
    "SEA": ("#001628", "#99D9D9", "#355464", "#E9072B"),
    "STL": ("#002F87", "#FCB514", "#041E42", "#FFFFFF"),
    "TBL": ("#002868", "#FFFFFF"),
    "TOR": ("#00205B", "#FFFFFF"),
    "UTA": ("#69B3E7", "#090909", "#FFFFFF", "#111111"),
    "VAN": ("#00205B", "#00843D", "#FFFFFF"),
    "VGK": ("#B4975A", "#333F42", "#C8102E", "#111111"),
    "WSH": ("#C8102E", "#041E42", "#FFFFFF"),
    "WPG": ("#041E42", "#004C97", "#AC162C", "#A2AAAD", "#FFFFFF"),
}

# Where each color goes: band, stripe 1, stripe 2, ground, accent.
_LOOKS = {
    "ANA": ("#FC4C02", "#B9975B", "#C1C6C8", "#B9975B", "#FC4C02"),
    "BOS": ("#FFB81C", "#111111", "#FFFFFF", "#8F8F8C", "#FFB81C"),
    "BUF": ("#003087", "#FFB81C", "#FFFFFF", "#003087", "#FFB81C"),
    "CGY": ("#C8102E", "#F1BE48", "#111111", "#C8102E", "#F1BE48"),
    "CAR": ("#111111", "#CE1126", "#A4A9AD", "#A4A9AD", "#CE1126"),
    "CHI": ("#CF0A2C", "#FFFFFF", "#111111", "#CF0A2C", "#FFFFFF"),
    "COL": ("#6F263D", "#236192", "#A2AAAD", "#236192", "#A2AAAD"),
    "CBJ": ("#002654", "#CE1126", "#A4A9AD", "#CE1126", "#A4A9AD"),
    "DAL": ("#006847", "#8F8F8C", "#111111", "#8F8F8C", "#006847"),
    "DET": ("#FFFFFF", "#CE1126", "#FFFFFF", "#CE1126", "#CE1126"),
    "EDM": ("#FF4C00", "#041E42", "#FFFFFF", "#041E42", "#FF4C00"),
    "FLA": ("#C8102E", "#B9975B", "#041E42", "#041E42", "#B9975B"),
    "LAK": ("#111111", "#A2AAAD", "#FFFFFF", "#111111", "#A2AAAD"),
    "MIN": ("#DDCBA4", "#A6192E", "#154734", "#154734", "#EAAA00"),
    "MTL": ("#AF1E2D", "#FFFFFF", "#192168", "#192168", "#AF1E2D"),
    "NSH": ("#FFB81C", "#FFFFFF", "#041E42", "#041E42", "#FFB81C"),
    "NJD": ("#CE1126", "#FFFFFF", "#111111", "#111111", "#CE1126"),
    "NYI": ("#F47D30", "#00539B", "#FFFFFF", "#00539B", "#F47D30"),
    "NYR": ("#0038A8", "#CE1126", "#FFFFFF", "#0038A8", "#CE1126"),
    "OTT": ("#111111", "#C2912C", "#C52032", "#C52032", "#C52032"),
    "PHI": ("#F74902", "#111111", "#FFFFFF", "#F74902", "#F74902"),
    "PIT": ("#111111", "#FCB514", "#FFFFFF", "#FCB514", "#FCB514"),
    "SJS": ("#006D75", "#EA7200", "#111111", "#006D75", "#EA7200"),
    "SEA": ("#99D9D9", "#E9072B", "#355464", "#001628", "#99D9D9"),
    "STL": ("#002F87", "#FFFFFF", "#FCB514", "#FCB514", "#FCB514"),
    "TBL": ("#002868", "#FFFFFF", "#002868", "#002868", "#FFFFFF"),
    "TOR": ("#FFFFFF", "#00205B", "#FFFFFF", "#00205B", "#00205B"),
    "UTA": ("#69B3E7", "#090909", "#FFFFFF", "#111111", "#69B3E7"),
    "VAN": ("#00205B", "#00843D", "#FFFFFF", "#00843D", "#00843D"),
    "VGK": ("#B4975A", "#C8102E", "#333F42", "#333F42", "#B4975A"),
    "WSH": ("#C8102E", "#041E42", "#FFFFFF", "#C8102E", "#FFFFFF"),
    "WPG": ("#004C97", "#A2AAAD", "#AC162C", "#041E42", "#A2AAAD"),
}
TEAM_LOOKS: Dict[str, Dict[str, str]] = {
    a: dict(zip(("band", "stripe_1", "stripe_2", "ground", "accent"), v)) for a, v in _LOOKS.items()}

# No team picked: the rink. Boards-colored band over a red line and a blue line.
NEUTRAL_LOOK = {"band": BOARDS, "stripe_1": "#E4002B", "stripe_2": "#4DA3FF"}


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


def _band(look: Dict[str, str]) -> Dict[str, str]:
    band = look["band"]
    ink = max((INK_LIGHT, "#0B0B0B"), key=lambda c: contrast(c, band))
    muted = _mix(ink, band, 0.80)
    if contrast(muted, band) < 4.5:
        muted = ink
    mark = next((c for c in (look["stripe_1"], look["stripe_2"]) if contrast(c, band) >= 3.0), ink)
    return {"band": band, "band_ink": ink, "band_muted": muted, "band_mark": mark,
            "stripe_1": look["stripe_1"], "stripe_2": look["stripe_2"]}


def _mix(a: str, b: str, t: float) -> str:
    """``t`` of ``a`` and the rest ``b``."""
    return _hex(x * t + y * (1 - t) for x, y in zip(_rgb(a), _rgb(b)))


def theme(abbrev: Optional[str]) -> Dict[str, str]:
    known = (abbrev or "") in TEAM_LOOKS
    primary, secondary = TEAM_COLORS.get(abbrev or "", DEFAULT_COLORS)
    if known:
        look = TEAM_LOOKS[abbrev]
        palette = _palette(look["ground"], look["ground"])
        accent = look["accent"]
    else:
        look = NEUTRAL_LOOK
        palette = dict(NEUTRAL)
        accent = primary
    boards, surface = palette["boards"], palette["surface"]
    if contrast(accent, boards) < 3.0:
        accent = _lighten_until(accent, boards, 3.0)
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
        **_band(look),
    }


# ---- telling teams apart (D28) -------------------------------------------

def _oklab(hex_color: str) -> Tuple[float, float, float]:
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in _rgb(hex_color))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827675075 * m_ - 0.8086757660 * s_)


def _delta(a: str, b: str) -> float:
    return sum((x - y) ** 2 for x, y in zip(_oklab(a), _oklab(b))) ** 0.5


def look_distance(a: str, b: str) -> float:
    """How different two teams look: the largest difference among band, first stripe, page and accent (OKLab).
    The page is a dark shade, so its difference counts triple; the accent is small, so it counts 0.6."""
    ta, tb = theme(a), theme(b)
    la, lb = TEAM_LOOKS[a], TEAM_LOOKS[b]
    return max(_delta(la["band"], lb["band"]), _delta(la["stripe_1"], lb["stripe_1"]),
               3 * _delta(ta["surface"], tb["surface"]), 0.6 * _delta(la["accent"], lb["accent"]))


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def _vars(t: Dict[str, str]) -> str:
    return (f"--accent:{t['accent']};--accent-ink:{t['accent_ink']};--accent-text:{t['accent_text']};"
            f"--accent-bar:{t['bar']};--team-primary:{t['primary']};--team-secondary:{t['secondary']};"
            f"--boards:{t['boards']};--surface:{t['surface']};--surface-2:{t['surface_2']};"
            f"--head-top:{t['head_top']};--line:{_rgba(t['ice'], 0.10)};--line-strong:{_rgba(t['ice'], 0.22)};"
            f"--ice:{t['ice']};--muted:{t['muted']};--link:{t['link']};--goal-red-text:{t['goal_red_text']};"
            f"--win:{t['win']};--loss:{t['loss']};--band:{t['band']};--band-ink:{t['band_ink']};"
            f"--band-muted:{t['band_muted']};--band-mark:{t['band_mark']};--stripe-1:{t['stripe_1']};"
            f"--stripe-2:{t['stripe_2']}")


def theme_css() -> str:
    """CSS custom properties for the neutral default and every team (``<html data-team="NJD">``)."""
    rules = [":root{" + _vars(theme(None)) + "}"]
    rules += [f':root[data-team="{a}"]{{{_vars(theme(a))}}}' for a in sorted(TEAM_COLORS)]
    return "\n".join(rules)


def bar_colors() -> Dict[str, str]:
    """Abbreviation -> probability-bar color, for the browser."""
    return {a: theme(a)["bar"] for a in TEAM_COLORS}
