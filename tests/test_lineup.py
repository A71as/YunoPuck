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


# --- projected (early-afternoon) lineup: what the pick knows before the NHL posts tonight's lineup -------------

def _dated_shots():
    return _shots().assign(game_date=pd.to_datetime(["2025-10-01"] * 4 + ["2025-10-03"] * 2))


def _schedule():
    # game 3 is tonight: not played yet, so no shots and no posted lineup
    return pd.DataFrame({"game_id": [1, 1, 2, 2, 3, 3], "team": ["NJD", "NYR"] * 3,
                         "game_date": pd.to_datetime(["2025-10-01"] * 2 + ["2025-10-03"] * 2 + ["2025-10-05"] * 2)})


def _player_games(tonight_skaters=()):
    rows = [{"game_id": g, "team": "NJD", "player_id": p, "game_date": d}
            for g, d in [(1, "2025-10-01"), (2, "2025-10-03")] for p in (7, 8)]
    rows += [{"game_id": 3, "team": "NJD", "player_id": p, "game_date": "2025-10-05"} for p in tonight_skaters]
    return pd.DataFrame(rows)


def test_projected_starter_is_last_games_starter_valued_through_that_game():
    f = lineup.projected_lineup_features(_dated_shots(), _player_games(), _schedule()).set_index(["game_id", "team"])
    # tonight NJD's projected starter is 31 (started game 2). His record before tonight: games 1-2,
    # 3 shots, 0.9 xG against, 0 goals -> GSAx 0.9 over 3 shots (+ shrink), per 30 shots
    expected = 0.9 / (3 + lineup.GOALIE_SHRINK) * lineup.SHOTS_PER_GAME
    assert f.loc[(3, "NJD"), "goalie_gsax"] == pytest.approx(expected)
    assert f.loc[(1, "NJD"), "goalie_gsax"] == 0       # no previous game: league average


def test_projected_lineup_ignores_tonights_posted_lineup():
    """The afternoon pick can't know who dresses tonight, so tonight's actual lineup must not change it."""
    a = lineup.projected_lineup_features(_dated_shots(), _player_games(), _schedule())
    b = lineup.projected_lineup_features(_dated_shots(), _player_games(tonight_skaters=(99, 98)), _schedule())
    pd.testing.assert_frame_equal(a, b)
    assert set(a.columns) == {"game_id", "team", "lineup_delta", "goalie_gsax"}
    assert len(a.query("game_id == 3 and team == 'NJD'")) == 1   # tonight's unplayed game still gets features


def test_load_team_games_rejects_an_unknown_lineup_mode():
    import duckdb
    from puckiq.ml.winprob import load_team_games
    with pytest.raises(ValueError, match="lineups"):
        load_team_games(duckdb.connect(), lineups="guess")
