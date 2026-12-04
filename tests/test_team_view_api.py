"""Team view endpoints (/api/teams/{abbrev}/next-game and /season), venue on /api/games, and the Tonight markup."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tm_data import schedule

REPO = Path(__file__).resolve().parents[1]
SCORES = json.loads((REPO / "tests_fixtures" / "score_2026-12-01.json").read_text(encoding="utf-8"))


@pytest.fixture
def app_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def app(app_db):
    import database
    import nhl_daily_predictions as mod

    def db():
        s = app_db()
        try:
            yield s
        finally:
            s.close()

    mod.app.dependency_overrides[database.get_db] = db
    mod.schedule_cache.clear()
    yield mod
    mod.app.dependency_overrides.pop(database.get_db, None)
    mod.schedule_cache.clear()


@pytest.fixture
def client(app):
    return TestClient(app.app)


@pytest.fixture
def nhl(app, monkeypatch):
    """Replace the app's HTTP fetch: club schedules for any team, score feeds for any date. Records every URL."""
    urls = []

    def fake(url, params=None, timeout=None):
        urls.append(url)
        if "/club-schedule-season/" in url:
            return schedule()
        return SCORES

    monkeypatch.setattr(app, "fetch_json", fake)
    return urls


# ---- next game --------------------------------------------------------------------------------------------------

def test_next_game_after_a_date(client, nhl):
    r = client.get("/api/teams/NJD/next-game?after=2026-12-03")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["next_game"]["date"] == "2026-12-06" and data["next_game"]["opponent_name"] == "Tampa Bay Lightning"
    assert data["next_game"]["home_away"] == "away" and data["next_game"]["venue"] == "Amalie Arena"
    assert nhl == ["https://api-web.nhle.com/v1/club-schedule-season/NJD/now"]


def test_next_game_skips_preseason(client, nhl):
    assert client.get("/api/teams/njd/next-game?after=2026-10-01").json()["next_game"]["date"] == "2026-12-03"
    assert client.get("/api/teams/NJD/next-game?after=2026-12-04").json()["next_game"]["date"] == "2026-12-06"


def test_no_remaining_games_is_null_not_an_error(client, nhl):
    r = client.get("/api/teams/NJD/next-game?after=2027-05-01")
    assert r.status_code == 200 and r.json()["next_game"] is None


def test_bad_team_or_date_is_a_400(client, nhl):
    assert client.get("/api/teams/ZZZ/next-game?after=2026-12-03").status_code == 400
    assert client.get("/api/teams/ARI/next-game?after=2026-12-03").status_code == 400     # historical code
    assert client.get("/api/teams/NJD/next-game?after=12-03-2026").status_code == 400
    assert client.get("/api/teams/NJD/next-game?after=2026-13-45").status_code == 400
    assert nhl == []                                                                      # nothing fetched for bad input


def test_next_game_uses_the_cache(client, nhl):
    client.get("/api/teams/NJD/next-game?after=2026-12-03")
    client.get("/api/teams/NJD/next-game?after=2026-12-07")
    assert len(nhl) == 1                                                                  # second call: no fetch
    client.get("/api/teams/NYR/next-game?after=2026-12-03")
    assert len(nhl) == 2                                                                  # other team: its own entry


def test_nhl_failure_is_a_502_and_is_not_cached(client, app, monkeypatch):
    calls = []

    def boom(url, params=None, timeout=None):
        calls.append(url)
        raise RuntimeError("down")

    monkeypatch.setattr(app, "fetch_json", boom)
    r = client.get("/api/teams/NJD/next-game?after=2026-12-03")
    assert r.status_code == 502 and "schedule" in r.json()["detail"]
    client.get("/api/teams/NJD/next-game?after=2026-12-03")
    assert len(calls) == 2


# ---- venue on /api/games ----------------------------------------------------------------------------------------

def test_games_include_the_venue(client, app, monkeypatch):
    """The NHL score feed names the arena as ``venue.default``."""
    feed = {"games": [dict(g, venue={"default": f"Arena {i}"}) for i, g in enumerate(SCORES["games"])]}
    monkeypatch.setattr(app, "fetch_json", lambda url, params=None, timeout=None: feed)
    games = client.get("/api/games/2026-12-01").json()["games"]
    assert games and [g["venue"] for g in games] == [f"Arena {i}" for i in range(len(games))]


def test_a_game_without_a_venue_gets_an_empty_string(client, app, monkeypatch):
    feed = {"games": [{k: v for k, v in SCORES["games"][0].items() if k != "venue"}]}
    monkeypatch.setattr(app, "fetch_json", lambda url, params=None, timeout=None: feed)
    assert client.get("/api/games/2026-12-01").json()["games"][0]["venue"] == ""


# ---- season analytics --------------------------------------------------------------------------------------------

def seed(app_db, with_stats=True):
    import database
    from test_team_view_logic import player
    rows = [player(i, f"Skater {i}", "NJD", "F" if i % 2 else "D", 30, 20.0 - i, xg=i / 10) for i in range(1, 12)]
    rows += [player(50, "Small Sample", "NJD", "F", 3, 99.0), player(51, "Other Team", "NYR", "F", 30, 50.0),
             player(60, "Gus", "NJD", "G", 30, None, save_pct=0.915, gsax=8.0, gsax_per60=0.27)]
    cols = [c.name for c in database.TradeBlockPlayer.__table__.columns]
    with app_db() as s:
        for p in rows:
            s.add(database.TradeBlockPlayer(**{k: p.get(k) for k in cols}))
        if with_stats:
            s.add(database.TeamSeasonStats(team="NJD", season=20262027, games_played=30, wins=20, losses=8, ot_losses=2,
                                           points=42, goals_for=100, goals_against=80, goals_for_per_game=3.33,
                                           goals_against_per_game=2.67, xgf_pct_5v5=0.6, cf_pct_5v5=0.6,
                                           power_play_pct=0.25, penalty_kill_pct=0.8))
        s.commit()


def test_season_endpoint_returns_skaters_goalies_and_stats(client, app_db):
    seed(app_db)
    d = client.get("/api/teams/njd/season").json()
    assert d["success"] and d["team"] == "NJD" and d["team_name"] == "New Jersey Devils" and d["season"] == 20262027
    assert [s["name"] for s in d["skaters"]] == [f"Skater {i}" for i in range(1, 9)]       # sorted by Game Score
    top = d["skaters"][0]
    assert {"xg_diff_per60", "game_score", "game_score_per_game"} <= set(top)             # both metrics
    assert d["min_games"] == 8
    assert d["goalies"][0]["name"] == "Gus" and d["goalies"][0]["save_pct"] == 0.915 and d["goalies"][0]["gsax"] == 8.0
    assert d["stats"]["wins"] == 20 and d["stats"]["xgf_pct_5v5"] == 0.6 and d["stats"]["penalty_kill_pct"] == 0.8
    assert "MoneyPuck" in d["sources"]["team_xg"] and "NHL" in d["sources"]["team_record"]


def test_season_stats_are_null_when_missing_and_an_empty_database_is_fine(client, app_db):
    seed(app_db, with_stats=False)
    d = client.get("/api/teams/NJD/season").json()
    assert d["stats"] is None and d["skaters"]
    empty = client.get("/api/teams/NYR/season").json()
    assert empty["stats"] is None and [s["name"] for s in empty["skaters"]] == ["Other Team"]


def test_season_endpoint_rejects_unknown_teams(client):
    assert client.get("/api/teams/XXX/season").status_code == 400


def test_season_endpoint_survives_unmigrated_tables(client, app_db):
    from sqlalchemy import text
    with app_db() as s:
        s.execute(text("drop table team_season_stats"))
        s.commit()
    d = client.get("/api/teams/NJD/season").json()
    assert d["success"] and d["stats"] is None


# ---- Tonight markup and script ------------------------------------------------------------------------------------

def test_tonight_has_the_team_sections_in_order(client):
    html = client.get("/").text
    status, grid, analytics = (html.index(f'id="{i}"') for i in ("teamStatus", "gamesGrid", "teamAnalytics"))
    assert status < html.index('id="dateHeader"') < grid < analytics
    for i in ("teamStatus", "teamAnalytics"):
        assert re.search(rf'<section[^>]*id="{i}"[^>]*\bhidden\b', html)          # hidden until a team is picked
    assert 'href="/static/css/team.css?v=' in html


def test_index_js_has_the_status_wording_and_team_events():
    js = (REPO / "static" / "js" / "index.js").read_text(encoding="utf-8")
    assert '"No " + name + " game today."' in js and '" game on " + date + "."' in js
    assert "Next game: " in js and "/next-game?after=" in js and "/season" in js
    assert "yunopuck:team" in js and "formatGameTime(g.time)" in js
    for heading in ("Most Impactful Players", "Goaltending", "Team Stats", "Season Analytics"):
        assert heading in js or heading in (REPO / "templates" / "index.html").read_text(encoding="utf-8")
    for label in ("On-ice xG +/- per 60", "Game Score (MoneyPuck)"):
        assert label in js
    assert js.count("esc(") > 20                                                # text goes through escapeHtml
