"""
Backtest: replay seasons the saved win model never trained on, one pick per game.

    python -m yunopuck.ml.backtest                 # 2025-26 and 2026-27 up to the live forward test

Each pick uses the same pre-game features as the live forecast (built only from earlier games), so it is
what the model would have said before puck drop. The picks are made after the fact, though, so they are
kept apart from the live forward test (``marts.backtest_predictions``, never ``marts.forward_predictions``)
and labelled "Backtested" in the app database.
"""
import argparse
import json
from typing import Iterable, Optional

import duckdb
import pandas as pd

from yunopuck.ml.winprob import game_table, model_features

DEFAULT_SEASONS = (20252026, 20262027)


def backtest_predictions(team_games: pd.DataFrame, model, train_seasons: Iterable[int], seasons: Iterable[int],
                         before, played_only: bool = True) -> pd.DataFrame:
    """Home-win probabilities for games in ``seasons`` dated before ``before`` (the live forward test's start)."""
    seasons, train_seasons = list(seasons), list(train_seasons)
    leaked = sorted(set(seasons) & set(train_seasons))
    if leaked:
        raise ValueError(f"the model was trained on {leaked}; backtest only seasons it never saw")
    features = model_features(model)
    rows = game_table(team_games)
    rows = rows[rows["season"].isin(seasons) & (pd.to_datetime(rows["game_date"]) < pd.Timestamp(before))]
    if played_only:
        played = team_games.loc[team_games["is_home"] & team_games["goals_for"].notna(), "game_id"]
        rows = rows[rows["game_id"].isin(played)]
    return pd.DataFrame({
        "game_id": rows["game_id"].to_numpy(), "game_date": rows["game_date"].to_numpy(),
        "home_team": rows["home_team"].to_numpy(), "away_team": rows["away_team"].to_numpy(),
        "home_win_prob": model.predict_proba(rows[features])[:, 1] if len(rows) else [],
        "features": [json.dumps({f: round(float(v), 4) for f, v in zip(features, r)}) for r in rows[features].to_numpy()],
    })


def record_backtest(con: duckdb.DuckDBPyConnection, preds: pd.DataFrame, model_version: str) -> int:
    """Store backtested picks for games not backtested before. Returns how many were new."""
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.backtest_predictions (
        game_id bigint primary key, game_date date, home_team varchar, away_team varchar,
        home_win_prob double, model_version varchar, predicted_at timestamp, features varchar)""")
    before = con.execute("select count(*) from marts.backtest_predictions").fetchall()[0][0]
    con.register("new_preds", preds.assign(model_version=model_version))
    con.execute("""
        insert into marts.backtest_predictions
        select game_id, cast(game_date as date), home_team, away_team, home_win_prob, model_version, now(), features
        from new_preds where game_id not in (select game_id from marts.backtest_predictions)
    """)
    con.unregister("new_preds")
    return con.execute("select count(*) from marts.backtest_predictions").fetchall()[0][0] - before


def main(argv: Optional[list] = None) -> None:
    from yunopuck.pipeline import backtest, export_predictions
    parser = argparse.ArgumentParser(description="Backtest the saved win model and put the picks on the site")
    parser.add_argument("--seasons", type=int, nargs="+", default=list(DEFAULT_SEASONS))
    parser.add_argument("--no-export", action="store_true", help="only write marts.backtest_predictions")
    args = parser.parse_args(argv)
    print(backtest(seasons=args.seasons))
    if not args.no_export:
        print(f"exported; app predictions synced: {export_predictions()} new model predictions")


if __name__ == "__main__":
    main()
