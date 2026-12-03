"""Site revamp: each visitor picks a team and the UI takes that team's colors, without breaking contrast.

WCAG 2.1: text needs 4.5:1; meaningful non-text UI (button fills, bars) needs 3:1 against what's behind it."""
import re

import pytest

from teams import HISTORICAL, TEAMS

CURRENT = set(TEAMS) - HISTORICAL      # the 32 teams a visitor can pick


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
    from team_themes import BOARDS, SURFACE, contrast, theme
    t = theme(abbrev)
    assert contrast(t["accent"], BOARDS) >= 3.0, "button fill must stand out from the page"
    assert contrast(t["accent_ink"], t["accent"]) >= 4.5, "button label must be readable on its fill"
    assert contrast(t["accent_text"], BOARDS) >= 4.5 and contrast(t["accent_text"], SURFACE) >= 4.5
    assert contrast(t["bar"], SURFACE) >= 3.0, "probability bar segment must be visible on a card"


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
