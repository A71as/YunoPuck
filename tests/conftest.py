import copy
import json
from pathlib import Path

import pytest
import requests

FIXTURES = Path(__file__).resolve().parent.parent / "tests_fixtures"
PBP = json.loads((FIXTURES / "pbp_2026020437.json").read_text(encoding="utf-8"))


def pbp_for(game_id: int, **overrides) -> dict:
    """A real play-by-play payload re-labelled as another game."""
    data = copy.deepcopy(PBP)
    data["id"] = game_id
    data.update(overrides)
    return data


def http_error(status: int) -> requests.HTTPError:
    resp = requests.Response()
    resp.status_code = status
    err = requests.HTTPError(f"HTTP {status}")
    err.response = resp
    return err


class FakeNHL:
    """URL-routed fake for NHLClient(fetch=...): known game ids return payloads, others 404."""

    def __init__(self, games: dict, fail: dict | None = None):
        self.games, self.fail, self.calls = games, fail or {}, []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(url)
        game_id = int(url.rstrip("/").split("/")[-2])
        if game_id in self.fail:
            raise self.fail[game_id]
        if game_id not in self.games:
            raise http_error(404)
        return self.games[game_id]


@pytest.fixture
def lake(tmp_path):
    from yunopuck.lake import Lake
    return Lake(str(tmp_path / "lake"))


@pytest.fixture(autouse=True)
def _never_touch_the_real_app_database(tmp_path, monkeypatch):
    """Code that defaults to database.SessionLocal (e.g. pipeline exports without a session_factory) writes to a
    throwaway SQLite file in tests, never to the developer's skateiq.db."""
    import database
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path / 'app_guard.db'}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(autocommit=False, autoflush=False, bind=engine))
    yield
    engine.dispose()
