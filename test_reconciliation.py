"""
T0.2g: one team identity everywhere, so finished games reconcile with stored predictions.

The score feed only carries short names ("Devils") and abbreviations ("NJD");
predictions are stored under canonical full names. These tests store a
prediction the way /api/analyze does, then run the result scraper and the
lock check against a real day of scores (tests_fixtures/score_2026-12-01.json)
on a throwaway SQLite database.
"""
import asyncio
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api_utils
import database

ROOT = Path(__file__).parent
SCORES = json.loads((ROOT / "tests_fixtures" / "score_2026-12-01.json").read_text(encoding="utf-8"))
DATE = "2026-12-01"


def njd_game():
    return next(g for g in SCORES["games"] if g["homeTeam"]["abbrev"] == "NJD")


def utah_scores():
    """Same day, with the Devils' opponent swapped for Utah (feed name 'Mammoth')."""
    data = copy.deepcopy(SCORES)
    g = next(g for g in data["games"] if g["homeTeam"]["abbrev"] == "NJD")
    g["awayTeam"].update({"abbrev": "UTA", "name": {"default": "Mammoth"}})
    return data


class FakeResponse:
    def __init__(self, payload):
        self.status_code, self._payload = 200, payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    database.Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, "SessionLocal", Session)

    import game_result_scraper

    def get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(game_result_scraper, "get_db", get_db)
    session = Session()
    yield session
    session.close()
    engine.dispose()


def serve(monkeypatch, payload):
    monkeypatch.setattr(api_utils, "_http_get", lambda url, params=None, timeout=None: FakeResponse(payload))

    async def get_json(url, timeout=None):
        return payload

    monkeypatch.setattr(api_utils, "_async_http_get_json", get_json)


RESULT = {"home_prob": 62, "away_prob": 38, "confidence": 7, "analysis": "test"}


# ---------- team registry ----------

@pytest.mark.parametrize("name, abbrev", [
    ("Devils", "NJD"), ("New Jersey Devils", "NJD"), ("NJD", "NJD"), ("new jersey devils", "NJD"),
    ("Utah Mammoth", "UTA"), ("Mammoth", "UTA"), ("Utah Hockey Club", "UTA"), ("UTA", "UTA"),
    ("Montréal Canadiens", "MTL"), ("Golden Knights", "VGK"), ("Arizona Coyotes", "ARI"),
    ("PHX", "PHX"), ("Phoenix Coyotes", "PHX"), ("ATL", "ATL"), ("Atlanta Thrashers", "ATL"), ("Thrashers", "ATL"),
    ("Coyotes", "ARI"), ("Jets", "WPG"),
])
def test_team_abbrev_resolves_aliases(name, abbrev):
    import teams
    assert teams.team_abbrev(name) == abbrev


def test_registry_covers_every_team_in_the_feed():
    import teams
    for g in SCORES["games"]:
        for side in ("homeTeam", "awayTeam"):
            assert teams.team_abbrev(g[side]["name"]["default"]) == g[side]["abbrev"]


def test_utah_canonical_name_is_current():
    import teams
    for alias in ("Mammoth", "Utah Hockey Club", "UTA"):
        assert teams.canonical_name(alias) == "Utah Mammoth"


@pytest.mark.parametrize("value", ["2026-12-01", "2026-12-01T00:00:00Z", datetime(2026, 12, 1, 19, 0)])
def test_game_date_is_always_yyyy_mm_dd(value):
    import teams
    assert teams.game_date_str(value) == "2026-12-01"


# ---------- MoneyPuck lookups use the same registry ----------

def _moneypuck(monkeypatch, csv_rows):
    import api_utils as au
    from moneypuck_service import MoneyPuckService
    from nhl_standings import StandingsService
    csv = "team,name,situation,games_played,goalsFor,goalsAgainst\n" + "".join(r + "\n" for r in csv_rows)

    class Resp(FakeResponse):
        text = csv

    def get(url, params=None, timeout=None):
        if "standings" in url:
            raise au.requests.ConnectionError("offline")
        return Resp(None)

    monkeypatch.setattr(au.time, "sleep", lambda s: None)
    monkeypatch.setattr(au, "_http_get", get)
    return MoneyPuckService(standings=StandingsService())


@pytest.mark.parametrize("name", ["Mammoth", "Utah Mammoth", "Utah Hockey Club", "UTA"])
def test_moneypuck_stats_resolve_utah_aliases(monkeypatch, name):
    svc = _moneypuck(monkeypatch, ["UTA,Utah Mammoth,all,28,90,85"])

    stats = svc.get_team_stats(name)

    assert stats["abbrev"] == "UTA" and stats["goals_for"] == 90


def test_moneypuck_falls_back_to_arizona_history_for_utah(monkeypatch):
    svc = _moneypuck(monkeypatch, ["ARI,Arizona Coyotes,all,82,240,260"])

    stats = svc.get_team_stats("Utah Mammoth")

    assert stats["abbrev"] == "ARI" and stats["goals_for"] == 240


def test_moneypuck_short_name_resolves(monkeypatch):
    svc = _moneypuck(monkeypatch, ["NJD,New Jersey Devils,all,28,95,70"])

    assert svc.get_team_stats("Devils")["abbrev"] == "NJD"


# ---------- end to end: store -> scrape -> reconcile ----------

def test_scraper_reconciles_a_prediction_stored_from_short_names(db, monkeypatch):
    import nhl_daily_predictions as app
    from game_result_scraper import NHLResultScraper
    serve(monkeypatch, SCORES)
    app.store_prediction(db, app.normalize_team_name("Devils"), app.normalize_team_name("Sharks"), DATE, RESULT)

    scraper = NHLResultScraper()
    stats = scraper.update_predictions_with_results(scraper.get_completed_games(DATE))

    assert stats["updated"] == 1
    pred = db.query(database.Prediction).one()
    db.refresh(pred)
    g = njd_game()
    assert pred.game_date == DATE
    assert (pred.actual_home_score, pred.actual_away_score) == (g["homeTeam"]["score"], g["awayTeam"]["score"])
    expected_winner = "home" if g["homeTeam"]["score"] > g["awayTeam"]["score"] else "away"
    assert pred.is_correct == (expected_winner == "home")


@pytest.mark.parametrize("requested", ["Mammoth", "Utah Hockey Club", "Utah Mammoth"])
def test_scraper_reconciles_utah_whatever_name_was_used(db, monkeypatch, requested):
    import nhl_daily_predictions as app
    from game_result_scraper import NHLResultScraper
    serve(monkeypatch, utah_scores())
    app.store_prediction(db, app.normalize_team_name("Devils"), app.normalize_team_name(requested), DATE, RESULT)

    scraper = NHLResultScraper()
    stats = scraper.update_predictions_with_results(scraper.get_completed_games(DATE))

    assert stats["updated"] == 1
    assert db.query(database.Prediction).one().away_team == "Utah Mammoth"


def test_storing_twice_updates_instead_of_duplicating(db):
    import nhl_daily_predictions as app
    app.store_prediction(db, "New Jersey Devils", "San Jose Sharks", DATE, RESULT)
    app.store_prediction(db, "New Jersey Devils", "San Jose Sharks", "2026-12-01T00:00:00Z", dict(RESULT, home_prob=55, away_prob=45))

    preds = db.query(database.Prediction).all()
    assert len(preds) == 1 and preds[0].home_prob == 55


def test_lock_check_finds_the_stored_prediction(db, monkeypatch):
    import nhl_daily_predictions as app
    from live_scores import LiveScoreService
    serve(monkeypatch, SCORES)
    monkeypatch.setattr("live_scores.datetime", _FrozenDatetime)
    app.store_prediction(db, "New Jersey Devils", "San Jose Sharks", DATE, RESULT)

    locks = asyncio.run(LiveScoreService().check_prediction_locks())

    lock = next(entry for entry in locks if entry["home_team"] == "New Jersey Devils")
    assert lock["away_team"] == "San Jose Sharks"
    assert lock["predictions_count"] == 1
    assert lock["is_locked"] is True  # the game is final


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 1, 23, 0, tzinfo=tz)
