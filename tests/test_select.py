"""Model selection by season-forward validation; GPU XGBoost challenger for xG (tests run on CPU)."""
import numpy as np
import pandas as pd

from test_xg import synthetic_shots


def test_season_forward_folds_never_look_ahead():
    from yunopuck.ml.select import season_forward_folds
    folds = season_forward_folds([20202021, 20212022, 20222023, 20232024], n_folds=2)
    assert folds == [([20202021, 20212022], 20222023), ([20202021, 20212022, 20222023], 20232024)]


def test_select_picks_the_lowest_validation_log_loss():
    from yunopuck.ml.select import select_model
    df = pd.DataFrame({"season": np.repeat([1, 2, 3, 4], 200), "y": np.tile([0, 1], 400)})
    candidates = {
        "coin_flip": lambda train, val: np.full(len(val), 0.5),
        "confident_wrong": lambda train, val: np.where(val["y"] == 1, 0.1, 0.9),
        "good": lambda train, val: np.where(val["y"] == 1, 0.8, 0.2),
    }

    best, table = select_model(df, [1, 2, 3, 4], candidates, label="y", n_folds=2)

    assert best == "good"
    assert set(table["candidate"]) == set(candidates) and len(table) == 3 * 2
    assert set(table["val_season"]) == {3, 4}


def test_xgb_factory_trains_and_beats_the_baseline():
    from yunopuck.ml.xg import train_and_evaluate, xgb_factory
    report = train_and_evaluate(synthetic_shots(), [20222023, 20232024], 20242025,
                                model_factory=xgb_factory(max_depth=3, learning_rate=0.1, n_estimators=150, device="cpu"))
    m = report["metrics"]
    assert m["log_loss"] < m["baseline_log_loss"] and m["model_type"].startswith("xgb")


def test_training_window_uses_only_the_most_recent_seasons():
    from yunopuck.ml.xg import train_and_evaluate
    shots = synthetic_shots(seasons=(20212022, 20222023, 20232024, 20242025))
    report = train_and_evaluate(shots, [20212022, 20222023, 20232024], 20242025, window=2)

    recent = shots[shots.season.isin([20222023, 20232024]) & ~shots.is_empty_net]
    assert report["metrics"]["n_train"] == len(recent)
    assert report["metrics"]["train_window"] == 2


def test_selection_searches_training_windows():
    from yunopuck.ml.xg import select_and_evaluate
    shots = synthetic_shots(seasons=(20202021, 20212022, 20222023, 20232024, 20242025))
    report = select_and_evaluate(shots, [20202021, 20212022, 20222023, 20232024], 20242025,
                                 device="cpu", n_folds=2, grid="small", windows=(1, None))
    names = set(report["cv"]["candidate"])
    assert any(n.endswith("_w1") for n in names) and any(n.endswith("_wall") for n in names)
    m = report["metrics"]
    assert m["model_type"] + ("_w%s" % (m["train_window"] or "all")) in names


def test_select_and_evaluate_xg_records_the_choice(tmp_path):
    from yunopuck.ml.xg import select_and_evaluate
    report = select_and_evaluate(synthetic_shots(seasons=(20212022, 20222023, 20232024, 20242025)),
                                 train_seasons=[20212022, 20222023, 20232024], test_season=20242025,
                                 device="cpu", n_folds=2, grid="small")

    m = report["metrics"]
    assert m["selected_candidate"] in set(report["cv"]["candidate"])
    assert m["selected_by"] == "season-forward validation log loss (2 folds)"
    assert 20242025 not in set(report["cv"]["val_season"])          # test season never used for selection
    assert m["log_loss"] < m["baseline_log_loss"]
