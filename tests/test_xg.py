"""T5.1: expected-goals model trained on earlier seasons, evaluated on a held-out season.

Synthetic shots with a known truth (goal chance falls with distance and angle,
rises on rebounds) check the method; the real run uses marts.fct_shot_attempts.
"""
import json

import numpy as np
import pandas as pd
import pytest


def synthetic_shots(n_per_season=4000, seasons=(20222023, 20232024, 20242025), seed=7):
    rng = np.random.default_rng(seed)
    rows = []
    for season in seasons:
        distance = rng.uniform(3, 70, n_per_season)
        angle = rng.uniform(0, 85, n_per_season)
        rebound = rng.random(n_per_season) < 0.08
        empty_net = rng.random(n_per_season) < 0.02
        logit = 0.4 - 0.08 * distance - 0.02 * angle + 1.2 * rebound
        p = 1 / (1 + np.exp(-logit))
        p = np.where(empty_net, 0.9, p)
        rows.append(pd.DataFrame({
            "season": season, "game_id": season * 10, "distance": distance, "angle": angle,
            "shot_type": rng.choice(["wrist", "snap", "slap", "backhand", "tip-in"], n_per_season),
            "strength_state": rng.choice(["5v5", "5v4", "4v5"], n_per_season, p=[0.8, 0.15, 0.05]),
            "is_rebound": rebound, "is_empty_net": empty_net,
            "seconds_since_prev_event": rng.uniform(0, 60, n_per_season),
            "is_goal": rng.random(n_per_season) < p,
        }))
    return pd.concat(rows, ignore_index=True)


def test_train_and_evaluate_on_a_held_out_season():
    from yunopuck.ml.xg import train_and_evaluate
    shots = synthetic_shots()

    report = train_and_evaluate(shots, train_seasons=[20222023, 20232024], test_season=20242025)

    m = report["metrics"]
    assert m["test_season"] == 20242025 and m["train_seasons"] == [20222023, 20232024]
    assert m["log_loss"] < m["baseline_log_loss"]          # beats "league-average rate for every shot"
    assert m["auc"] > 0.75
    assert abs(m["xg_total"] - m["goals_total"]) / m["goals_total"] < 0.1   # totals calibrated
    assert m["n_test"] == int((~shots.query("season == 20242025").is_empty_net).sum())


def test_empty_net_shots_are_excluded():
    from yunopuck.ml.xg import train_and_evaluate
    shots = synthetic_shots()

    report = train_and_evaluate(shots, train_seasons=[20222023, 20232024], test_season=20242025)

    assert report["metrics"]["n_train"] == int((~shots.query("season < 20242025").is_empty_net).sum())


def test_test_season_never_leaks_into_training():
    from yunopuck.ml.xg import train_and_evaluate
    with pytest.raises(ValueError, match="test season"):
        train_and_evaluate(synthetic_shots(), train_seasons=[20232024, 20242025], test_season=20242025)


def test_calibration_table_bins_predictions():
    from yunopuck.ml.xg import train_and_evaluate
    cal = train_and_evaluate(synthetic_shots(), [20222023, 20232024], 20242025)["calibration"]

    assert list(cal.columns) == ["bin", "n", "mean_predicted", "observed_rate"]
    assert cal["n"].sum() > 0
    assert (cal["mean_predicted"] - cal["observed_rate"]).abs().max() < 0.08


def test_metrics_by_strength_state():
    from yunopuck.ml.xg import train_and_evaluate
    by_strength = train_and_evaluate(synthetic_shots(), [20222023, 20232024], 20242025)["by_strength"]
    assert set(by_strength["strength_state"]) == {"5v5", "5v4", "4v5"}
    assert {"n", "goals", "xg"} <= set(by_strength.columns)


def test_save_report_writes_files_and_table(tmp_path):
    import duckdb
    from yunopuck.ml.xg import save_report, train_and_evaluate
    report = train_and_evaluate(synthetic_shots(), [20222023, 20232024], 20242025)
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))

    out = save_report(report, tmp_path / "artifacts", con=con)

    assert json.loads((out / "metrics.json").read_text())["test_season"] == 20242025
    assert (out / "calibration.csv").exists() and (out / "by_strength.csv").exists()
    assert con.execute("select count(*) from marts.ml_metrics where model = 'xg'").fetchone()[0] >= 5


def test_features_load_from_the_mart(tmp_path):
    import duckdb
    from yunopuck.ml.xg import load_shots
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    con.execute("""create table marts.fct_shot_attempts as select * from (values
        (2024020001, 20242025, 2, 30.0, 20.0, 'wrist', '5v5', false, false, 12, true),
        (2024030001, 20242025, 3, 10.0, 5.0, 'snap', '5v4', true, false, 2, false)
    ) t(game_id, season, game_type, distance, angle, shot_type, strength_state, is_rebound, is_empty_net,
        seconds_since_prev_event, is_goal)""")

    shots = load_shots(con, game_types=(2,))

    assert len(shots) == 1 and shots.iloc[0]["game_id"] == 2024020001
