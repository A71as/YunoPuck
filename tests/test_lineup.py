"""D21: lineup-aware features for the win model. Starting goalie and dressed lineup per game, each valued only
from games before it (no leakage)."""
import pandas as pd
import pytest

from puckiq.ml import lineup


def _shots():
    # game 1: NJD's net faces shots first from goalie 30 (starter), later 31; NYR's net is goalie 40.
    return pd.DataFrame({
        "game_id":   [1, 1, 1, 1, 2, 2],
        "sort_order": [5, 1, 9, 3, 1, 2],
        "defending_team": ["NJD", "NJD", "NJD", "NYR", "NJD", "NYR"],
        "goalie_id": [31, 30, 31, 40, 31, 40],
        "shooter_id": [7, 7, 8, 1, 7, 1],
        "xg": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
        "is_goal": [0, 1, 0, 0, 0, 1],
    })


def test_starter_is_the_goalie_on_the_first_shot_faced():
    s = lineup.starting_goalies(_shots()).set_index(["game_id", "team"])["goalie_id"]
    assert s[(1, "NJD")] == 30 and s[(1, "NYR")] == 40 and s[(2, "NJD")] == 31


def test_goalie_quality_uses_only_earlier_games():
    games = pd.DataFrame({"goalie_id": [9, 9, 9], "game_id": [1, 2, 3],
                          "game_date": pd.to_datetime(["2025-10-01", "2025-10-03", "2025-10-05"]),
                          "shots": [30, 30, 30], "xg_against": [3.0, 3.0, 3.0], "goals_against": [1, 5, 2]})
    q = lineup.goalie_quality(games, window=40, shrink=0).set_index("game_id")["gsax_per_shot"]
    assert q[1] == 0                                   # no history: league average
    assert q[2] == pytest.approx((3.0 - 1) / 30)       # only game 1
    assert q[3] == pytest.approx((6.0 - 6) / 60)       # games 1-2, never game 3 itself


def test_missing_a_strong_skater_lowers_the_lineup():
    rows = []
    for g in range(1, 6):                              # player 7 is the scorer, dressed in games 1-4
        for p in ([7, 8, 9] if g < 5 else [8, 9, 10]):
            rows.append({"game_id": g, "team": "NJD", "player_id": p,
                         "game_date": pd.Timestamp("2025-10-01") + pd.Timedelta(days=2 * g)})
    pg = pd.DataFrame(rows)
    ixg = pd.DataFrame({"game_id": [g for g in range(1, 5)], "player_id": [7] * 4, "ixg": [1.0] * 4})
    f = lineup.lineup_strength(pg, ixg, window=40, shrink=0, prior=0.0, team_window=10).set_index("game_id")
    assert f.loc[5, "lineup_delta"] < -0.5             # the scorer sat out game 5
    assert f.loc[4, "lineup_delta"] > 0                # he was in, and his history had grown


def test_game_table_adds_home_minus_away_lineup_features():
    from puckiq.ml.winprob import LINEUP_FEATURES
    assert LINEUP_FEATURES == ["diff_goalie_gsax", "diff_lineup_delta"]
