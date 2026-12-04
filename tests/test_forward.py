"""2026-27 live forward test (D17): predict upcoming games before they're played, keep the first
prediction, score it once the game is final."""
import duckdb
import pandas as pd
import pytest

from test_winprob import synthetic_games


@pytest.fixture
def setup(tmp_path):
    from yunopuck.ml.winprob import train_and_evaluate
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
    from yunopuck.ml.forward import predict_upcoming
    con, model, history, upcoming = setup

    preds = predict_upcoming(history, upcoming, model)

    assert list(preds["game_id"]) == [900001, 900002]
    assert preds["home_win_prob"].between(0, 1).all()


def test_first_prediction_is_kept(setup):
    from yunopuck.ml.forward import predict_upcoming, record_predictions
    con, model, history, upcoming = setup
    preds = predict_upcoming(history, upcoming, model)

    assert record_predictions(con, preds, model_version="v1") == 2
    changed = preds.assign(home_win_prob=0.99)
    assert record_predictions(con, changed, model_version="v2") == 0      # already predicted: not overwritten

    rows = con.execute("select model_version, home_win_prob from marts.forward_predictions order by game_id").fetchall()
    assert [r[0] for r in rows] == ["v1", "v1"] and all(r[1] != 0.99 for r in rows)


def test_recorded_predictions_keep_the_model_inputs(setup):
    import json
    from yunopuck.ml.forward import predict_upcoming, record_predictions
    con, model, history, upcoming = setup
    record_predictions(con, predict_upcoming(history, upcoming, model), model_version="v1")

    features = json.loads(con.execute("select features from marts.forward_predictions order by game_id").fetchall()[0][0])
    assert {"elo_diff", "diff_xg_for", "diff_xg_against", "home_rest", "away_rest"} <= set(features)


def test_forward_scorecard_uses_final_results(setup):
    from yunopuck.ml.forward import forward_scorecard, record_predictions
    con, model, history, upcoming = setup
    preds = upcoming.assign(home_win_prob=[0.7, 0.4])
    record_predictions(con, preds, model_version="v1")
    con.execute("create table marts.fct_games as select * from (values (900001, 'home'), (900002, 'home')) t(game_id, winner)")

    card = forward_scorecard(con)

    assert card["n_scored"] == 2
    assert card["accuracy"] == 0.5                       # 0.7 -> home (right), 0.4 -> away (wrong)
    assert card["log_loss"] == pytest.approx(-(__import__("math").log(0.7) + __import__("math").log(0.4)) / 2)


def test_scorecard_with_nothing_final_yet(setup):
    from yunopuck.ml.forward import forward_scorecard, record_predictions
    con, model, history, upcoming = setup
    record_predictions(con, upcoming.assign(home_win_prob=[0.6, 0.5]), model_version="v1")
    con.execute("create table marts.fct_games (game_id bigint, winner varchar)")

    assert forward_scorecard(con) == {"n_predicted": 2, "n_scored": 0, "accuracy": None, "log_loss": None}


def test_a_lineup_model_predicts_with_tonights_projected_lineup(setup):
    """D21/D22: the live model uses its own feature list; tonight's projected starter and lineup go in."""
    import json

    import numpy as np
    from yunopuck.ml.forward import predict_upcoming
    from yunopuck.ml.winprob import FEATURES, LINEUP_FEATURES, train_and_evaluate
    con, _, history, upcoming = setup
    rng = np.random.default_rng(0)
    history = history.assign(goalie_gsax=rng.normal(0, 1, len(history)), lineup_delta=rng.normal(0, .1, len(history)))
    model = train_and_evaluate(history, [20232024, 20242025], 20252026,
                               features=FEATURES + LINEUP_FEATURES)["model"]
    tonight = pd.DataFrame({"game_id": [900001, 900001, 900002, 900002], "team": ["T01", "T02", "T03", "T04"],
                            "goalie_gsax": [2.0, -1.0, 0.0, 0.0], "lineup_delta": [0.0, 0.0, -0.3, 0.0]})

    preds = predict_upcoming(history, upcoming, model, lineups=tonight)

    inputs = [json.loads(f) for f in preds["features"]]
    assert inputs[0]["diff_goalie_gsax"] == 3.0 and inputs[1]["diff_lineup_delta"] == -0.3
    assert preds["home_win_prob"].between(0, 1).all()
    with pytest.raises(ValueError, match="lineup"):
        predict_upcoming(history, upcoming, model)          # a lineup model never predicts without a lineup


def test_a_game_time_update_is_kept_only_when_the_pick_moves():
    from yunopuck.ml.forward import pick_updates
    first = pd.DataFrame({"game_id": [1, 2, 3], "home_win_prob": [0.55, 0.60, 0.51]})
    new = pd.DataFrame({"game_id": [1, 2, 3], "home_win_prob": [0.56, 0.52, 0.49], "features": ["{}"] * 3})
    up = pick_updates(first, new, min_change=0.02).set_index("game_id")
    assert list(up.index) == [2, 3]                       # 1 moved 1 point: noise; 3 flipped the favourite
    assert up.loc[2, "previous_prob"] == 0.60


def test_only_roster_changes_trigger_a_game_time_update():
    """A pick made by an older model differs from today's model anyway; that is not a game-time decision."""
    from yunopuck.ml.forward import game_time_updates
    first = pd.DataFrame({"game_id": [1, 2], "home_win_prob": [0.70, 0.55]})              # stored early-afternoon picks
    projected = pd.DataFrame({"game_id": [1, 2], "home_win_prob": [0.60, 0.55], "features": ["{}"] * 2})
    roster = pd.DataFrame({"game_id": [1, 2], "home_win_prob": [0.60, 0.47], "features": ["{}"] * 2})
    up = game_time_updates(first, projected, roster).set_index("game_id")
    assert list(up.index) == [2]                         # game 1 moved only because the model changed
    assert up.loc[2, "previous_prob"] == 0.55 and up.loc[2, "home_win_prob"] == 0.47
