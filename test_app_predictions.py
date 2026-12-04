"""
T5.4: the web app serves the trained model's probabilities (no GPT-4o).

Pipeline side: forward predictions are exported from the warehouse into the app
database. App side: /api/analyze looks the game up and returns the model's
probability with an explanation of its inputs.
"""
import json
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database

ROOT = Path(__file__).parent
FEATURES = {"elo_diff": 42.0, "diff_xg_for": 0.31, "diff_xg_against": -0.12, "home_rest": 1, "away_rest": 2,
            "home_b2b": 1, "away_b2b": 0, "diff_points_pct": 0.05, "diff_goal_diff": 0.4, "diff_last10": 0.1,
            "min_games_played": 20}


@pytest.fixture
def warehouse(tmp_path):
    path = tmp_path / "wh.duckdb"
    con = duckdb.connect(str(path))
    con.execute("create schema marts")
    con.execute("""create table marts.forward_predictions (game_id bigint primary key, game_date date, home_team varchar,
                   away_team varchar, home_win_prob double, model_version varchar, predicted_at timestamp, features varchar)""")
    con.execute("insert into marts.forward_predictions values (2026020449, date '2026-12-03', 'OTT', 'NJD', 0.489, "
                "'winprob_test_20252026', now(), ?)", [json.dumps(FEATURES)])
    con.close()
    return str(path)


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    import nhl_daily_predictions as app
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(app, "SessionLocal", Session, raising=False)

    def get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = get_db
    app.prediction_cache.cache.clear()

    async def no_locks():
        return []
    monkeypatch.setattr(app.live_score_service, "check_prediction_locks", no_locks)
    yield Session
    app.app.dependency_overrides.clear()
    engine.dispose()


def test_export_copies_predictions_with_canonical_names(warehouse, app_db):
    from yunopuck.pipeline import export_predictions
    assert export_predictions(warehouse=warehouse, session_factory=app_db) == 1
    assert export_predictions(warehouse=warehouse, session_factory=app_db) == 0      # idempotent

    row = app_db().query(database.ModelPrediction).one()
    assert (row.home_team, row.away_team, row.game_date) == ("Ottawa Senators", "New Jersey Devils", "2026-12-03")
    assert row.home_win_prob == pytest.approx(0.489) and json.loads(row.features)["elo_diff"] == 42.0


def _analyze(body):
    import nhl_daily_predictions as app
    return TestClient(app.app).post("/api/analyze", json=body)


def test_analyze_serves_the_model_probability_by_game_id(warehouse, app_db, monkeypatch):
    from yunopuck.pipeline import export_predictions
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    export_predictions(warehouse=warehouse, session_factory=app_db)

    resp = _analyze({"home_team": "Senators", "away_team": "Devils", "game_id": 2026020449})

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert (data["home_prob"], data["away_prob"]) == (49, 51)
    assert data["source"] == "yunopuck-model" and data["model_version"] == "winprob_test_20252026"
    assert "Elo" in data["analysis_text"] and 1 <= data["confidence"] <= 10


def test_analyze_matches_by_date_and_short_names(warehouse, app_db):
    from yunopuck.pipeline import export_predictions
    export_predictions(warehouse=warehouse, session_factory=app_db)

    resp = _analyze({"home_team": "Senators", "away_team": "Devils", "game_id": 0, "game_date": "2026-12-03"})

    assert resp.status_code == 200 and resp.json()["home_prob"] == 49


def test_analyze_without_a_model_prediction_says_so(app_db):
    resp = _analyze({"home_team": "Rangers", "away_team": "Sharks", "game_id": 0, "game_date": "2026-12-03"})
    assert resp.status_code == 404
    assert "No YunoPuck prediction" in resp.json()["detail"]


def test_analyze_records_the_prediction_for_accuracy_tracking(warehouse, app_db):
    from yunopuck.pipeline import export_predictions
    export_predictions(warehouse=warehouse, session_factory=app_db)
    _analyze({"home_team": "Senators", "away_team": "Devils", "game_id": 2026020449})

    pred = app_db().query(database.Prediction).one()
    assert (pred.home_team, pred.game_date, pred.predicted_winner) == ("Ottawa Senators", "2026-12-03", "away")
    assert pred.home_prob == 49


def test_openai_is_gone_from_the_app():
    src = (ROOT / "nhl_daily_predictions.py").read_text(encoding="utf-8")
    assert "from openai" not in src and "gpt-4o" not in src.lower()
    assert "openai" not in (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
