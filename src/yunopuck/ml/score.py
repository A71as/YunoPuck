"""
Score every shot attempt with an xG model and total it per team per game.

    python -m yunopuck.ml.score --model ml/artifacts/xg_test_20252026/model.pkl   # one model for every shot
    python -m yunopuck.ml.score --out-of-fold                                     # season-forward (no leakage)

Writes ``marts.shot_xg`` (one row per non-empty-net attempt) and
``marts.team_game_xg`` (two mirrored rows per game: xG for and against).

Out-of-fold scoring scores each season with a model trained only on the
seasons before it, so team-xG features used to train the win model never come
from an xG model that saw those very shots.
"""
import argparse
import os
from typing import Dict, List

import duckdb
import pandas as pd

from yunopuck.ml.xg import ALL_FEATURES, Factory, _prepare, recent

FEATURES = ALL_FEATURES
XG_FIRST_SEASON = 20092010  # shot coordinates exist from here on (D18)


def _write(con: duckdb.DuckDBPyConnection, scored: pd.DataFrame) -> None:
    con.register("scored_df", scored[["game_id", "event_id", "is_home", "xg", "model_version"]])
    con.execute("create schema if not exists marts")
    con.execute("create or replace table marts.shot_xg as select game_id, event_id, xg, model_version from scored_df")
    con.execute("""
        create or replace table marts.team_game_xg as
        with sides as (
            select s.game_id,
                   sum(s.xg) filter (where s.is_home)     as home_xg,
                   sum(s.xg) filter (where not s.is_home) as away_xg
            from scored_df s group by s.game_id
        )
        select g.game_id, g.home_abbrev as team, coalesce(home_xg, 0) as xg_for, coalesce(away_xg, 0) as xg_against
        from marts.fct_games g join sides using (game_id)
        union all
        select g.game_id, g.away_abbrev, coalesce(away_xg, 0), coalesce(home_xg, 0)
        from marts.fct_games g join sides using (game_id)
    """)
    con.unregister("scored_df")


def _load(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(f"""
        select game_id, event_id, season, game_type, is_home, is_goal, is_empty_net, {', '.join(FEATURES)}
        from marts.fct_shot_attempts
        order by game_id, event_id   -- stable row order: XGBoost's subsample depends on it (reproducible runs)
    """).df()


def score_shots(con: duckdb.DuckDBPyConnection, model, model_version: str) -> int:
    """Score every shot with one model."""
    shots = _prepare(_load(con))  # drops empty-net attempts, fills and types features like training did
    shots["xg"] = model.predict_proba(shots[FEATURES])[:, 1]
    shots["model_version"] = model_version
    _write(con, shots)
    return len(shots)


def score_out_of_fold(con: duckdb.DuckDBPyConnection, factory: Factory, window: int,
                      model_version: str) -> Dict[int, List[int]]:
    """Score each season with a model trained on the ``window`` regular seasons before it
    (the first season, which has none before it, uses the ``window`` seasons after it).
    Returns {scored season: training seasons}."""
    shots = _prepare(_load(con))
    shots = shots[shots["season"] >= XG_FIRST_SEASON]
    regular = shots[shots["game_type"] == 2]
    seasons = sorted(shots["season"].unique().tolist())
    plan, parts = {}, []
    for season in seasons:
        before = [s for s in seasons if s < season]
        train_seasons = recent(before, window) if before else [s for s in seasons if s > season][:window]
        plan[int(season)] = [int(s) for s in train_seasons]
        train = regular[regular["season"].isin(train_seasons)]
        model = factory().fit(train[FEATURES], train["is_goal"].astype(int))
        part = shots[shots["season"] == season].copy()
        part["xg"] = model.predict_proba(part[FEATURES])[:, 1]
        parts.append(part)
    scored = pd.concat(parts, ignore_index=True)
    scored["model_version"] = model_version
    _write(con, scored)
    return plan


def recipe_from_metrics(metrics: dict, device: str = "cpu"):
    """(factory, window, version) for the xG model described by a saved metrics.json."""
    import re
    from yunopuck.ml.xg import logistic_factory, xgb_factory
    hit = re.match(r"xgb_d(\d+)_lr([\d.]+)_n(\d+)", metrics["model_type"])
    factory = xgb_factory(int(hit[1]), float(hit[2]), int(hit[3]), device=device) if hit else logistic_factory()
    window = metrics.get("train_window") or 3
    return factory, window, f"oof_{metrics['model_type']}_w{window}"


def main(argv=None):
    import joblib
    parser = argparse.ArgumentParser(description="Score shots with an xG model")
    parser.add_argument("--model", help="path to model.pkl from python -m yunopuck.ml.xg")
    parser.add_argument("--out-of-fold", action="store_true",
                        help="season-forward scoring with the selected xG recipe (no leakage into win-model features)")
    parser.add_argument("--metrics", default="ml/artifacts/xg_test_20252026/metrics.json",
                        help="xG metrics.json whose selected model type and window define the out-of-fold recipe")
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse)
    try:
        if args.out_of_fold:
            import json
            factory, window, version = recipe_from_metrics(json.loads(open(args.metrics).read()), device=args.device)
            plan = score_out_of_fold(con, factory, window=window, model_version=version)
            for s, t in plan.items():
                print(s, "<-", t)
        else:
            n = score_shots(con, joblib.load(args.model), model_version=os.path.basename(os.path.dirname(args.model)))
            print(f"scored {n} shot attempts")
    finally:
        con.close()


if __name__ == "__main__":
    main()
