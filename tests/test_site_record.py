"""D27 site flow: Tonight · Record · How it works. The record (this season first, then every season, each next to
"always pick the home team") is computed on the server from the graded picks, so it is on the page at first load."""
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
BACKTEST = "Backtested: made later by the same model"


def row(day, home_prob, winner, *, picked=None, backtested=False, home="New Jersey Devils",
        away="Ottawa Senators", hs=3, as_=2):
    picked = picked or ("home" if home_prob >= 50 else "away")
    return dict(game_date=day, home_team=home, away_team=away, home_prob=home_prob, away_prob=100 - home_prob,
                predicted_winner=picked, actual_winner=winner, is_correct=(picked == winner),
                backtested=backtested, actual_home_score=hs, actual_away_score=as_)


# ---- the numbers -------------------------------------------------------------------------------------------------

def test_season_of_a_game_date():
    from site_record import season_of
    assert season_of("2025-10-07") == 20252026
    assert season_of("2026-04-16") == 20252026
    assert season_of("2026-06-20") == 20252026      # the final runs into June
    assert season_of("2026-09-29") == 20262027      # preseason and October open the next one


def test_record_per_season_with_the_home_team_baseline():
    from site_record import build_record
    rows = [row("2025-11-01", 60, "home", backtested=True), row("2025-11-02", 40, "home", backtested=True),
            row("2026-10-10", 70, "home"), row("2026-10-11", 30, "away"), row("2026-10-12", 55, "away")]
    rec = build_record(rows, today=date(2026, 12, 4))
    seasons = {s["season"]: s for s in rec["seasons"]}
    assert [s["season"] for s in rec["seasons"]] == [20262027, 20252026]          # newest first
    s26 = seasons[20262027]
    assert (s26["games"], s26["correct"]) == (3, 2)
    assert s26["accuracy"] == pytest.approx(2 / 3)
    assert s26["home_rate"] == pytest.approx(1 / 3)                               # home won 1 of 3
    assert s26["edge"] == pytest.approx(2 / 3 - 1 / 3)
    assert (seasons[20252026]["backtested"], seasons[20252026]["live"]) == (2, 0)
    assert (rec["overall"]["games"], rec["overall"]["correct"]) == (5, 3)


def test_headline_is_this_season_so_far_when_it_has_graded_games():
    from site_record import build_record
    rows = [row("2025-11-01", 60, "away"), row("2026-10-10", 70, "home")]
    rec = build_record(rows, today=date(2026, 12, 4))
    assert rec["headline"]["season"] == 20262027 and rec["headline"]["label"] == "2026-27 so far"
    assert rec["headline"]["accuracy"] == pytest.approx(1.0)


def test_headline_falls_back_to_every_graded_pick_before_the_season_has_results():
    from site_record import build_record
    rec = build_record([row("2025-11-01", 60, "home")], today=date(2026, 10, 1))
    assert rec["headline"]["season"] is None and rec["headline"]["label"] == "All graded picks"


def test_no_graded_picks_means_no_record():
    from site_record import build_record
    assert build_record([], today=date(2026, 12, 4)) is None


def test_months_calibration_teams_and_recent():
    from site_record import build_record
    rows = [row("2026-10-10", 52, "home"), row("2026-10-11", 58, "away"), row("2026-11-01", 75, "home"),
            row("2026-11-02", 25, "away", home="Boston Bruins", away="Toronto Maple Leafs")]
    rec = build_record(rows, today=date(2026, 12, 4), min_team_games=1)
    assert [(m["month"], m["games"], m["correct"]) for m in rec["months"]] == [("2026-10", 2, 1), ("2026-11", 2, 2)]
    bins = {b["label"]: b for b in rec["calibration"]}
    assert bins["50–55%"]["n"] == 1 and bins["70%+"]["n"] == 2 and bins["70%+"]["observed"] == 1.0
    assert bins["70%+"]["predicted"] == pytest.approx(0.75)                       # the favorite's chance, not home's
    teams = {t["team"]: t for t in rec["teams"]}
    assert teams["New Jersey Devils"]["games"] == 3 and teams["Toronto Maple Leafs"]["correct"] == 1
    latest = rec["recent"][0]
    assert latest["game_date"] == "2026-11-02" and latest["pick"] == "Toronto Maple Leafs"
    assert latest["pick_prob"] == pytest.approx(0.75) and latest["correct"] is True
    assert build_record(rows, today=date(2026, 12, 4))["teams"] == []            # under 5 games: too few to rank


# ---- the pages ---------------------------------------------------------------------------------------------------

@pytest.fixture
def app_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def client(tmp_path, monkeypatch, app_db):
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "missing.json"))
    import database
    import nhl_daily_predictions as app_module

    def override():
        s = app_db()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(app_module, "SessionLocal", app_db)
    app_module.app.dependency_overrides[database.get_db] = override
    yield TestClient(app_module.app)
    app_module.app.dependency_overrides.clear()


def _graded(app_db, day, home_prob, winner, note=""):
    import database
    s = app_db()
    picked = "home" if home_prob >= 50 else "away"
    s.add(database.Prediction(home_team="New Jersey Devils", away_team="Ottawa Senators", game_date=day,
                              home_prob=home_prob, away_prob=100 - home_prob, confidence=5, predicted_winner=picked,
                              actual_winner=winner, is_correct=(picked == winner), analysis_text=note,
                              actual_home_score=3, actual_away_score=2))
    s.commit()
    s.close()


def test_nav_is_games_record_how_it_works(client):
    """The first page was "Tonight" until the user renamed it "Games" (2026-12-04)."""
    html = client.get("/").text
    assert ">Tonight</a>" not in html
    for href, label in (("/", "Games"), ("/record", "Record"), ("/how-it-works", "How it works")):
        assert f'href="{href}"' in html and f">{label}</a>" in html
    assert ">Our Model<" not in html and ">Analytics<" not in html


@pytest.mark.parametrize("old, new", [("/model", "/how-it-works"), ("/analytics", "/record")])
def test_old_page_urls_redirect(client, old, new):
    """Links already out there (README, resume, shared links) keep working."""
    r = client.get(old, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == new


def test_tonight_shows_the_record_before_any_script_runs(client, app_db):
    today = date.today()
    this_season = today.year if today.month >= 9 else today.year - 1
    _graded(app_db, f"{this_season}-10-15", 70, "home")
    _graded(app_db, f"{this_season}-10-16", 70, "away")
    _graded(app_db, f"{this_season - 1}-11-01", 60, "home", note=BACKTEST)
    html = client.get("/").text
    label = f"{this_season}-{str(this_season + 1)[2:]}"
    assert 'class="record"' in html
    assert "50.0%" in html and f"{label} so far" in html                        # headline: this season
    assert "Picking the home team" in html
    assert f"{this_season - 1}-{str(this_season)[2:]}" in html and "100.0%" in html   # last season in the strip
    assert 'href="/record"' in html


def test_tonight_without_graded_picks_says_so(client):
    html = client.get("/").text
    assert 'class="record"' not in html and "No graded picks yet" in html


def test_record_page_has_the_season_table_and_the_chart_data(client, app_db):
    _graded(app_db, "2025-11-01", 60, "home", note=BACKTEST)
    _graded(app_db, "2026-10-15", 70, "away")
    html = client.get("/record").text
    assert "<h1>Record</h1>" in html
    assert 'class="data-table season-table"' in html and "2025-26" in html and "2026-27" in html
    assert 'id="recordData"' in html and '"months"' in html and '"calibration"' in html
    assert "Show the numbers" in html                                             # every chart has a table view


def test_how_it_works_has_no_sales_pitch(client):
    html = client.get("/how-it-works").text
    assert "<h1>How YunoPuck picks games</h1>" in html
    for pitch in ("Hiring?", "Engineer?", "Want to know more?", "Connect on LinkedIn"):
        assert pitch not in html
    assert "linkedin.com" in html                                                 # the footer keeps the contact link


# ---- picks on the cards ------------------------------------------------------------------------------------------

def _model_pick(app_db, game_id, day, home, away, p):
    import database
    s = app_db()
    s.add(database.ModelPrediction(game_id=game_id, game_date=day, home_team=home, away_team=away,
                                   home_win_prob=p, model_version="test", features="{}"))
    s.commit()
    s.close()


def test_picks_for_a_date_in_one_read_only_request(client, app_db):
    import database
    _model_pick(app_db, 2026020400, "2026-12-04", "New Jersey Devils", "New York Rangers", 0.58)
    picks = client.get("/api/picks/2026-12-04").json()["picks"]
    assert len(picks) == 1
    p = picks[0]
    assert (p["game_id"], p["home_abbrev"], p["away_abbrev"], p["home_prob"], p["away_prob"]) == \
        (2026020400, "NJD", "NYR", 58, 42)
    assert p["analysis"]
    s = app_db()
    assert s.query(database.Prediction).count() == 0                              # reading never writes a pick
    s.close()


def test_a_started_game_still_shows_its_pick(client, app_db, monkeypatch):
    """/api/analyze answers 423 once a game starts; the card must still show the locked pick."""
    import nhl_daily_predictions as app_module
    _model_pick(app_db, 2026020401, "2026-12-04", "Boston Bruins", "Toronto Maple Leafs", 0.45)

    async def locked():
        return [{"home_team": "Boston Bruins", "away_team": "Toronto Maple Leafs", "is_locked": True}]

    monkeypatch.setattr(app_module.live_score_service, "check_prediction_locks", locked)
    picks = client.get("/api/picks/2026-12-04").json()["picks"]
    assert picks and picks[0]["away_prob"] == 55


def test_past_dates_fall_back_to_graded_picks(client, app_db):
    """Backtested picks live only in the predictions table; the date picker can go back to them."""
    _graded(app_db, "2026-11-01", 64, "home", note=BACKTEST)
    p = client.get("/api/picks/2026-11-01").json()["picks"][0]
    assert (p["home_abbrev"], p["home_prob"], p["result"]["correct"]) == ("NJD", 64, True)


def test_cards_render_picks_without_a_button_per_game():
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    assert "/api/picks/" in js
    assert "data-game=" not in js and "/api/analyze" not in js


def test_tiny_months_are_flagged_so_the_chart_can_leave_them_out():
    """December 2026 had 11 graded games on the first look and charted as an 82% month: luck, drawn as skill."""
    from site_record import MIN_MONTH_GAMES, build_record
    rows = [row(f"2026-11-{d:02d}", 60, "home") for d in range(1, 31)] + [row("2026-12-01", 60, "home")]
    months = {m["month"]: m for m in build_record(rows, today=date(2026, 12, 4))["months"]}
    assert MIN_MONTH_GAMES == 30
    assert months["2026-11"]["small"] is False and months["2026-12"]["small"] is True
    js = (REPO / "static" / "js" / "record.js").read_text(encoding="utf-8")
    assert "!m.small" in js


def test_a_started_game_without_a_pick_never_promises_one():
    """Live site, 2026-12-03: final games said "The pick posts at noon ET" because only the date was checked."""
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    block = js[js.index("function pickBlock"):js.index("function", js.index("function pickBlock") + 10)]
    assert "game_state" in block and "noon ET" in block
