"""Front-end rules from the web-interface-guidelines, good-css and dataviz skills, checked in the source
(the suite can't run a browser, so these pin the patterns the browser check confirmed)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
# comments stripped: they describe the rules and mention ":hover" or "transition" without being rules
CSS = {p.name: re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S)
       for p in (REPO / "static" / "css").glob("*.css")}
TEMPLATES = {p.name: p.read_text(encoding="utf-8") for p in (REPO / "templates").glob("*.html")}


def _strip_media_blocks(css, query):
    """Remove every `@media <query> { ... }` block (balanced braces) and return what's left."""
    out, i = [], 0
    while True:
        j = css.find(query, i)
        if j == -1:
            return "".join(out) + css[i:]
        out.append(css[i:j])
        k, depth = css.index("{", j), 0
        for k in range(k, len(css)):
            depth += css[k] == "{"
            depth -= css[k] == "}"
            if depth == 0:
                break
        i = k + 1


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "missing.json"))
    import nhl_daily_predictions as app
    return TestClient(app.app)


@pytest.mark.parametrize("name", sorted(CSS))
def test_no_outline_none_and_no_transition_all(name):
    assert not re.search(r"outline:\s*(none|0)\b", CSS[name]), name
    assert not re.search(r"transition:\s*all\b", CSS[name]), name


@pytest.mark.parametrize("name", sorted(CSS))
def test_hover_rules_only_where_hover_exists(name):
    rest = _strip_media_blocks(CSS[name], "@media (hover: hover) and (pointer: fine)")
    assert ":hover" not in rest, name


@pytest.mark.parametrize("name", sorted(CSS))
def test_movement_is_opt_in(name):
    """Transitions/animations that move things (transform, keyframes) sit inside prefers-reduced-motion: no-preference."""
    rest = _strip_media_blocks(CSS[name], "@media (prefers-reduced-motion: no-preference)")
    assert not re.search(r"transition:[^;]*\btransform\b", rest), name
    assert not re.search(r"\banimation:", rest), name


def test_sticky_nav_does_not_cover_focus_or_anchors():
    assert "scroll-padding-block-start" in CSS["app.css"]


def test_headings_balance_their_lines():
    assert re.search(r"h1, h2, h3[^{]*\{[^}]*text-wrap:\s*balance", CSS["app.css"])


def test_why_this_pick_is_a_native_dialog():
    """<dialog> + showModal() gives the focus trap, Escape and inert page for free."""
    assert re.search(r'<dialog\b[^>]*id="analysisModal"', TEMPLATES["index.html"])
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    assert "showModal()" in js
    assert "html:has(dialog:modal)" in CSS["app.css"]          # page scroll locked behind it


def test_date_input_has_name_and_no_autofill():
    assert re.search(r'<input type="date" id="gameDate" name="date" autocomplete="off"', TEMPLATES["index.html"])


def test_team_picker_name_includes_its_visible_label():
    """A wrapping <label> names the select; an aria-label would replace the visible 'Your team' (WCAG 2.5.3)."""
    select = re.search(r'<select id="teamPicker"[^>]*>', TEMPLATES["base.html"]).group(0)
    assert "aria-label" not in select


def test_no_two_slice_donut():
    """dataviz anti-pattern: a 2-slice pie is a stat tile; the home/away split already has tiles."""
    assert "homeAwayChart" not in TEMPLATES["analytics.html"]
    assert "doughnut" not in (REPO / "static" / "js" / "analytics.js").read_text(encoding="utf-8")


def test_team_bars_use_one_color():
    """dataviz: one series -> one color; coloring nominal bars per team burns the color channel."""
    assert "YunoPuck.themes[" not in (REPO / "static" / "js" / "analytics.js").read_text(encoding="utf-8")


def test_model_charts_have_a_table_view(client, monkeypatch, tmp_path):
    from tests.test_site_pages import SUMMARY, with_summary
    with_summary(monkeypatch, tmp_path, SUMMARY)
    html = client.get("/model").text
    assert len(re.findall(r'<table class="[^"]*\bchart-table\b', html)) == 2
    assert "Show the numbers" in html


@pytest.mark.parametrize("name", ["analytics.html", "model.html"])
def test_cdn_script_has_subresource_integrity(name):
    tag = re.search(r'<script src="https://cdn\.jsdelivr\.net/[^>]*>', TEMPLATES[name]).group(0)
    assert re.search(r'integrity="sha384-[A-Za-z0-9+/=]{64}"', tag) and 'crossorigin="anonymous"' in tag


def test_dates_and_numbers_follow_the_visitors_locale():
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    assert '"en-US"' not in js
