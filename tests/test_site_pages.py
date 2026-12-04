"""Site revamp: Jinja2 pages with the hockey theme, team logos instead of emoji, and the 'Our Model' page."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
# The emoji the old pages used for teams and icons (🏒 😈 🗽 ⚔ 📊 🔥 …): none may come back.
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐]")

SUMMARY = {
    "generated_at": "2026-12-03T12:00:00+00:00",
    "data": {"games": 24880, "seasons": 21, "shot_attempts": 1696129, "first_season": 20052006, "last_season": 20262027},
    "quality": [{"check": f"c{i}", "status": "pass"} for i in range(6)],
    "xg": {"log_loss": 0.2181, "baseline_log_loss": 0.249, "improvement_pct": 12.4, "auc": 0.766, "brier": 0.059,
           "goals_total": 7578, "xg_total": 7903.6, "n_train": 338714, "n_test": 111099, "test_season": 20252026,
           "train_seasons": [20222023, 20232024, 20242025], "model_type": "xgb_d3_lr0.05_n600",
           "calibration": [{"n": 10, "predicted": 0.05, "observed": 0.04}]},
    "winprob": {"accuracy": 0.535, "baseline_heuristic_accuracy": 0.529, "always_home_accuracy": 0.522,
                "log_loss": 0.687, "baseline_home_log_loss": 0.693, "brier": 0.247, "auc": 0.564, "n_test": 1312,
                "n_train": 18202, "test_season": 20252026, "model_type": "logistic",
                "coefficients": {"elo_diff": 0.33, "diff_xg_against": -0.14},
                "calibration": [{"n": 131, "predicted": 0.44, "observed": 0.59}]},
    "forward_test": {"predicted": 16, "graded": 0, "correct": 0, "accuracy": None, "first_date": "2026-12-03",
                     "recent": [{"game_date": "2026-12-04", "away_team": "NYR", "home_team": "NJD",
                                 "home_win_prob": 0.58, "result": None}]},
}


@pytest.fixture
def app_db(tmp_path):
    """An empty app database per test, so /model never reads whatever the local skateiq.db holds."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def client(tmp_path, monkeypatch, app_db):
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "missing.json"))
    monkeypatch.delenv("YUNOPUCK_DEV_PAGES", raising=False)
    import database
    import nhl_daily_predictions as app

    def db():
        s = app_db()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = db
    yield TestClient(app.app)
    app.app.dependency_overrides.pop(database.get_db, None)


def with_summary(monkeypatch, tmp_path, summary):
    path = tmp_path / "model_summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(path))


@pytest.mark.parametrize("path", ["/", "/record", "/how-it-works"])
def test_every_page_renders_with_the_shared_shell(client, path):
    r = client.get(path)
    assert r.status_code == 200
    html = r.text
    assert "<title>YunoPuck" in html
    assert 'href="/static/css/tokens.css?v=' in html and 'id="teamPicker"' in html   # versioned: see the asset test
    assert ':root[data-team="NJD"]' in html                     # team themes are inlined
    assert "not affiliated with or endorsed by the NHL" in html  # logo disclaimer (decision Q3)
    assert "MoneyPuck.com" in html                               # credit required by MoneyPuck's terms
    assert not EMOJI.search(html)


def test_the_active_page_is_marked_in_the_nav(client):
    assert re.search(r'href="/how-it-works"\s+aria-current="page"', client.get("/how-it-works").text)
    assert re.search(r'href="/record"\s+aria-current="page"', client.get("/record").text)
    assert re.search(r'href="/"\s+aria-current="page"', client.get("/").text)


def test_static_assets_are_served(client):
    for path in ("/static/css/tokens.css", "/static/css/app.css", "/static/js/site.js", "/static/js/index.js",
                 "/static/img/rink-lines.svg"):
        assert client.get(path).status_code == 200, path


def test_chart_library_is_pinned(client, app_db):
    import database
    with app_db() as s:                                          # /record draws charts only once a pick is graded
        s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators", game_date="2026-11-01",
                                  home_prob=60, away_prob=40, confidence=3, predicted_winner="home",
                                  actual_winner="home", is_correct=True))
        s.commit()
    for path in ("/record", "/how-it-works"):
        srcs = re.findall(r'src="(https://cdn\.jsdelivr\.net/[^"]+)"', client.get(path).text)
        assert srcs and all("chart.js@4.4.1/" in s for s in srcs), srcs


def test_no_emoji_or_emoji_map_left_in_the_site_source():
    files = list((REPO / "templates").glob("*.html")) + list((REPO / "static").rglob("*.js")) + \
        list((REPO / "static").rglob("*.css"))
    assert files
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert not EMOJI.search(text), f
        assert "teamEmojis" not in text and "getTeamEmoji" not in text, f


def test_model_page_shows_the_pipelines_numbers(client, monkeypatch, tmp_path):
    with_summary(monkeypatch, tmp_path, SUMMARY)
    html = client.get("/how-it-works").text
    assert "24,880" in html and "1,696,129" in html
    assert "12.4%" in html                                       # xG vs baseline
    assert "53.5%" in html and "52.2%" in html and "52.9%" in html   # win model next to both baselines
    assert "2025-26" in html                                     # test season, written the way people read it
    assert "first results after tonight" in html                 # nothing graded yet: no record claimed
    assert "Connect on LinkedIn" not in html and "Hiring?" not in html   # D27: no sales pitch on the explainer


def test_model_page_shows_the_live_record_once_games_are_graded(client, monkeypatch, tmp_path):
    graded = json.loads(json.dumps(SUMMARY))
    graded["forward_test"].update(graded=10, correct=6, accuracy=0.6)
    with_summary(monkeypatch, tmp_path, graded)
    html = client.get("/how-it-works").text
    assert "6/10" in html and "Live record" in html


def test_model_page_without_a_summary_says_so(client):
    r = client.get("/how-it-works")
    assert r.status_code == 200 and "aren’t published yet" in r.text


def test_dev_test_page_is_off_the_public_site(client, monkeypatch):
    assert client.get("/live-scores-test").status_code == 404
    monkeypatch.setenv("YUNOPUCK_DEV_PAGES", "1")
    assert client.get("/live-scores-test").status_code == 200


def test_accuracy_api_keeps_the_shape_the_predictions_page_reads(client, tmp_path):
    """The public accuracy API keeps its shape (a mismatch once left every tile blank with a TypeError). Since D27
    the Tonight page renders its record on the server, so index.js no longer reads it."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import database
    import nhl_daily_predictions as app

    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = db
    try:
        data = client.get("/api/accuracy").json()
    finally:
        app.app.dependency_overrides.pop(database.get_db, None)
    assert data["success"] is True
    assert {"total_predictions", "correct_predictions", "accuracy_percentage"} <= set(data["overall"])
    assert "total" in data["time_based"]["last_7_days"]


def test_home_away_accuracy_is_null_until_a_prediction_is_graded(client, app_db):
    """0 % reads as "always wrong"; with no graded predictions the API says null and the page shows a dash."""
    import database

    empty = client.get("/api/analytics/home-away").json()
    assert empty["home_predictions"] == {"accuracy": None, "total": 0, "correct": 0}
    assert empty["away_predictions"]["accuracy"] is None

    s = app_db()
    s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators", game_date="2026-12-02",
                              home_prob=60, away_prob=40, confidence=4, predicted_winner="home",
                              actual_winner="home", is_correct=True))
    s.commit()
    s.close()
    graded = client.get("/api/analytics/home-away").json()
    assert graded["home_predictions"] == {"accuracy": 100.0, "total": 1, "correct": 1}
    assert graded["away_predictions"]["accuracy"] is None

    js = (REPO / "static" / "js" / "record.js").read_text(encoding="utf-8")
    assert "accuracy}%" not in js, "record.js prints the raw accuracy with a % sign; null would show 'null%'"


@pytest.mark.parametrize("path", ["/", "/record"])
def test_pages_with_accuracy_numbers_say_which_picks_are_backtested(client, app_db, path):
    """Backtested picks count in the tiles and charts, so the page says they were made after the fact."""
    import database
    from yunopuck.pipeline import BACKTEST_NOTE
    assert "backtested" not in client.get(path).text.lower()           # nothing backtested: no note

    s = app_db()
    for day, note in (("2025-10-08", BACKTEST_NOTE), ("2026-12-02", BACKTEST_NOTE), ("2026-12-03", "")):
        s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators", game_date=day,
                                  home_prob=60, away_prob=40, confidence=3, predicted_winner="home",
                                  actual_winner="home", is_correct=True, analysis_text=note))
    s.commit()
    s.close()
    html = client.get(path).text
    assert 'class="backtest-note"' in html
    assert "through Dec 2, 2026 are backtested" in html and "before each game" in html


def test_model_page_reads_the_served_table_first(client, app_db):
    """T4.5: in production the summary comes from the app database (the image has no warehouse/ folder)."""
    import database
    with app_db() as s:
        s.add(database.ModelSummary(id=1, payload=json.dumps(SUMMARY), generated_at=SUMMARY["generated_at"]))
        s.commit()
    html = client.get("/how-it-works").text                     # the JSON file is missing in this fixture
    assert "24,880" in html and "aren’t published yet" not in html


def test_recent_windows_count_games_by_their_date_not_when_the_row_was_written(app_db):
    """Backtested picks are all written on the day of the backfill. "This week" on the predictions page showed every
    graded game ever (1758 of 1758) because the 7- and 30-day windows filtered on created_at."""
    from datetime import date, timedelta
    import database

    s = app_db()
    for days_ago in (2, 20, 300):                                   # one game this week, one this month, one older
        s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators",
                                  game_date=(date.today() - timedelta(days=days_ago)).isoformat(),
                                  home_prob=60, away_prob=40, confidence=4, predicted_winner="home",
                                  actual_winner="home", is_correct=True))
    s.commit()
    database.update_accuracy_stats(s)
    stats = s.query(database.AccuracyStats).first()
    assert (stats.total_predictions, stats.last_7_days_total, stats.last_30_days_total) == (3, 1, 2)
    s.close()


@pytest.mark.parametrize("path", ["/", "/how-it-works", "/record"])
def test_our_css_and_js_urls_change_when_the_file_changes(client, path):
    """Static files have no cache headers, so a returning visitor's browser kept yesterday's CSS and JS after a
    deploy (seen on /analytics). Every local asset URL carries a hash of the file's content."""
    import hashlib
    import re as _re
    html = client.get(path).text
    urls = _re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
    assert urls
    for url in urls:
        rel, _, version = url.partition("?v=")
        expected = hashlib.sha256((REPO / rel.lstrip("/")).read_bytes()).hexdigest()[:10]
        assert version == expected, url


def test_copy_fixes_from_the_site_review():
    """Confidence heading in title case; the trust line has no pipeline or alert talk and no typed-in count."""
    record = (REPO / "templates" / "record.html").read_text(encoding="utf-8")
    how = (REPO / "templates" / "how.html").read_text(encoding="utf-8")
    assert "When the model is surer" not in record and "Performance by Confidence Level" in record
    assert "37" not in how, "check counts come from the pipeline summary, not typed in"
    assert "Data validated through {{ checks.total }} automated checks daily." in how
    assert "pipeline stops and alerts" not in how


def test_footer_says_educational_use_only_and_has_no_code_link(client):
    html = client.get("/").text
    footer = html[html.index('<footer class="site-footer">'):]
    assert "github.com" not in footer and "Code on GitHub" not in footer
    assert "educational purposes only" in footer and "not for gambling" in footer.lower()


def test_by_team_chart_scrolls_inside_its_card():
    """A tall team chart stretched the row and left the By Month card mostly empty; it scrolls in a box instead."""
    record = (REPO / "templates" / "record.html").read_text(encoding="utf-8")
    css = (REPO / "static" / "css" / "record.css").read_text(encoding="utf-8")
    assert re.search(r'class="chart-scroll"[^>]*tabindex="0"', record)
    assert re.search(r"\.chart-scroll\s*\{[^}]*max-block-size:\s*300px[^}]*overflow-y:\s*auto", css)


def test_trade_block_is_a_work_in_progress_notice_by_default(client, monkeypatch):
    """The user's call: until contract data exists, the live Trade Block page says it's in progress and explains it."""
    monkeypatch.delenv("YUNOPUCK_TRADE_BLOCK", raising=False)
    r = client.get("/trade-block?team=EDM")
    assert r.status_code == 200
    html = r.text
    assert "Work in progress" in html
    for promise in ("lines", "goalies", "cap", "free agent", "upgrade"):
        assert promise in html.lower(), promise
    assert 'class="tb-' not in html                                  # none of the unfinished page's markup
    assert 'href="/trade-block"' in html                             # still in the nav


def test_games_page_says_picks_can_change_until_puck_drop(client):
    html = client.get("/").text
    assert "<title>YunoPuck · NHL Games and Picks</title>" in html
    assert "Picks and percentages are subject to change until puck drop." in html
