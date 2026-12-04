"""Re-running the daily xG scoring must give the same numbers. Two identical runs used to differ by up to 0.2
xG per team-game: shots were read with no ORDER BY (DuckDB's parallel scan returns rows in any order) and
XGBoost's row subsampling then picked different rows. That moved the win model's inputs for past games, so the
backtest of 2025-26 disagreed with the held-out test (53.9% vs 53.5%)."""
import duckdb
import numpy as np
import pandas as pd

from yunopuck.ml import score, winprob, xg


def _shots_db(path, order):
    con = duckdb.connect(str(path))
    con.execute("create schema marts")
    con.execute("""create table marts.fct_shot_attempts (game_id bigint, event_id integer, season integer,
                   game_type integer, is_home boolean, is_goal boolean, is_empty_net boolean)""")
    rows = [(g, e, 20252026, 2, e % 2 == 0, False, False) for g in (2, 1) for e in (3, 1, 2)]
    con.executemany("insert into marts.fct_shot_attempts values (?, ?, ?, ?, ?, ?, ?)",
                    rows if order == "a" else rows[::-1])
    return con


def test_shots_are_read_in_a_stable_order(tmp_path, monkeypatch):
    monkeypatch.setattr(score, "FEATURES", [])
    a = score._load(_shots_db(tmp_path / "a.duckdb", "a"))
    b = score._load(_shots_db(tmp_path / "b.duckdb", "b"))
    assert list(zip(a.game_id, a.event_id)) == list(zip(b.game_id, b.event_id)) == \
        [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)]


def test_xgboost_models_have_a_fixed_seed():
    assert xg.xgb_factory(3, 0.05, 10)().named_steps["clf"].get_params()["random_state"] == 0
    assert winprob.xgb_factory(3, 0.05, 10)().get_params()["random_state"] == 0


def test_same_data_same_xg_model():
    rng = np.random.default_rng(1)
    n = 400
    df = pd.DataFrame({"distance": rng.uniform(5, 60, n), "angle": rng.uniform(0, 80, n),
                       "seconds_since_prev_event": rng.uniform(0, 120, n), "is_rebound": rng.integers(0, 2, n),
                       "shot_type": rng.choice(["wrist", "slap"], n), "strength_state": "5v5"})
    y = (rng.uniform(size=n) < 0.1).astype(int)
    f = xg.xgb_factory(3, 0.1, 20)
    p1 = f().fit(df, y).predict_proba(df)[:, 1]
    p2 = f().fit(df, y).predict_proba(df)[:, 1]
    assert np.array_equal(p1, p2)
