"""
T0.2e: the running app must use the tested retry client and JSON logging.

Network is never touched: every test replaces api_utils' low-level getters
with fakes and makes any direct requests/aiohttp/pandas URL call fail loudly,
so a module that bypasses api_utils fails the test instead of going online.
"""
import ast
import asyncio
import json
import logging
from pathlib import Path

import aiohttp
import pandas as pd
import pytest
import requests

import api_utils

ROOT = Path(__file__).parent

SCORE_PAYLOAD = {
    "games": [
        {
            "id": 2024020001,
            "gameState": "OFF",
            "startTimeUTC": "2025-01-10T00:00:00Z",
            "period": 3,
            "homeTeam": {"abbrev": "NJD", "score": 4, "name": {"default": "Devils"},
                         "commonName": {"default": "New Jersey Devils"}},
            "awayTeam": {"abbrev": "NYR", "score": 2, "name": {"default": "Rangers"},
                         "commonName": {"default": "New York Rangers"}},
        }
    ]
}

CLUB_STATS_PAYLOAD = {
    "skaters": [
        {"firstName": {"default": "Jack"}, "lastName": {"default": "Hughes"}, "positionCode": "C", "points": 30},
        {"firstName": {"default": "Dougie"}, "lastName": {"default": "Hamilton"}, "positionCode": "D", "points": 12},
    ],
    "goalies": [{"firstName": {"default": "Jacob"}, "lastName": {"default": "Markstrom"}, "gamesStarted": 20}],
}

TEAMS_CSV = "team,name,situation,games_played,goalsFor,goalsAgainst\nNJD,New Jersey Devils,all,40,130,110\n"


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err


def flaky(response, failures=1):
    """A getter that raises ConnectionError `failures` times, then returns `response`."""
    calls = []

    def get(url, params=None, timeout=None):
        calls.append(url)
        if len(calls) <= failures:
            raise requests.ConnectionError("temporary network blip")
        return response

    get.calls = calls
    return get


def flaky_async(payload, failures=1):
    calls = []

    async def get_json(url, timeout=None):
        calls.append(url)
        if len(calls) <= failures:
            raise aiohttp.ClientConnectionError("temporary network blip")
        return payload

    get_json.calls = calls
    return get_json


@pytest.fixture
def offline(monkeypatch):
    """No sleeping between retries, and no direct network calls allowed."""
    monkeypatch.setattr(api_utils.time, "sleep", lambda s: None)

    async def no_sleep(s):
        return None

    monkeypatch.setattr(api_utils.asyncio, "sleep", no_sleep)

    def direct(*a, **k):
        raise AssertionError("direct HTTP call bypasses api_utils")

    monkeypatch.setattr(requests, "get", direct)
    monkeypatch.setattr(requests.Session, "get", direct)
    monkeypatch.setattr(aiohttp.ClientSession, "get", direct)

    real_read_csv = pd.read_csv

    def read_csv_no_urls(src, *a, **k):
        if isinstance(src, str) and src.startswith("http"):
            raise AssertionError("pandas URL fetch bypasses api_utils")
        return real_read_csv(src, *a, **k)

    monkeypatch.setattr(pd, "read_csv", read_csv_no_urls)
    return monkeypatch


# ---------- api_utils behaviour ----------

def test_retry_does_not_retry_client_errors(offline):
    calls = []

    @api_utils.retry_with_backoff(api_utils.RetryConfig(max_retries=3))
    def not_found():
        calls.append(1)
        FakeResponse(status=404).raise_for_status()

    with pytest.raises(requests.HTTPError):
        not_found()
    assert len(calls) == 1, "a 404 must not be retried (be polite to the NHL API)"


def test_fetch_json_retries_a_connection_error(offline):
    getter = flaky(FakeResponse(payload={"ok": True}))
    offline.setattr(api_utils, "_http_get", getter)

    assert api_utils.fetch_json("https://example.test/x") == {"ok": True}
    assert len(getter.calls) == 2


# ---------- the running app goes through api_utils ----------

def test_nhl_fetcher_todays_games_retries(offline):
    import nhl_daily_predictions as app
    getter = flaky(FakeResponse(payload=SCORE_PAYLOAD))
    offline.setattr(api_utils, "_http_get", getter)

    games = app.NHLDataFetcher().get_todays_games()

    assert [g["home_abbrev"] for g in games] == ["NJD"]
    assert len(getter.calls) == 2


def test_nhl_fetcher_roster_retries(offline):
    """Rosters come from NHL club stats since T0.2f; the fetch still retries."""
    import nhl_daily_predictions as app
    from nhl_rosters import RosterService
    getter = flaky(FakeResponse(payload=CLUB_STATS_PAYLOAD))
    offline.setattr(api_utils, "_http_get", getter)
    fetcher = app.NHLDataFetcher(rosters=RosterService())

    roster = fetcher.get_team_roster_summary("NJD")

    assert roster["goalies"] == ["Jacob Markstrom"]
    assert len(getter.calls) == 2


def test_games_by_date_route_retries(offline):
    from fastapi.testclient import TestClient
    import nhl_daily_predictions as app
    getter = flaky(FakeResponse(payload=SCORE_PAYLOAD))
    offline.setattr(api_utils, "_http_get", getter)

    resp = TestClient(app.app).get("/api/games/2025-01-09")

    assert resp.status_code == 200
    assert resp.json()["count"] == 1
    assert len(getter.calls) == 2


@pytest.mark.parametrize("method", ["get_todays_games", "get_games_by_date"])
def test_moneypuck_schedule_retries(offline, method):
    from moneypuck_service import MoneyPuckService
    getter = flaky(FakeResponse(payload=SCORE_PAYLOAD))
    offline.setattr(api_utils, "_http_get", getter)

    svc = MoneyPuckService()
    games = svc.get_todays_games() if method == "get_todays_games" else svc.get_games_by_date("2025-01-09")

    assert [g["home_abbrev"] for g in games] == ["NJD"]
    assert len(getter.calls) == 2


def test_moneypuck_team_csv_retries(offline):
    from moneypuck_service import MoneyPuckService
    getter = flaky(FakeResponse(text=TEAMS_CSV))
    offline.setattr(api_utils, "_http_get", getter)

    df = MoneyPuckService()._get_team_data(force_refresh=True)

    assert df is not None and list(df["team"]) == ["NJD"]
    assert len(getter.calls) == 2


def test_result_scraper_retries(offline):
    from game_result_scraper import NHLResultScraper
    getter = flaky(FakeResponse(payload=SCORE_PAYLOAD))
    offline.setattr(api_utils, "_http_get", getter)

    games = NHLResultScraper().get_completed_games("2025-01-09")

    assert [g["winner"] for g in games] == ["home"]
    assert len(getter.calls) == 2


def test_live_scores_retry(offline):
    from live_scores import LiveScoreService
    getter = flaky_async(SCORE_PAYLOAD)
    offline.setattr(api_utils, "_async_http_get_json", getter)

    games = asyncio.run(LiveScoreService().get_live_scores("2025-01-09"))

    assert [g["game_id"] for g in games] == ["2024020001"]
    assert len(getter.calls) == 2


# ---------- structured (JSON) logging ----------

@pytest.fixture
def restore_root_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers, root.level = handlers, level


def test_setup_logging_json_emits_parseable_json(restore_root_logging, capsys):
    from logging_config import setup_logging
    setup_logging(log_level="INFO", json_format=True)

    logging.getLogger("yunopuck.test").info("ingested games", extra={"games": 12})

    lines = [line for line in capsys.readouterr().out.splitlines() if "ingested games" in line]
    assert lines, "expected the log line on stdout"
    record = json.loads(lines[-1])
    assert record["message"] == "ingested games"
    assert record["levelname"] == "INFO"
    assert record["name"] == "yunopuck.test"
    assert record["games"] == 12


def test_app_configures_json_logging(restore_root_logging, monkeypatch):
    """JSON is the default when LOG_FORMAT is not set."""
    import importlib
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    import nhl_daily_predictions as app
    importlib.reload(app)
    from logging_config import JSON_FORMATTER_CLASS

    formatters = [type(h.formatter) for h in logging.getLogger().handlers]
    assert JSON_FORMATTER_CLASS in formatters


APP_MODULES = ["nhl_daily_predictions.py", "moneypuck_service.py", "game_result_scraper.py",
               "live_scores.py", "database.py"]


def _is_main_guard(node):
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


@pytest.mark.parametrize("module", APP_MODULES)
def test_app_modules_log_instead_of_print(module):
    """App code logs; print() is allowed only for CLI output under `if __name__ == "__main__":`."""
    tree = ast.parse((ROOT / module).read_text(encoding="utf-8"))
    cli_nodes = {id(n) for top in tree.body if _is_main_guard(top) for n in ast.walk(top)}
    prints = [n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"
              and id(n) not in cli_nodes]
    assert prints == [], f"{module} still calls print() on lines {sorted(prints)}"


@pytest.mark.parametrize("module", APP_MODULES)
def test_app_modules_do_not_dump_tracebacks_to_stderr(module):
    src = (ROOT / module).read_text(encoding="utf-8")
    assert "traceback.print_exc()" not in src, f"{module}: use logger.exception() so tracebacks are logged"
