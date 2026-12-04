"""Site revamp: each visitor picks a team and the UI takes that team's colors, without breaking contrast.

WCAG 2.1: text needs 4.5:1; meaningful non-text UI (button fills, bars) needs 3:1 against what's behind it."""
import re
from pathlib import Path

import pytest

from teams import HISTORICAL, TEAMS

CURRENT = set(TEAMS) - HISTORICAL      # the 32 teams a visitor can pick
REPO = Path(__file__).resolve().parents[1]


def test_every_current_team_has_colors():
    from team_themes import TEAM_COLORS
    assert set(TEAM_COLORS) == CURRENT and len(CURRENT) == 32
    for abbrev, (primary, secondary) in TEAM_COLORS.items():
        assert re.fullmatch(r"#[0-9A-F]{6}", primary) and re.fullmatch(r"#[0-9A-F]{6}", secondary), abbrev


def test_contrast_ratio_matches_wcag_reference_values():
    from team_themes import contrast
    assert contrast("#FFFFFF", "#000000") == pytest.approx(21.0)
    assert contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)


@pytest.mark.parametrize("abbrev", sorted(CURRENT) + [None])
def test_every_theme_is_readable_on_the_dark_ui(abbrev):
    """Checked against the team's own page and cards, since the whole palette follows the team."""
    from team_themes import contrast, theme
    t = theme(abbrev)
    boards, surface = t["boards"], t["surface"]
    assert contrast(t["accent"], boards) >= 3.0, "button fill must stand out from the page"
    assert contrast(t["accent_ink"], t["accent"]) >= 4.5, "button label must be readable on its fill"
    assert contrast(t["accent_text"], boards) >= 4.5 and contrast(t["accent_text"], surface) >= 4.5
    assert contrast(t["bar"], surface) >= 3.0, "probability bar segment must be visible on a card"


@pytest.mark.parametrize("abbrev", sorted(CURRENT) + [None])
def test_every_team_palette_keeps_text_readable(abbrev):
    from team_themes import contrast, luminance, theme
    t = theme(abbrev)
    backgrounds = (t["boards"], t["surface"], t["surface_2"])
    assert luminance(t["boards"]) < luminance(t["surface"]) < luminance(t["surface_2"]) < 0.06, "dark, raised in order"
    for bg in backgrounds:
        assert contrast(t["ice"], bg) >= 7.0, ("body text", bg)
        for key in ("muted", "link", "win", "loss"):
            assert contrast(t[key], bg) >= 4.5, (key, bg)
    for bg in backgrounds[:2]:                 # the LIVE pill sits on the page or a card, never on surface-2
        assert contrast(t["goal_red_text"], bg) >= 4.5, ("goal_red_text", bg)
    r, g, b = (int(t["win"][i:i + 2], 16) for i in (1, 3, 5))
    assert g > r and g > b, "win stays green whatever the team"
    r, g, b = (int(t["loss"][i:i + 2], 16) for i in (1, 3, 5))
    assert r > g and r > b, "loss stays red whatever the team"


def test_neutral_palette_is_the_one_in_tokens_css():
    """No team picked: the site looks exactly as designed in tokens.css."""
    from team_themes import theme
    tokens = (REPO / "static" / "css" / "tokens.css").read_text(encoding="utf-8")
    t = theme(None)
    for key, var in (("boards", "boards"), ("surface", "surface"), ("surface_2", "surface-2"), ("ice", "ice"),
                     ("muted", "muted"), ("goal_red_text", "goal-red-text"), ("win", "win"), ("loss", "loss")):
        assert re.search(rf"--{var}:\s*{t[key]};", tokens, re.I), key
    assert t["link"].upper() == "#4DA3FF"


def test_the_whole_page_takes_the_ground_color():
    """A team changes the page and cards, not just the accents. Since D28 the page is a dark shade of the look's
    ground color, which need not be the primary: Colorado's band is burgundy and its page blue, the Wild's page is
    forest green under a wheat band, the Devils' page is black under a red band."""
    from team_themes import TEAM_COLORS, theme

    def rgb(c):
        return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))

    r, g, b = rgb(theme("COL")["surface"])
    assert b > r and b > g
    r, g, b = rgb(theme("MIN")["surface"])
    assert g > r and g > b
    r, g, b = rgb(theme("CHI")["boards"])
    assert r > g and r > b
    r, g, b = rgb(theme("NJD")["surface"])
    assert r == g == b, "Devils black: a neutral page under the red band"
    pages = {theme(a)["boards"] for a in TEAM_COLORS}
    assert len(pages) >= 15 and theme(None)["boards"] not in {theme(a)["boards"] for a in ("CHI", "COL", "MIN")}


def test_dark_primaries_fall_back_to_a_visible_team_color():
    """Edmonton's navy disappears on navy boards; its orange is used instead."""
    from team_themes import TEAM_COLORS, theme
    assert theme("EDM")["accent"] == TEAM_COLORS["EDM"][1]
    assert theme("NJD")["accent"] == TEAM_COLORS["NJD"][0]


def test_unknown_team_gets_the_neutral_theme():
    from team_themes import theme
    assert theme("XXX") == theme(None)


def test_theme_css_defines_every_team_and_the_default():
    from team_themes import theme_css
    css = theme_css()
    assert css.count('[data-team="') == len(CURRENT)
    assert ":root{" in css and "--accent:" in css and "--accent-ink:" in css and "--accent-text:" in css
    assert '[data-team="NJD"]' in css
    for rule in css.splitlines():
        for var in ("--boards:", "--surface:", "--surface-2:", "--line:", "--ice:", "--muted:", "--link:", "--head-top:"):
            assert var in rule, (var, rule[:40])


def test_site_uses_the_themed_tokens():
    """Links and focus follow the team (--link); the browser bar color follows the page (theme-color)."""
    app_css = (REPO / "static" / "css" / "app.css").read_text(encoding="utf-8")
    tokens = (REPO / "static" / "css" / "tokens.css").read_text(encoding="utf-8")
    site_js = (REPO / "static" / "js" / "site.js").read_text(encoding="utf-8")
    assert "var(--blue-line-light)" not in app_css and "var(--link)" in app_css
    assert re.search(r"--focus-ring:\s*var\(--link\)", tokens)
    assert "var(--head-top)" in app_css
    assert "rgb(4 9 15" not in app_css, "modal backdrop follows the page color"
    assert 'meta[name="theme-color"]' in site_js


# ---- color blocking (D28): each team is several of its own colors in fixed places, not one hue ------------------

def test_every_look_uses_only_the_teams_own_colors():
    """Nothing invented: band, stripes, ground and accent all come from the club's published palette."""
    from team_themes import TEAM_LOOKS, TEAM_PALETTES
    assert set(TEAM_LOOKS) == set(TEAM_PALETTES) == CURRENT
    for abbrev, look in TEAM_LOOKS.items():
        for part in ("band", "stripe_1", "stripe_2", "ground", "accent"):
            assert look[part] in TEAM_PALETTES[abbrev], (abbrev, part, look[part])


def test_a_look_is_more_than_one_hue():
    """The complaint that started D28: one hue in light and dark shades is hard to tell apart."""
    from team_themes import TEAM_LOOKS
    for abbrev, look in TEAM_LOOKS.items():
        assert len({look["band"], look["stripe_1"], look["ground"]}) >= 2, abbrev
        assert look["stripe_1"] != look["band"], abbrev


def test_no_two_teams_look_alike():
    """Every pair differs clearly in at least one block (OKLab distance; ground counts triple since it is dark)."""
    from itertools import combinations
    from team_themes import TEAM_LOOKS, look_distance
    closest = min((look_distance(a, b), a, b) for a, b in combinations(sorted(TEAM_LOOKS), 2))
    assert closest[0] >= 0.15, closest


@pytest.mark.parametrize("a, b", [("DAL", "MIN"), ("NJD", "CAR"), ("NJD", "CHI"), ("BUF", "STL"), ("TBL", "TOR")])
def test_teams_that_share_brand_colors_still_look_different(a, b):
    from team_themes import look_distance
    assert look_distance(a, b) >= 0.25


@pytest.mark.parametrize("abbrev", sorted(CURRENT) + [None])
def test_the_nav_band_is_readable(abbrev):
    from team_themes import contrast, theme
    t = theme(abbrev)
    assert contrast(t["band_ink"], t["band"]) >= 4.5, "nav text on the band"
    assert contrast(t["band_muted"], t["band"]) >= 4.5, "inactive nav links on the band"
    assert contrast(t["band_mark"], t["band"]) >= 3.0, "wordmark accent and active underline on the band"


def test_theme_css_carries_the_blocks_and_the_nav_uses_them():
    from team_themes import theme_css
    for rule in theme_css().splitlines():
        for var in ("--band:", "--band-ink:", "--band-muted:", "--band-mark:", "--stripe-1:", "--stripe-2:"):
            assert var in rule, (var, rule[:40])
    app_css = (REPO / "static" / "css" / "app.css").read_text(encoding="utf-8")
    nav = re.search(r"\.site-nav \{[^}]*\}", app_css).group(0)
    assert "var(--band)" in nav and "var(--stripe-1)" in nav and "var(--stripe-2)" in nav
