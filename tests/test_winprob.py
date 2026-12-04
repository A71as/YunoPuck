"""T5.3: game win-probability model with leak-free pre-game features, evaluated against baselines."""
import numpy as np
import pandas as pd
import pytest


def synthetic_games(seasons=(20222023, 20232024, 20242025), n_teams=16, games_per_team=60, seed=3):
    """Teams with a hidden strength that drives xG, goals and wins; strengths drift between seasons."""
    rng = np.random.default_rng(seed)
    teams = [f"T{i:02d}" for i in range(n_teams)]
    strength = dict(zip(teams, rng.normal(0, 0.5, n_teams)))
    rows, game_id = [], 0
    for season in seasons:
        day = pd.Timestamp(f"{str(season)[:4]}-10-05")
        for _ in range(n_teams * games_per_team // 2):
            home, away = rng.choice(teams, 2, replace=False)
            day += pd.Timedelta(hours=rng.integers(4, 30))
            diff = strength[home] - strength[away] + 0.15                      # home ice
            xg_h, xg_a = 2.9 + diff / 2 + rng.normal(0, 0.4), 2.9 - diff / 2 + rng.normal(0, 0.4)
            home_won = rng.random() < 1 / (1 + np.exp(-1.6 * diff))
            g_h, g_a = (3, 2) if home_won else (2, 3)
            game_id += 1
            for team, opp, is_home, gf, ga, xf, xa, won in (
                (home, away, True, g_h, g_a, xg_h, xg_a, home_won),
                (away, home, False, g_a, g_h, xg_a, xg_h, not home_won),
            ):
                rows.append(dict(game_id=game_id, season=season, game_date=day.normalize(), team=team, opponent=opp,
                                 is_home=is_home, goals_for=gf, goals_against=ga, xg_for=xf, xg_against=xa,
                                 won=won, went_past_regulation=False))
        for t in teams:
            strength[t] = 0.7 * strength[t] + rng.normal(0, 0.25)
    return pd.DataFrame(rows)


def test_features_use_only_earlier_games():
    from yunopuck.ml.winprob import team_pregame_features
    tg = synthetic_games(seasons=(20242025,))
    feats = team_pregame_features(tg)

    first = feats.sort_values(["game_date", "game_id"]).groupby("team").head(1)  # same order the features use
    assert first["games_played_season"].eq(0).all()
    assert first["xg_for_avg"].isna().all()        # no history yet: filled later, never with this game

    # changing a game's own result must not change that game's features
    g = tg.iloc[100]
    tampered = tg.copy()
    mask = tampered["game_id"] == g["game_id"]
    tampered.loc[mask, ["goals_for", "xg_for", "won"]] = [99, 99.0, True]
    before = feats.set_index(["game_id", "team"]).loc[(g["game_id"], g["team"])]
    after = team_pregame_features(tampered).set_index(["game_id", "team"]).loc[(g["game_id"], g["team"])]
    pd.testing.assert_series_equal(before, after)


def test_rest_days_and_back_to_backs():
    from yunopuck.ml.winprob import team_pregame_features
    tg = pd.DataFrame([
        dict(game_id=1, season=20242025, game_date=pd.Timestamp("2024-10-10"), team="A", opponent="B", is_home=True,
             goals_for=3, goals_against=1, xg_for=3.0, xg_against=2.0, won=True, went_past_regulation=False),
        dict(game_id=2, season=20242025, game_date=pd.Timestamp("2024-10-11"), team="A", opponent="C", is_home=False,
             goals_for=1, goals_against=2, xg_for=2.0, xg_against=2.5, won=False, went_past_regulation=False),
        dict(game_id=3, season=20242025, game_date=pd.Timestamp("2024-10-15"), team="A", opponent="D", is_home=True,
             goals_for=4, goals_against=4, xg_for=3.2, xg_against=3.0, won=True, went_past_regulation=True),
    ])
    f = team_pregame_features(tg).set_index("game_id")
    assert f.loc[2, "rest_days"] == 1 and f.loc[2, "back_to_back"]
    assert f.loc[3, "rest_days"] == 4 and not f.loc[3, "back_to_back"]
    assert f.loc[3, "points_pct"] == pytest.approx(0.5)   # 1 win, 1 regulation loss in 2 games -> 2 of 4 points
    assert f.loc[3, "games_played_season"] == 2


def test_model_beats_baselines_on_held_out_season():
    from yunopuck.ml.winprob import train_and_evaluate
    report = train_and_evaluate(synthetic_games(), train_seasons=[20222023, 20232024], test_season=20242025)

    m = report["metrics"]
    assert m["log_loss"] < m["baseline_home_log_loss"]
    assert m["log_loss"] < m["baseline_heuristic_log_loss"]
    assert 0.5 < m["accuracy"] < 1.0
    assert m["n_test"] == synthetic_games()["game_id"][synthetic_games()["season"] == 20242025].nunique()


def test_held_out_season_is_enforced():
    from yunopuck.ml.winprob import train_and_evaluate
    with pytest.raises(ValueError, match="test season"):
        train_and_evaluate(synthetic_games(), [20232024, 20242025], 20242025)


@pytest.mark.parametrize("home, away", [
    ({"point_pct": 0.6, "games_played": 30, "goal_diff": 12, "last10": 0.7},
     {"point_pct": 0.45, "games_played": 30, "goal_diff": -8, "last10": 0.3}),
    ({"point_pct": None, "games_played": 0, "goal_diff": 0, "last10": None},
     {"point_pct": 0.5, "games_played": 5, "goal_diff": 2, "last10": 0.6}),
])
def test_heuristic_baseline_matches_the_app_formula(home, away):
    """The baseline must be the formula the app actually uses, not a look-alike."""
    import nhl_daily_predictions as app
    from yunopuck.ml.winprob import heuristic_home_prob

    def as_app(s):
        l10 = s["last10"]
        return {"point_pct": s["point_pct"], "games_played": s["games_played"], "goal_diff": s["goal_diff"],
                "last_10": None if l10 is None else f"{round(l10 * 10)}-{10 - round(l10 * 10)}-0"}

    app_home_pct, _ = app.heuristic_probabilities(as_app(home), as_app(away))
    assert round(heuristic_home_prob(home, away) * 100) == app_home_pct


def test_select_and_evaluate_win_model():
    from yunopuck.ml.winprob import select_and_evaluate
    report = select_and_evaluate(synthetic_games(seasons=(20212022, 20222023, 20232024, 20242025)),
                                 [20212022, 20222023, 20232024], 20242025, n_folds=2, device="cpu")
    m = report["metrics"]
    assert m["model_type"] in set(report["cv"]["candidate"])
    assert 20242025 not in set(report["cv"]["val_season"])
    assert m["log_loss"] < m["baseline_home_log_loss"]


def _games(rows):
    return pd.DataFrame(rows, columns=["game_id", "season", "game_date", "home", "away", "home_goals", "away_goals", "ot"])


def test_elo_uses_only_earlier_games_and_updates_on_results():
    from yunopuck.ml.winprob import elo_pre_game
    g = _games([
        (1, 20242025, pd.Timestamp("2024-10-10"), "A", "B", 4, 1, False),
        (2, 20242025, pd.Timestamp("2024-10-12"), "A", "C", 2, 3, True),
        (3, 20242025, pd.Timestamp("2024-10-14"), "B", "A", 1, 2, False),
    ])
    e = elo_pre_game(g).set_index("game_id")["elo_diff"]

    assert e.loc[1] == 0                          # everyone starts equal
    assert e.loc[2] > 0                           # A beat B, so A is now rated higher than new team C
    assert e.loc[3] < 0                           # home team B lost to A earlier

    tampered = g.copy()
    tampered.loc[tampered.game_id == 2, ["home_goals", "away_goals"]] = [9, 0]
    assert elo_pre_game(tampered).set_index("game_id")["elo_diff"].loc[2] == e.loc[2]   # own result never leaks


def test_elo_regresses_toward_average_each_season():
    from yunopuck.ml.winprob import CARRY, elo_pre_game
    g = _games([
        (1, 20232024, pd.Timestamp("2024-03-01"), "A", "B", 6, 0, False),
        (2, 20242025, pd.Timestamp("2024-10-10"), "A", "B", 1, 1, False),
    ])
    e = elo_pre_game(g).set_index("game_id")["elo_diff"]
    # after game 1, A and B are symmetric around 1500; next season the gap shrinks by CARRY
    from yunopuck.ml import winprob
    after_one = winprob._elo_after(g.iloc[:1])
    gap = after_one["A"] - after_one["B"]
    assert e.loc[2] == pytest.approx(CARRY * gap)


def test_unplayed_games_get_a_rating_without_updating_it():
    import numpy as np
    from yunopuck.ml.winprob import elo_pre_game
    g = _games([
        (1, 20242025, pd.Timestamp("2024-10-10"), "A", "B", 4, 1, False),
        (2, 20242025, pd.Timestamp("2024-10-12"), "A", "B", np.nan, np.nan, False),   # upcoming
        (3, 20242025, pd.Timestamp("2024-10-12"), "B", "A", np.nan, np.nan, False),   # upcoming, same day
    ])
    e = elo_pre_game(g).set_index("game_id")["elo_diff"]
    assert e.loc[2] > 0 and e.loc[3] == pytest.approx(-e.loc[2])


def test_game_table_includes_elo_and_features_use_it():
    from yunopuck.ml.winprob import FEATURES, game_table
    assert "elo_diff" in FEATURES
    gt = game_table(synthetic_games(seasons=(20242025,)))
    assert gt["elo_diff"].notna().all() and gt["elo_diff"].abs().max() > 0


def test_team_games_keep_seasons_without_xg_for_elo_history(tmp_path):
    import duckdb
    from yunopuck.ml.winprob import load_team_games
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    con.execute("""create table marts.fct_team_games as select * from (values
        (1, 20052006, 2, date '2005-10-05', 'ATL', 'PHX', true, 3, 2, true, false),
        (1, 20052006, 2, date '2005-10-05', 'PHX', 'ATL', false, 2, 3, false, false),
        (2, 20242025, 2, date '2024-10-10', 'NJD', 'NYR', true, 4, 1, true, false),
        (2, 20242025, 2, date '2024-10-10', 'NYR', 'NJD', false, 1, 4, false, false)
    ) t(game_id, season, game_type, game_date, team, opponent, is_home, goals_for, goals_against, won, went_past_regulation)""")
    con.execute("""create table marts.team_game_xg as select * from (values
        (2, 'NJD', 3.1, 1.2), (2, 'NYR', 1.2, 3.1)) t(game_id, team, xg_for, xg_against)""")

    tg = load_team_games(con)

    assert sorted(tg["season"].unique()) == [20052006, 20242025]
    assert tg[tg.season == 20052006]["xg_for"].isna().all()


def test_predictions_are_probabilities_for_the_home_team():
    from yunopuck.ml.winprob import train_and_evaluate
    preds = train_and_evaluate(synthetic_games(), [20222023, 20232024], 20242025)["predictions"]
    assert {"game_id", "home_team", "away_team", "home_win_prob", "home_won"} <= set(preds.columns)
    assert preds["home_win_prob"].between(0, 1).all()


def test_training_records_the_features_it_used():
    from yunopuck.ml.winprob import FEATURES, LINEUP_FEATURES, train_and_evaluate
    tg = synthetic_games().assign(goalie_gsax=0.0, lineup_delta=0.0)
    m = train_and_evaluate(tg, [20222023, 20232024], 20242025, features=FEATURES + LINEUP_FEATURES)
    assert m["metrics"]["features"] == FEATURES + LINEUP_FEATURES
    assert list(m["model"].feature_names_in_) == FEATURES + LINEUP_FEATURES
    assert set(LINEUP_FEATURES) <= set(m["coefficients"])
