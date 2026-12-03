"""2026-27 live forward test (D17): predict upcoming games before they're played, keep the first
prediction, score it once the game is final."""
import duckdb
import pandas as pd
import pytest

from test_winprob import synthetic_games


@pytest.fixture
def setup(tmp_path):
    from puckiq.ml.winprob import train_and_evaluate
    history = synthetic_games(seasons=(20232024, 20242025, 20252026))
    model = train_and_evaluate(history, [20232024, 20242025], 20252026)["model"]
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    last_day = history["game_date"].max()
    upcoming = pd.DataFrame([
        {"game_id": 900001, "game_date": last_day + pd.Timedelta(days=1), "home_team": "T01", "away_team": "T02"},
        {"game_id": 900002, "game_date": last_day + pd.Timedelta(days=1), "home_team": "T03", "away_team": "T04"},
    ])
    yield con, model, history, upcoming
    con.close()


def test_predicts_upcoming_games_from_history_only(setup):
    from puckiq.ml.forward import predict_upcoming
    con, model, history, upcoming = setup

    preds = predict_upcoming(history, upcoming, model)

    assert list(preds["game_id"]) == [900001, 900002]
    assert preds["home_win_prob"].between(0, 1).all()


def test_first_prediction_is_kept(setup):
    from puckiq.ml.forward import predict_upcoming, record_predictions
    con, model, history, upcoming = setup
    preds = predict_upcoming(history, upcoming, model)

    assert record_predictions(con, preds, model_version="v1") == 2
    changed = preds.assign(home_win_prob=0.99)
    assert record_predictions(con, changed, model_version="v2") == 0      # already predicted: not overwritten

    rows = con.execute("select model_version, home_win_prob from marts.forward_predictions order by game_id").fetchall()
    assert [r[0] for r in rows] == ["v1", "v1"] and all(r[1] != 0.99 for r in rows)


def test_recorded_predictions_keep_the_model_inputs(setup):
    import json
    from puckiq.ml.forward import predict_upcoming, record_predictions
    con, model, history, upcoming = setup
    record_predictions(con, predict_upcoming(history, upcoming, model), model_version="v1")

    features = json.loads(con.execute("select features from marts.forward_predictions order by game_id").fetchall()[0][0])
    assert {"elo_diff", "diff_xg_for", "diff_xg_against", "home_rest", "away_rest"} <= set(features)


def test_forward_scorecard_uses_final_results(setup):
    from puckiq.ml.forward import forward_scorecard, record_predictions
    con, model, history, upcoming = setup
    preds = upcoming.assign(home_win_prob=[0.7, 0.4])
    record_predictions(con, preds, model_version="v1")
    con.execute("create table marts.fct_games as select * from (values (900001, 'home'), (900002, 'home')) t(game_id, winner)")

    card = forward_scorecard(con)

    assert card["n_scored"] == 2
    assert card["accuracy"] == 0.5                       # 0.7 -> home (right), 0.4 -> away (wrong)
    assert card["log_loss"] == pytest.approx(-(__import__("math").log(0.7) + __import__("math").log(0.4)) / 2)


def test_scorecard_with_nothing_final_yet(setup):
    from puckiq.ml.forward import forward_scorecard, record_predictions
    con, model, history, upcoming = setup
    record_predictions(con, upcoming.assign(home_win_prob=[0.6, 0.5]), model_version="v1")
    con.execute("create table marts.fct_games (game_id bigint, winner varchar)")

    assert forward_scorecard(con) == {"n_predicted": 2, "n_scored": 0, "accuracy": None, "log_loss": None}
