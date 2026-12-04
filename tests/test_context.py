"""Per-game facts behind each pick (Tonight page "Why this pick"): last-10 record, xG share, rest, head-to-head and the
projected starter's save percentage, all from games before puck drop. Synthetic data only."""
import json

import duckdb
import numpy as np
import pandas as pd
import pytest

DAY = pd.Timestamp("2026-12-10")


def games(rows):
    """rows: (game_id, date, team, opp, is_home, gf, ga, xgf, xga, past_reg) -> team-games frame (won = gf > ga)."""
    cols = ["game_id", "game_date", "team", "opponent", "is_home", "goals_for", "goals_against", "xg_for", "xg_against",
            "went_past_regulation"]
    df = pd.DataFrame(rows, columns=cols)
    df["game_date"] = pd.to_datetime(df["game_date"])
    start = np.where(df["game_date"].dt.month >= 9, df["game_date"].dt.year, df["game_date"].dt.year - 1)
    df["season"] = [int(f"{y}{y + 1}") for y in start]
    df["won"] = df["goals_for"] > df["goals_against"]
    return df


def mirror(rows):
    """Add the opponent's row for each (home-perspective) game row."""
    out = []
    for gid, d, t, o, home, gf, ga, xf, xa, pr in rows:
        out.append((gid, d, t, o, home, gf, ga, xf, xa, pr))
        out.append((gid, d, o, t, not home, ga, gf, xa, xf, pr))
    return games(out)


def season_of_ten(team="EDM", opp="CGY"):
    """EDM: ten 2026-27 games ending 2026-12-07; 7 wins, 2 regulation losses, 1 OT loss; GF 31 GA 24."""
    results = [(4, 1, False), (3, 2, False), (2, 3, True), (5, 2, False), (1, 3, False), (3, 1, False), (4, 3, False),
               (2, 4, False), (3, 2, False), (4, 3, False)]
    rows = []
    for i, (gf, ga, pr) in enumerate(results):
        day = pd.Timestamp("2026-11-19") + pd.Timedelta(days=2 * i)
        rows.append((100 + i, day, team, f"X{i}", i % 2 == 0, gf, ga, 3.0, 2.0, pr))
    return rows


def test_last_ten_record_and_goals():
    from yunopuck.ml.context import team_facts
    tg = games(season_of_ten())
    f = team_facts(tg, "EDM", DAY)
    assert f["last10"] == {"w": 7, "l": 2, "otl": 1, "gf": 31, "ga": 24, "n": 10}


def test_xg_share_over_the_last_ten_games():
    from yunopuck.ml.context import team_facts
    f = team_facts(games(season_of_ten()), "EDM", DAY)
    assert f["xgf_pct"] == 60.0          # 3.0 / (3.0 + 2.0)


def test_facts_never_use_the_game_itself_or_later_games():
    from yunopuck.ml.context import team_facts
    rows = season_of_ten() + [(900, DAY, "EDM", "CGY", True, 9, 0, 9.0, 0.0, False),
                              (901, DAY + pd.Timedelta(days=2), "EDM", "VAN", True, 9, 0, 9.0, 0.0, False)]
    f = team_facts(games(rows), "EDM", DAY)
    assert f["last10"]["gf"] == 31 and f["xgf_pct"] == 60.0


def test_rest_days_and_back_to_back():
    from yunopuck.ml.context import team_facts
    tg = games(season_of_ten())          # last game 2026-12-07
    assert team_facts(tg, "EDM", pd.Timestamp("2026-12-10"))["rest_days"] == 2
    assert team_facts(tg, "EDM", pd.Timestamp("2026-12-10"))["b2b"] is False
    f = team_facts(tg, "EDM", pd.Timestamp("2026-12-08"))
    assert f["rest_days"] == 0 and f["b2b"] is True


def test_short_history_is_omitted_not_invented():
    from yunopuck.ml.context import team_facts
    tg = games(season_of_ten()[:2])
    f = team_facts(tg, "EDM", DAY)
    assert "xgf_pct" not in f and f["last10"]["n"] == 2
    assert team_facts(tg, "NOPE", DAY) == {}


def test_missing_xg_gives_no_xg_share():
    from yunopuck.ml.context import team_facts
    tg = games(season_of_ten()).assign(xg_for=np.nan, xg_against=np.nan)
    assert "xgf_pct" not in team_facts(tg, "EDM", DAY)


def test_head_to_head_this_season_and_last():
    from yunopuck.ml.context import head_to_head
    tg = mirror([
        (1, "2026-10-20", "EDM", "CGY", True, 3, 2, 3, 2, False),     # this season: EDM win
        (2, "2026-11-20", "CGY", "EDM", True, 4, 1, 3, 2, False),     # this season: CGY win
        (3, "2025-12-01", "EDM", "CGY", True, 2, 1, 3, 2, False),     # last season: EDM
        (4, "2026-02-01", "CGY", "EDM", True, 1, 2, 3, 2, False),     # last season: EDM
        (5, "2025-03-01", "EDM", "CGY", True, 3, 1, 3, 2, False),     # two seasons ago: ignored
        (6, DAY, "EDM", "CGY", True, 9, 0, 3, 2, False),              # the game itself: ignored
    ])
    h = head_to_head(tg, "EDM", "CGY", DAY)
    assert h == {"this_season": {"home_wins": 1, "away_wins": 1}, "last_season": {"home_wins": 2, "away_wins": 0}}
    assert head_to_head(tg, "EDM", "VAN", DAY) == {}


def goalie_games():
    """Goalie 7 starts EDM's last 20 games; a backup (id 8) relieved him in the last one."""
    rows = []
    for i in range(20):
        day = pd.Timestamp("2026-10-10") + pd.Timedelta(days=3 * i)
        rows.append(dict(game_id=200 + i, team="EDM", goalie_id=7, game_date=day, sog=30, goals=3, first_order=1))
    rows.append(dict(game_id=219, team="EDM", goalie_id=8, game_date=pd.Timestamp("2026-12-06"), sog=5, goals=0,
                     first_order=400))
    return pd.DataFrame(rows)


def test_projected_starter_is_the_last_starter_with_save_pct_over_last_fifteen_starts():
    from yunopuck.ml.context import goalie_facts
    gg = goalie_games()
    gg.loc[gg["game_id"] == 200, ["sog", "goals"]] = [30, 30]       # outside the last 15 starts: must not count
    g = goalie_facts(gg, {7: "Skinner", 8: "Vladar"}, "EDM", pd.Timestamp("2026-12-10"))
    assert g == {"name": "Skinner", "sv_pct": 0.9, "starts": 15}


def test_goalie_with_too_few_starts_is_omitted():
    from yunopuck.ml.context import goalie_facts
    gg = goalie_games().tail(3)
    assert goalie_facts(gg, {7: "Skinner", 8: "Vladar"}, "EDM", DAY) is None
    assert goalie_facts(goalie_games(), {}, "EDM", DAY) is None          # no name known: not invented


def test_factor_impact_groups_standardized_coefficient_times_value():
    from yunopuck.ml.context import factor_impact
    from yunopuck.ml.winprob import FEATURES, train_and_evaluate
    from test_winprob import synthetic_games
    model = train_and_evaluate(synthetic_games(seasons=(20232024, 20242025, 20252026)), [20232024, 20242025], 20252026)["model"]
    base = {f: 0.0 for f in FEATURES}
    scaler, clf = model.named_steps["scale"], model.named_steps["clf"]
    hi = dict(base, elo_diff=float(scaler.mean_[FEATURES.index("elo_diff")] + 2 * scaler.scale_[FEATURES.index("elo_diff")]))
    impact = factor_impact(model, hi)
    expected = 2 * clf.coef_[0][FEATURES.index("elo_diff")]
    assert impact["elo"] == pytest.approx(expected, abs=1e-3)
    assert set(impact) == {"elo", "xg", "form", "rest", "goalie", "lineup"}


def test_factor_impact_is_none_for_a_model_without_coefficients():
    from yunopuck.ml.context import factor_impact

    class Tree:
        feature_names_in_ = ["elo_diff"]
    assert factor_impact(Tree(), {"elo_diff": 1.0}) is None


def test_build_contexts_for_upcoming_games():
    from yunopuck.ml.context import build_contexts
    from yunopuck.ml.forward import predict_upcoming
    from yunopuck.ml.winprob import train_and_evaluate
    from test_winprob import synthetic_games
    history = synthetic_games(seasons=(20232024, 20242025, 20252026))
    model = train_and_evaluate(history, [20232024, 20242025], 20252026)["model"]
    last_day = history["game_date"].max()
    upcoming = pd.DataFrame([{"game_id": 900001, "game_date": last_day + pd.Timedelta(days=1),
                              "home_team": "T01", "away_team": "T02"}])
    preds = predict_upcoming(history, upcoming, model)
    ctx = build_contexts(preds, history, model, goalie_games=None, goalie_names={})
    one = json.loads(ctx[0])
    assert one["home"]["last10"]["n"] == 10 and one["away"]["last10"]["n"] == 10
    assert "goalie" not in one["home"]                 # no goalie data: omitted
    assert one["impact"] is not None and "elo" in one["impact"]


def test_record_predictions_stores_context_and_adds_the_column_to_older_tables(tmp_path):
    from yunopuck.ml.forward import record_predictions
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    con.execute("""create table marts.forward_predictions (game_id bigint primary key, game_date date, home_team varchar,
                   away_team varchar, home_win_prob double, model_version varchar, predicted_at timestamp, features varchar)""")
    preds = pd.DataFrame({"game_id": [1], "game_date": [DAY], "home_team": ["EDM"], "away_team": ["CGY"],
                          "home_win_prob": [0.6], "features": ["{}"], "context": ['{"home": {}}']})
    assert record_predictions(con, preds, "v1") == 1
    assert con.execute("select context from marts.forward_predictions").fetchone()[0] == '{"home": {}}'
    # predictions without context still record (older callers)
    assert record_predictions(con, preds.drop(columns="context").assign(game_id=2), "v1") == 1
    assert con.execute("select context from marts.forward_predictions where game_id = 2").fetchone()[0] is None
    con.close()


def test_goalie_inputs_come_from_the_marts_shots_and_players(tmp_path):
    """Synthetic marts: EDM's goalie 7 starts six games facing 10 shots on goal (1 goal) plus a missed shot each;
    an empty-net goal and a playoff game (type 3) are ignored."""
    from yunopuck.ml.context import goalie_facts, load_goalie_inputs
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    con.execute("create table marts.fct_team_games (game_id bigint, team varchar, is_home boolean)")
    con.execute("""create table marts.fct_shot_attempts (game_id bigint, sort_order int, game_type int, game_date date,
                   is_home boolean, goalie_id bigint, event_type varchar, is_goal boolean, is_empty_net boolean)""")
    con.execute("create table marts.dim_players (player_id bigint, last_name varchar, position_code varchar)")
    con.execute("insert into marts.dim_players values (7, 'Skinner', 'G'), (9, 'Skater', 'C')")
    for i in range(6):
        gid, day = 300 + i, f"2026-11-{10 + i:02d}"
        con.execute("insert into marts.fct_team_games values (?, 'EDM', true), (?, 'CGY', false)", [gid, gid])
        for k in range(10):     # CGY (away) shoots at EDM's goalie
            con.execute("insert into marts.fct_shot_attempts values (?, ?, 2, ?, false, 7, ?, ?, false)",
                        [gid, k + 1, day, "goal" if k == 0 else "shot-on-goal", k == 0])
        con.execute("insert into marts.fct_shot_attempts values (?, 50, 2, ?, false, 7, 'missed-shot', false, false)",
                    [gid, day])
        con.execute("insert into marts.fct_shot_attempts values (?, 60, 2, ?, false, 7, 'goal', true, true)", [gid, day])
    con.execute("insert into marts.fct_team_games values (399, 'EDM', true), (399, 'CGY', false)")
    con.execute("insert into marts.fct_shot_attempts values (399, 1, 3, '2026-11-20', false, 7, 'goal', true, false)")

    gg, names = load_goalie_inputs(con)
    con.close()

    assert names == {7: "Skinner"}
    assert set(gg["game_id"]) == {300, 301, 302, 303, 304, 305}
    assert (gg["sog"] == 10).all() and (gg["goals"] == 1).all()
    assert goalie_facts(gg, names, "EDM", pd.Timestamp("2026-12-01")) == {"name": "Skinner", "sv_pct": 0.9, "starts": 6}
