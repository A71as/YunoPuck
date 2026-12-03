"""
Score every shot attempt with a trained xG model and total it per team per game.

    python -m puckiq.ml.score --model ml/artifacts/xg_test_20252026/model.pkl

Writes ``marts.shot_xg`` (one row per non-empty-net attempt) and
``marts.team_game_xg`` (two mirrored rows per game: xG for and against).
Re-running replaces both tables, so a retrained model rescores everything.
"""
import argparse
import os

import duckdb

from puckiq.ml.xg import FEATURES_BOOL, FEATURES_CAT, FEATURES_NUMERIC, FEATURES_SPLINE, _prepare

FEATURES = FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT


def score_shots(con: duckdb.DuckDBPyConnection, model, model_version: str) -> int:
    shots = con.execute(f"""
        select game_id, event_id, is_home, is_goal, is_empty_net, {', '.join(FEATURES)}
        from marts.fct_shot_attempts
    """).df()
    shots = _prepare(shots)  # drops empty-net attempts, fills and types features like training did
    shots["xg"] = model.predict_proba(shots[FEATURES])[:, 1]
    shots["model_version"] = model_version
    con.register("scored_df", shots[["game_id", "event_id", "is_home", "xg", "model_version"]])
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
    return len(shots)


def main(argv=None):
    import joblib
    parser = argparse.ArgumentParser(description="Score shots with a trained xG model")
    parser.add_argument("--model", required=True, help="path to model.pkl from python -m puckiq.ml.xg")
    parser.add_argument("--warehouse", default=os.getenv("PUCKIQ_WAREHOUSE", "warehouse/puckiq.duckdb"))
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse)
    try:
        n = score_shots(con, joblib.load(args.model), model_version=os.path.basename(os.path.dirname(args.model)))
    finally:
        con.close()
    print(f"scored {n} shot attempts")


if __name__ == "__main__":
    main()
