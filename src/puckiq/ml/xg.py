"""
Expected goals (xG): the probability an unblocked shot attempt becomes a goal.

    python -m puckiq.ml.xg --train 20232024 --test 20242025

Logistic regression on shot distance and angle (spline-encoded, so the effect
can bend), shot type, strength state, rebounds and time since the previous
event. Trained on earlier seasons and evaluated on a season it never saw
(random splits would put shots from the same game on both sides). Empty-net
shots are excluded: their chance depends on there being no goalie, not on
the shot.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional

import duckdb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, SplineTransformer, StandardScaler

FEATURES_SPLINE = ["distance", "angle"]
FEATURES_NUMERIC = ["seconds_since_prev_event"]
FEATURES_BOOL = ["is_rebound"]
FEATURES_CAT = ["shot_type", "strength_state"]
COLUMNS = ["game_id", "season", "is_goal", "is_empty_net"] + FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT


def load_shots(con: duckdb.DuckDBPyConnection, game_types: Iterable[int] = (2,),
               seasons: Optional[Iterable[int]] = None) -> pd.DataFrame:
    """Shot attempts from the mart (regular season by default)."""
    sql = f"select {', '.join(COLUMNS)} from marts.fct_shot_attempts where game_type in ({', '.join(map(str, game_types))})"
    if seasons:
        sql += f" and season in ({', '.join(map(str, seasons))})"
    return con.execute(sql).df()


def _prepare(df: pd.DataFrame) -> pd.DataFrame:
    df = df[~df["is_empty_net"].astype(bool)].copy()
    df["seconds_since_prev_event"] = df["seconds_since_prev_event"].fillna(60).clip(0, 120)
    df["is_rebound"] = df["is_rebound"].astype(int)
    for c in FEATURES_CAT:
        df[c] = df[c].fillna("unknown").astype(str)
    return df


def build_model() -> Pipeline:
    features = ColumnTransformer([
        ("spline", SplineTransformer(n_knots=6, degree=3), FEATURES_SPLINE),
        ("num", StandardScaler(), FEATURES_NUMERIC),
        ("bool", "passthrough", FEATURES_BOOL),
        ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), FEATURES_CAT),
    ])
    return Pipeline([("features", features), ("clf", LogisticRegression(max_iter=2000))])


def train_and_evaluate(shots: pd.DataFrame, train_seasons: List[int], test_season: int) -> dict:
    if test_season in train_seasons:
        raise ValueError("test season must not be in the training seasons")
    shots = _prepare(shots)
    train = shots[shots["season"].isin(train_seasons)]
    test = shots[shots["season"] == test_season]
    if train.empty or test.empty:
        raise ValueError(f"no shots for train {train_seasons} or test season {test_season}")

    model = build_model().fit(train[FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT],
                              train["is_goal"].astype(int))
    y = test["is_goal"].astype(int).to_numpy()
    p = model.predict_proba(test[FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT])[:, 1]
    base_rate = float(train["is_goal"].mean())

    metrics = {
        "model": "xg",
        "train_seasons": list(train_seasons),
        "test_season": test_season,
        "n_train": int(len(train)),
        "n_test": int(len(test)),
        "log_loss": float(log_loss(y, p)),
        "baseline_log_loss": float(log_loss(y, np.full_like(p, base_rate))),
        "brier": float(brier_score_loss(y, p)),
        "auc": float(roc_auc_score(y, p)),
        "goals_total": int(y.sum()),
        "xg_total": float(p.sum()),
        "train_goal_rate": base_rate,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    scored = test.assign(xg=p, goal=y)
    scored["bin"] = pd.qcut(scored["xg"], q=10, duplicates="drop")
    calibration = (scored.groupby("bin", observed=True)
                   .agg(n=("goal", "size"), mean_predicted=("xg", "mean"), observed_rate=("goal", "mean"))
                   .reset_index())
    calibration["bin"] = calibration["bin"].astype(str)
    by_strength = (scored.groupby("strength_state")
                   .agg(n=("goal", "size"), goals=("goal", "sum"), xg=("xg", "sum"))
                   .reset_index())
    return {"metrics": metrics, "calibration": calibration, "by_strength": by_strength, "model": model}


def save_report(report: dict, out_dir, con: Optional[duckdb.DuckDBPyConnection] = None) -> Path:
    """Write metrics.json, calibration.csv, by_strength.csv and model.pkl; append metrics to marts.ml_metrics."""
    import joblib

    m = report["metrics"]
    out = Path(out_dir) / f"xg_test_{m['test_season']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(m, indent=2))
    report["calibration"].to_csv(out / "calibration.csv", index=False)
    report["by_strength"].to_csv(out / "by_strength.csv", index=False)
    joblib.dump(report["model"], out / "model.pkl")
    if con is not None:
        con.execute("create schema if not exists marts")
        con.execute("""create table if not exists marts.ml_metrics (
            model varchar, test_season integer, train_seasons varchar, metric varchar, value double, created_at timestamp)""")
        numeric = {k: v for k, v in m.items() if isinstance(v, (int, float)) and k != "test_season"}
        con.executemany("insert into marts.ml_metrics values (?, ?, ?, ?, ?, now())",
                        [(m["model"], m["test_season"], ",".join(map(str, m["train_seasons"])), k, float(v))
                         for k, v in numeric.items()])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Train and evaluate the expected-goals model")
    parser.add_argument("--train", nargs="+", type=int, required=True, help="training seasons, e.g. 20222023 20232024")
    parser.add_argument("--test", type=int, required=True, help="held-out season, e.g. 20242025")
    parser.add_argument("--warehouse", default=os.getenv("PUCKIQ_WAREHOUSE", "warehouse/puckiq.duckdb"))
    parser.add_argument("--out", default="ml/artifacts")
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse)
    try:
        report = train_and_evaluate(load_shots(con, seasons=args.train + [args.test]), args.train, args.test)
        out = save_report(report, args.out, con=con)
    finally:
        con.close()
    print(json.dumps(report["metrics"], indent=2))
    print(f"saved to {out}")


if __name__ == "__main__":
    main()
