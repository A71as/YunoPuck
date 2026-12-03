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

from puckiq.ml.winprob import FEATURES, game_table


def _season_of(day: pd.Timestamp) -> int:
    start = day.year if day.month >= 9 else day.year - 1
    return int(f"{start}{start + 1}")


def predict_upcoming(history: pd.DataFrame, upcoming: pd.DataFrame, model) -> pd.DataFrame:
    """Home-win probabilities for upcoming games (one batch, each team at most once)."""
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
    combined = pd.concat([history, pd.DataFrame(placeholders)], ignore_index=True)
    rows = game_table(combined)
    rows = rows[rows["game_id"].isin(upcoming["game_id"])].set_index("game_id").loc[upcoming["game_id"]].reset_index()
    return pd.DataFrame({
        "game_id": rows["game_id"], "game_date": rows["game_date"],
        "home_team": rows["home_team"], "away_team": rows["away_team"],
        "home_win_prob": model.predict_proba(rows[FEATURES])[:, 1],
        # the inputs behind each prediction, so the app can explain it
        "features": [json.dumps({f: round(float(v), 4) for f, v in zip(FEATURES, r)}) for r in rows[FEATURES].to_numpy()],
    })


def record_predictions(con: duckdb.DuckDBPyConnection, preds: pd.DataFrame, model_version: str) -> int:
    """Store predictions for games not predicted before. Returns how many were new."""
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.forward_predictions (
        game_id bigint primary key, game_date date, home_team varchar, away_team varchar,
        home_win_prob double, model_version varchar, predicted_at timestamp)""")
    con.execute("alter table marts.forward_predictions add column if not exists features varchar")
    before = con.execute("select count(*) from marts.forward_predictions").fetchall()[0][0]
    preds = preds if "features" in preds else preds.assign(features=None)
    con.register("new_preds", preds.assign(model_version=model_version))
    con.execute("""
        insert into marts.forward_predictions (game_id, game_date, home_team, away_team, home_win_prob,
                                               model_version, predicted_at, features)
        select game_id, cast(game_date as date), home_team, away_team, home_win_prob, model_version, now(), features
        from new_preds where game_id not in (select game_id from marts.forward_predictions)
    """)
    con.unregister("new_preds")
    return con.execute("select count(*) from marts.forward_predictions").fetchall()[0][0] - before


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
