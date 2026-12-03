"""
T0.2f: rosters come from the NHL club-stats endpoint, ranked by real numbers,
and the app never hands placeholder player names to the preview prompt.

Offline: api_utils._http_get serves a real club-stats snapshot
(tests_fixtures/club_stats_njd.json, captured 2026-12-02).
"""
import json
from pathlib import Path

import pytest
import requests

import api_utils

ROOT = Path(__file__).parent
CLUB = json.loads((ROOT / "tests_fixtures" / "club_stats_njd.json").read_text(encoding="utf-8"))


def name(p):
    return f'{p["firstName"]["default"]} {p["lastName"]["default"]}'


def expected(position_codes, n):
    players = [p for p in CLUB["skaters"] if p["positionCode"] in position_codes]
    return [name(p) for p in sorted(players, key=lambda p: -p["points"])[:n]]


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err


@pytest.fixture
def fetcher(monkeypatch):
    monkeypatch.setattr(api_utils.time, "sleep", lambda s: None)

    def make(status=200):
        import nhl_daily_predictions as app
        from nhl_rosters import RosterService
        calls = []

        def get(url, params=None, timeout=None):
            calls.append(url)
            assert "/club-stats/NJD/now" in url, url
            return FakeResponse(status, CLUB if status == 200 else None)

        monkeypatch.setattr(api_utils, "_http_get", get)
        f = app.NHLDataFetcher(rosters=RosterService())
        return f, calls

    return make


def test_roster_summary_ranks_players_by_real_stats(fetcher):
    f, _ = fetcher()

    roster = f.get_team_roster_summary("NJD")

    assert roster["source"] == "nhl_club_stats"
    assert roster["top_forwards"] == expected({"C", "L", "R"}, 3)
    assert roster["top_defense"] == expected({"D"}, 2)
    starters = sorted(CLUB["goalies"], key=lambda g: -g["gamesStarted"])
    assert roster["goalies"] == [name(g) for g in starters[:2]]


def test_roster_unavailable_gives_no_names(fetcher):
    f, _ = fetcher(status=404)

    roster = f.get_team_roster_summary("NJD")

    assert roster == {"top_forwards": [], "top_defense": [], "goalies": [], "source": "unavailable"}


def test_roster_cached_per_team(fetcher):
    f, calls = fetcher()

    f.get_team_roster_summary("NJD")
    f.get_team_roster_summary("NJD")

    assert len(calls) == 1


def test_no_placeholder_player_names_in_code():
    for module in ("moneypuck_service.py", "nhl_daily_predictions.py", "nhl_rosters.py"):
        src = (ROOT / module).read_text(encoding="utf-8")
        assert 'Forward 1"' not in src and 'Goalie 1"' not in src and "Defenseman 1" not in src, module


def test_prompt_without_roster_forbids_naming_players():
    import nhl_daily_predictions as app
    stats = {"team_name": "New Jersey Devils", "goals_for": 1, "goals_against": 1}
    empty = {"top_forwards": [], "top_defense": [], "goalies": [], "source": "unavailable"}

    prompt = app.MatchupAnalyzer(None)._build_analysis_prompt(stats, dict(stats, team_name="New York Rangers"),
                                                             empty, empty, None)

    assert "top-line forwards" not in prompt and "TBD" not in prompt
    assert prompt.count("do not name") >= 2
