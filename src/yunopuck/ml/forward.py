"""
Live forward test (D17): predict games before they are played, keep the first prediction, score it later.

Upcoming games get the same pre-game features as training (built only from
earlier games), the trained win model predicts the home team's chance, and the
first prediction per game is stored in ``marts.forward_predictions``. Once the
game is final, ``forward_scorecard`` compares predictions with ``marts.fct_games``.
"""
import json
import math
from typing import Optional

import duckdb
import numpy as np
import pandas as pd

from yunopuck.ml.winprob import LINEUP_FEATURES, game_table, model_features


def _season_of(day: pd.Timestamp) -> int:
    start = day.year if day.month >= 9 else day.year - 1
    return int(f"{start}{start + 1}")


def predict_upcoming(history: pd.DataFrame, upcoming: pd.DataFrame, model,
                     lineups: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Home-win probabilities for upcoming games (one batch, each team at most once).

    A lineup-aware model (D21) also needs ``lineups``: tonight's (game_id, team, goalie_gsax, lineup_delta),
    from ``yunopuck.ml.lineup.projected_lineup_features``."""
    features = model_features(model)
    if set(LINEUP_FEATURES) & set(features) and lineups is None:
        raise ValueError("this model uses lineup features; pass tonight's projected lineups")
    teams = pd.concat([upcoming["home_team"], upcoming["away_team"]])
    if teams.duplicated().any():
        raise ValueError("a team appears twice in one batch; predict one game day at a time")
    placeholders = []
    for g in upcoming.itertuples():
        day = pd.Timestamp(g.game_date)
        for team, opp, is_home in ((g.home_team, g.away_team, True), (g.away_team, g.home_team, False)):
            placeholders.append(dict(game_id=g.game_id, season=_season_of(day), game_date=day, team=team, opponent=opp,
                                     is_home=is_home, goals_for=np.nan, goals_against=np.nan, xg_for=np.nan,
                                     xg_against=np.nan, won=False, went_past_regulation=False))
    tonight = pd.DataFrame(placeholders)
    if lineups is not None:
        tonight = tonight.merge(lineups[["game_id", "team", "goalie_gsax", "lineup_delta"]], on=["game_id", "team"],
                                how="left").fillna({"goalie_gsax": 0.0, "lineup_delta": 0.0})
    combined = pd.concat([history, tonight], ignore_index=True)
    rows = game_table(combined)
    rows = rows[rows["game_id"].isin(upcoming["game_id"])].set_index("game_id").loc[upcoming["game_id"]].reset_index()
    return pd.DataFrame({
        "game_id": rows["game_id"], "game_date": rows["game_date"],
        "home_team": rows["home_team"], "away_team": rows["away_team"],
        "home_win_prob": model.predict_proba(rows[features])[:, 1],
        # the inputs behind each prediction, so the app can explain it
        "features": [json.dumps({f: round(float(v), 4) for f, v in zip(features, r)}) for r in rows[features].to_numpy()],
    })


def pick_updates(first: pd.DataFrame, new: pd.DataFrame, min_change: float = 0.02) -> pd.DataFrame:
    """Game-time updates (D21): games whose re-pick moved by at least ``min_change`` or flipped the favourite."""
    m = new.merge(first[["game_id", "home_win_prob"]].rename(columns={"home_win_prob": "previous_prob"}), on="game_id")
    moved = (m["home_win_prob"] - m["previous_prob"]).abs() >= min_change
    flipped = (m["home_win_prob"] > 0.5) != (m["previous_prob"] > 0.5)
    return m[moved | flipped].reset_index(drop=True)


def game_time_updates(first: pd.DataFrame, projected: pd.DataFrame, roster_aware: pd.DataFrame,
                      min_change: float = 0.02) -> pd.DataFrame:
    """D21: games where tonight's roster moved the pick, judged against the same model's projected pick (so a
    model change is never mistaken for a game-time decision). previous_prob is the stored early-afternoon pick."""
    moved = pick_updates(projected, roster_aware, min_change)[["game_id", "home_win_prob", "features"]]
    return moved.merge(first[["game_id", "home_win_prob"]].rename(columns={"home_win_prob": "previous_prob"}),
                       on="game_id")


def record_pick_updates(con: duckdb.DuckDBPyConnection, updates: pd.DataFrame, model_version: str) -> int:
    """Store the latest game-time update per game. The forward test still scores the first pick."""
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.pick_updates (
        game_id bigint primary key, home_win_prob double, previous_prob double, reason varchar,
        features varchar, model_version varchar, updated_at timestamp)""")
    if updates.empty:
        return 0
    con.register("ups", updates.assign(model_version=model_version))
    con.execute("delete from marts.pick_updates where game_id in (select game_id from ups)")
    con.execute("""insert into marts.pick_updates select game_id, home_win_prob, previous_prob, reason, features,
                   model_version, now() from ups""")
    con.unregister("ups")
    return len(updates)


def record_predictions(con: duckdb.DuckDBPyConnection, preds: pd.DataFrame, model_version: str) -> int:
    """Store predictions for games not predicted before. Returns how many were new."""
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.forward_predictions (
        game_id bigint primary key, game_date date, home_team varchar, away_team varchar,
        home_win_prob double, model_version varchar, predicted_at timestamp)""")
    con.execute("alter table marts.forward_predictions add column if not exists features varchar")
    con.execute("alter table marts.forward_predictions add column if not exists context varchar")   # facts behind the pick
    before = con.execute("select count(*) from marts.forward_predictions").fetchall()[0][0]
    preds = preds if "features" in preds else preds.assign(features=None)
    preds = preds if "context" in preds else preds.assign(context=None)
    con.register("new_preds", preds.assign(model_version=model_version))
    con.execute("""
        insert into marts.forward_predictions (game_id, game_date, home_team, away_team, home_win_prob,
                                               model_version, predicted_at, features, context)
        select game_id, cast(game_date as date), home_team, away_team, home_win_prob, model_version, now(), features,
               context
        from new_preds where game_id not in (select game_id from marts.forward_predictions)
    """)
    con.unregister("new_preds")
    return con.execute("select count(*) from marts.forward_predictions").fetchall()[0][0] - before


def record_early_predictions(con: duckdb.DuckDBPyConnection, preds: Optional[pd.DataFrame], model_version: str) -> int:
    """Early picks (games days ahead, made from today's data): replace ALL of marts.early_predictions.

    Provisional by design: they are overwritten each run, never scored, and never touch the forward test
    (marts.forward_predictions keeps the first pick made on game day). ``preds`` None or empty clears the table."""
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.early_predictions (
        game_id bigint primary key, game_date date, home_team varchar, away_team varchar,
        home_win_prob double, features varchar, context varchar, model_version varchar, predicted_at timestamp)""")
    con.execute("delete from marts.early_predictions")
    if preds is None or preds.empty:
        return 0
    preds = preds if "features" in preds else preds.assign(features=None)
    preds = preds if "context" in preds else preds.assign(context=None)
    con.register("early", preds.drop_duplicates("game_id").assign(model_version=model_version))
    con.execute("""insert into marts.early_predictions
                   select game_id, cast(game_date as date), home_team, away_team, home_win_prob, features, context,
                          model_version, now() from early""")
    con.unregister("early")
    return con.execute("select count(*) from marts.early_predictions").fetchall()[0][0]


def forward_scorecard(con: duckdb.DuckDBPyConnection) -> dict:
    n_predicted = con.execute("select count(*) from marts.forward_predictions").fetchall()[0][0]
    rows = con.execute("""
        select p.home_win_prob, g.winner = 'home'
        from marts.forward_predictions p join marts.fct_games g using (game_id)
    """).fetchall()
    if not rows:
        return {"n_predicted": n_predicted, "n_scored": 0, "accuracy": None, "log_loss": None}
    eps = 1e-6
    accuracy = sum((p > 0.5) == won for p, won in rows) / len(rows)
    ll = -sum(math.log(min(max(p if won else 1 - p, eps), 1 - eps)) for p, won in rows) / len(rows)
    return {"n_predicted": n_predicted, "n_scored": len(rows), "accuracy": accuracy, "log_loss": ll}


def latest_model_path(artifacts_dir: str = "ml/artifacts") -> Optional[str]:
    from pathlib import Path
    found = sorted(Path(artifacts_dir).glob("winprob_test_*/model.pkl"))
    return str(found[-1]) if found else None
