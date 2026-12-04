"""
Expected goals (xG): the probability an unblocked shot attempt becomes a goal.

    python -m yunopuck.ml.xg --train 20232024 --test 20242025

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
    return con.execute(sql + " order by all").df()   # stable order (subsampling depends on it); tied rows are identical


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


ALL_FEATURES = FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT


class Factory:
    """A named recipe for an unfitted model, so candidates can be compared and the winner refit."""

    def __init__(self, name: str, make):
        self.name, self.make = name, make

    def __call__(self):
        return self.make()


def logistic_factory() -> Factory:
    return Factory("logistic_spline", build_model)


def xgb_factory(max_depth: int = 5, learning_rate: float = 0.05, n_estimators: int = 400,
                device: str = "cuda") -> Factory:
    """Gradient-boosted trees (XGBoost). device='cuda' trains on the GPU; trees need no splines."""
    def make():
        from xgboost import XGBClassifier
        features = ColumnTransformer([
            ("num", "passthrough", FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL),
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), FEATURES_CAT),
        ])
        clf = XGBClassifier(max_depth=max_depth, learning_rate=learning_rate, n_estimators=n_estimators,
                            subsample=0.8, colsample_bytree=0.8, tree_method="hist", device=device, random_state=0,
                            objective="binary:logistic", eval_metric="logloss", n_jobs=16)
        return Pipeline([("features", features), ("clf", clf)])
    return Factory(f"xgb_d{max_depth}_lr{learning_rate}_n{n_estimators}", make)


GRIDS = {
    "small": [dict(max_depth=3, learning_rate=0.1, n_estimators=150)],
    "full": [dict(max_depth=d, learning_rate=lr, n_estimators=n)
             for d in (3, 5, 7) for lr, n in ((0.05, 600), (0.1, 300))],
}


def recent(seasons: List[int], window: Optional[int]) -> List[int]:
    """The last ``window`` seasons (all of them when window is None)."""
    return sorted(seasons)[-window:] if window else sorted(seasons)


def train_and_evaluate(shots: pd.DataFrame, train_seasons: List[int], test_season: int,
                       model_factory: Optional[Factory] = None, window: Optional[int] = None) -> dict:
    """Train on the training seasons (only the most recent ``window`` of them if set), test once."""
    if test_season in train_seasons:
        raise ValueError("test season must not be in the training seasons")
    shots = _prepare(shots)
    train = shots[shots["season"].isin(recent(train_seasons, window))]
    test = shots[shots["season"] == test_season]
    if train.empty or test.empty:
        raise ValueError(f"no shots for train {train_seasons} or test season {test_season}")

    model_factory = model_factory or logistic_factory()
    model = model_factory().fit(train[ALL_FEATURES], train["is_goal"].astype(int))
    y = test["is_goal"].astype(int).to_numpy()
    p = model.predict_proba(test[FEATURES_SPLINE + FEATURES_NUMERIC + FEATURES_BOOL + FEATURES_CAT])[:, 1]
    base_rate = float(train["is_goal"].mean())

    metrics = {
        "model": "xg",
        "model_type": model_factory.name,
        "train_window": window,
        "train_seasons": recent(train_seasons, window),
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


def select_and_evaluate(shots: pd.DataFrame, train_seasons: List[int], test_season: int,
                        device: str = "cuda", n_folds: int = 3, grid: str = "full",
                        windows=(3, 5, None)) -> dict:
    """Pick model config *and* training window (most recent N seasons, or all) by season-forward
    validation, refit the winner on the training seasons, test once. Recording conventions drift
    (e.g. rebound and shot-type tagging), so recent seasons can generalise better than all history."""
    from yunopuck.ml.select import select_model
    if test_season in train_seasons:
        raise ValueError("test season must not be in the training seasons")
    factories = [logistic_factory()] + [xgb_factory(device=device, **g) for g in GRIDS[grid]]
    prepared = _prepare(shots[shots["season"].isin(train_seasons)])

    def fit_predict(factory, window):
        def run(train, val):
            train = train[train["season"].isin(recent(train["season"].unique().tolist(), window))]
            return factory().fit(train[ALL_FEATURES], train["is_goal"].astype(int)).predict_proba(val[ALL_FEATURES])[:, 1]
        return run

    candidates = {f"{f.name}_w{w or 'all'}": (f, w) for f in factories for w in windows}
    best, cv = select_model(prepared, train_seasons, {name: fit_predict(f, w) for name, (f, w) in candidates.items()},
                            label="is_goal", n_folds=n_folds)
    factory, window = candidates[best]
    report = train_and_evaluate(shots, train_seasons, test_season, model_factory=factory, window=window)
    report["metrics"]["selected_candidate"] = best
    report["metrics"]["selected_by"] = f"season-forward validation log loss ({n_folds} folds)"
    report["metrics"]["cv_mean_log_loss"] = {k: round(v, 5) for k, v in cv.groupby("candidate")["log_loss"].mean().items()}
    report["cv"] = cv
    return report


def save_report(report: dict, out_dir, con: Optional[duckdb.DuckDBPyConnection] = None) -> Path:
    """Write metrics.json, calibration.csv, by_strength.csv and model.pkl; append metrics to marts.ml_metrics."""
    import joblib

    m = report["metrics"]
    out = Path(out_dir) / f"xg_test_{m['test_season']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(m, indent=2))
    report["calibration"].to_csv(out / "calibration.csv", index=False)
    report["by_strength"].to_csv(out / "by_strength.csv", index=False)
    if "cv" in report:
        report["cv"].to_csv(out / "cv.csv", index=False)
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
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    parser.add_argument("--out", default=os.getenv("YUNOPUCK_ARTIFACTS", "ml/artifacts"))
    parser.add_argument("--select", action="store_true",
                        help="choose logistic vs XGBoost configs by season-forward validation before testing")
    parser.add_argument("--device", default="cuda", help="XGBoost device: cuda (GPU) or cpu")
    parser.add_argument("--grid", default="full", choices=sorted(GRIDS))
    parser.add_argument("--folds", type=int, default=3)
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse)
    try:
        shots = load_shots(con, seasons=args.train + [args.test])
        if args.select:
            report = select_and_evaluate(shots, args.train, args.test, device=args.device,
                                         n_folds=args.folds, grid=args.grid)
        else:
            report = train_and_evaluate(shots, args.train, args.test)
        out = save_report(report, args.out, con=con)
    finally:
        con.close()
    print(json.dumps(report["metrics"], indent=2))
    print(f"saved to {out}")


if __name__ == "__main__":
    main()
