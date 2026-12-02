"""
T0.2c: team records come from the NHL standings endpoint, never from estimates.

Offline: api_utils._http_get is replaced by a URL router serving a real
standings snapshot (tests_fixtures/standings_now.json, captured 2026-12-02)
and a small MoneyPuck teams CSV.
"""
import json
from pathlib import Path

import pytest
import requests

import api_utils

FIXTURE = json.loads((Path(__file__).parent / "tests_fixtures" / "standings_now.json").read_text(encoding="utf-8"))

TEAMS_CSV = (
    "team,name,situation,games_played,goalsFor,goalsAgainst,shotsOnGoalFor,shotsOnGoalAgainst,xGoalsFor,xGoalsAgainst\n"
    "NJD,New Jersey Devils,all,28,95,70,800,750,80.5,70.1\n"
    "NYR,New York Rangers,all,27,80,82,780,760,75.0,77.0\n"
)


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err


def router(standings_status=200):
    calls = []

    def get(url, params=None, timeout=None):
        calls.append(url)
        if "standings" in url:
            return FakeResponse(standings_status, payload=FIXTURE if standings_status == 200 else None)
        if "moneypuck.com" in url:
            return FakeResponse(text=TEAMS_CSV)
        raise AssertionError(f"unexpected URL {url}")

    get.calls = calls
    return get


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(api_utils.time, "sleep", lambda s: None)

    def make(standings_status=200):
        from moneypuck_service import MoneyPuckService
        from nhl_standings import StandingsService
        get = router(standings_status)
        monkeypatch.setattr(api_utils, "_http_get", get)
        return MoneyPuckService(standings=StandingsService()), get

    return make


def njd_row():
    return next(r for r in FIXTURE["standings"] if r["teamAbbrev"]["default"] == "NJD")


def test_team_stats_use_real_nhl_standings(service):
    svc, _ = service()
    r = njd_row()

    stats = svc.get_team_stats("New Jersey Devils")

    assert stats["record_source"] == "nhl_standings"
    assert (stats["wins"], stats["losses"], stats["ot_losses"]) == (r["wins"], r["losses"], r["otLosses"])
    assert stats["points"] == r["points"]
    assert stats["games_played"] == r["gamesPlayed"]
    assert stats["point_pct"] == pytest.approx(r["pointPctg"], abs=1e-3)
    assert stats["last_10"] == f'{r["l10Wins"]}-{r["l10Losses"]}-{r["l10OtLosses"]}'
    assert stats["streak"] == f'{r["streakCode"]}{r["streakCount"]}'
    assert stats["home_record"] == f'{r["homeWins"]}-{r["homeLosses"]}-{r["homeOtLosses"]}'
    assert stats["road_record"] == f'{r["roadWins"]}-{r["roadLosses"]}-{r["roadOtLosses"]}'
    # MoneyPuck analytics are still there
    assert stats["xGoalsFor"] == pytest.approx(80.5)


def test_team_stats_never_invent_records_when_standings_unavailable(service):
    svc, _ = service(standings_status=404)

    stats = svc.get_team_stats("New Jersey Devils")

    assert stats["record_source"] == "unavailable"
    for key in ("wins", "losses", "ot_losses", "points", "point_pct", "streak", "last_10", "home_record", "road_record"):
        assert stats[key] is None, f"{key} must be None, not an estimate"
    assert stats["xGoalsFor"] == pytest.approx(80.5)


def test_default_stats_do_not_claim_a_record(service):
    svc, _ = service()

    stats = svc.get_team_stats("Not A Real Team")

    assert stats["record_source"] == "unavailable"
    assert stats["wins"] is None and stats["last_10"] is None


def test_standings_fetched_once_within_ttl(service):
    svc, get = service()

    svc.get_team_stats("New Jersey Devils")
    svc.get_team_stats("New York Rangers")

    assert sum("standings" in u for u in get.calls) == 1


def test_prompt_says_unavailable_instead_of_none():
    import nhl_daily_predictions as app
    missing = {"team_name": "New Jersey Devils", "wins": None, "losses": None, "ot_losses": None, "points": None,
               "home_record": None, "road_record": None, "last_10": None, "streak": None,
               "goals_for": 95, "goals_against": 70}
    roster = {"top_forwards": [], "top_defense": [], "goalies": []}

    prompt = app.MatchupAnalyzer(None)._build_analysis_prompt(missing, dict(missing, team_name="New York Rangers"),
                                                             roster, roster, None)

    assert "None" not in prompt
    assert "unavailable" in prompt


def test_fallback_probabilities_work_without_a_record():
    import nhl_daily_predictions as app
    home = {"point_pct": None, "goal_diff": 10, "games_played": 28, "last_10": None}
    away = {"point_pct": None, "goal_diff": -5, "games_played": 27, "last_10": None}

    h, a = app.heuristic_probabilities(home, away)

    assert h + a == 100
    assert h > a  # better goal differential plus home ice
