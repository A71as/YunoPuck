"""
T0.2h: /api/live-scores and the live-score service work without a date argument
(they defaulted to nothing and always returned 500). Offline.
"""
import asyncio
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api_utils

SCORES = json.loads((Path(__file__).parent / "tests_fixtures" / "score_2026-12-01.json").read_text(encoding="utf-8"))


@pytest.fixture
def feed(monkeypatch):
    urls = []

    async def get_json(url, timeout=None):
        urls.append(url)
        return SCORES

    monkeypatch.setattr(api_utils, "_async_http_get_json", get_json)
    return urls


def test_get_live_scores_defaults_to_today(feed):
    from live_scores import LiveScoreService

    games = asyncio.run(LiveScoreService().get_live_scores())

    assert len(games) == len(SCORES["games"])
    assert feed[0].endswith("/score/" + datetime.now().strftime("%Y-%m-%d"))


def test_app_lifecycle_starts_and_stops_background_jobs(monkeypatch):
    """Startup starts the live updater and the result-scraper thread; shutdown stops the updater."""
    import nhl_daily_predictions as app
    events = []

    class FakeUpdater:
        def __init__(self, *a, **k):
            events.append("updater created")

        async def start_monitoring(self):
            events.append("monitoring started")

        async def stop_monitoring(self):
            events.append("monitoring stopped")

    monkeypatch.setattr(app, "LiveScoreUpdater", FakeUpdater)
    monkeypatch.setattr(app, "run_scheduler", lambda: events.append("scheduler started"))

    with TestClient(app.app) as client:
        assert client.get("/health").status_code == 200

    assert events[0] == "updater created"
    assert {"monitoring started", "scheduler started"} <= set(events)
    assert events[-1] == "monitoring stopped"


def test_live_scores_route_returns_games(feed):
    import nhl_daily_predictions as app

    resp = TestClient(app.app).get("/api/live-scores")

    assert resp.status_code == 200, resp.text
    assert len(resp.json()["live_scores"]) == len(SCORES["games"])
