"""
Game win probability for the home team, from pre-game features only.

    python -m yunopuck.ml.winprob --train 20232024 20242025 --test 20252026

Every feature for a game is computed from that team's earlier games (shifted
rolling windows), so a game's own result never leaks into its prediction:
rolling expected goals for/against and goal differential (last 20 games),
season points percentage, last-10 win rate, rest days, back-to-backs and
games played so far. Logistic regression on home-minus-away differences;
home ice is the intercept.

Evaluated on a held-out season against two baselines: "the home team wins at
the training-set rate" and the app's current formula (point %, goal
differential, last 10, home ice).
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROLL = 20
FEATURES = ["diff_xg_for", "diff_xg_against", "diff_goal_diff", "diff_points_pct", "diff_last10",
            "home_rest", "away_rest", "home_b2b", "away_b2b", "min_games_played", "elo_diff"]
# D21: starting goalie and dressed lineup (yunopuck.ml.lineup); used only when load_team_games(lineups=...)
LINEUP_FEATURES = ["diff_goalie_gsax", "diff_lineup_delta"]


def model_features(model) -> list:
    """The feature columns a saved model was trained on (models from before D22 used FEATURES)."""
    return list(getattr(model, "feature_names_in_", FEATURES))

# Elo: K per game, home-ice advantage in rating points, share of a rating kept into a new season.
ELO_K, ELO_HFA, CARRY = 6.0, 35.0, 0.7


def _elo_run(games: pd.DataFrame):
    """Walk games in date order. Records each game's pre-game rating gap (home minus away), then
    updates on the result (margin-of-victory weighted, halved for overtime/shootout). Unplayed games
    (no score) get a gap but no update. Each team's rating regresses toward 1500 at a new season."""
    rating, season_of, rows = {}, {}, []
    for r in games.sort_values(["game_date", "game_id"]).itertuples(index=False):
        for team in (r.home, r.away):
            if season_of.get(team) != r.season:
                rating[team] = 1500 + CARRY * (rating.get(team, 1500) - 1500)
                season_of[team] = r.season
        diff = rating[r.home] - rating[r.away]
        rows.append((r.game_id, diff))
        if pd.isna(r.home_goals) or pd.isna(r.away_goals):
            continue
        p_home = 1 / (1 + 10 ** (-(diff + ELO_HFA) / 400))
        mov = np.log(abs(r.home_goals - r.away_goals) + 1) * (0.5 if r.ot else 1.0)
        delta = ELO_K * (1 + mov) * ((1.0 if r.home_goals > r.away_goals else 0.0) - p_home)
        rating[r.home] += delta
        rating[r.away] -= delta
    return rows, rating


def elo_pre_game(games: pd.DataFrame) -> pd.DataFrame:
    """games: game_id, season, game_date, home, away, home_goals, away_goals, ot -> game_id, elo_diff."""
    rows, _ = _elo_run(games)
    return pd.DataFrame(rows, columns=["game_id", "elo_diff"])


def _elo_after(games: pd.DataFrame) -> dict:
    return _elo_run(games)[1]


def team_pregame_features(tg: pd.DataFrame) -> pd.DataFrame:
    """One row per (game, team) with features from that team's earlier games only."""
    df = tg.sort_values(["team", "game_date", "game_id"]).copy()
    df["goal_diff"] = df["goals_for"] - df["goals_against"]
    df["points"] = np.where(df["won"], 2, np.where(df["went_past_regulation"], 1, 0))
    by_team = df.groupby("team", sort=False)
    by_team_season = df.groupby(["team", "season"], sort=False)

    def prior_rolling(col, window):
        return by_team[col].transform(lambda s: s.shift(1).rolling(window, min_periods=1).mean())

    out = df[["game_id", "team", "season", "game_date", "is_home"]].copy()
    out["games_played_season"] = by_team_season.cumcount()
    out["xg_for_avg"] = prior_rolling("xg_for", ROLL)
    out["xg_against_avg"] = prior_rolling("xg_against", ROLL)
    out["goal_diff_avg"] = prior_rolling("goal_diff", ROLL)
    out["last10_win_pct"] = by_team["won"].transform(lambda s: s.astype(float).shift(1).rolling(10, min_periods=1).mean())
    prior_points = by_team_season["points"].transform(lambda s: s.shift(1).cumsum())
    out["points_pct"] = prior_points / (2 * out["games_played_season"].replace(0, np.nan))
    out["goal_diff_season"] = by_team_season["goal_diff"].transform(lambda s: s.shift(1).cumsum()).fillna(0)
    out["rest_days"] = by_team["game_date"].transform(lambda s: s.diff().dt.days)
    out["back_to_back"] = out["rest_days"].eq(1)
    for col in ("goalie_gsax", "lineup_delta"):      # already pre-game values (yunopuck.ml.lineup)
        if col in df.columns:
            out[col] = df[col].to_numpy()
    return out.reset_index(drop=True)


def heuristic_home_prob(home: dict, away: dict) -> float:
    """Same formula as the app's heuristic_probabilities (nhl_daily_predictions.py), as a probability."""
    def score(s):
        pct = 0.5 if s.get("point_pct") is None or pd.isna(s.get("point_pct")) else float(s["point_pct"])
        gp = max(1.0, float(s.get("games_played") or 1))
        gd_norm = 0.5 + 0.5 * max(-1.0, min(1.0, float(s.get("goal_diff") or 0) / max(10.0, gp)))
        l10 = s.get("last10")
        l10 = 0.5 if l10 is None or pd.isna(l10) else float(l10)
        return 0.6 * pct + 0.25 * gd_norm + 0.15 * l10

    h, a = score(home) + 0.05, score(away)
    return h / max(1e-6, h + a)


def game_table(tg: pd.DataFrame) -> pd.DataFrame:
    """One row per game: home-minus-away pre-game features and the result."""
    f = team_pregame_features(tg)
    home = f[f["is_home"]].set_index("game_id")
    away = f[~f["is_home"]].set_index("game_id")
    g = home.join(away, suffixes=("_h", "_a"), how="inner")
    won = tg[tg["is_home"]].set_index("game_id")["won"]
    out = pd.DataFrame(index=g.index)
    out["season"] = g["season_h"]
    out["game_date"] = g["game_date_h"]
    out["home_team"], out["away_team"] = g["team_h"], g["team_a"]
    out["diff_xg_for"] = (g["xg_for_avg_h"] - g["xg_for_avg_a"]).fillna(0)
    out["diff_xg_against"] = (g["xg_against_avg_h"] - g["xg_against_avg_a"]).fillna(0)
    out["diff_goal_diff"] = (g["goal_diff_avg_h"] - g["goal_diff_avg_a"]).fillna(0)
    out["diff_points_pct"] = (g["points_pct_h"].fillna(0.5) - g["points_pct_a"].fillna(0.5))
    out["diff_last10"] = (g["last10_win_pct_h"].fillna(0.5) - g["last10_win_pct_a"].fillna(0.5))
    out["home_rest"] = g["rest_days_h"].fillna(3).clip(0, 5)
    out["away_rest"] = g["rest_days_a"].fillna(3).clip(0, 5)
    out["home_b2b"] = g["back_to_back_h"].astype(int)
    out["away_b2b"] = g["back_to_back_a"].astype(int)
    for col in ("goalie_gsax", "lineup_delta"):
        out[f"diff_{col}"] = (g[f"{col}_h"] - g[f"{col}_a"]).fillna(0) if f"{col}_h" in g.columns else 0.0
    out["min_games_played"] = np.minimum(g["games_played_season_h"], g["games_played_season_a"]).clip(0, 20)
    out["heuristic_prob"] = [
        heuristic_home_prob(
            {"point_pct": r.points_pct_h, "games_played": r.games_played_season_h, "goal_diff": r.goal_diff_season_h,
             "last10": r.last10_win_pct_h},
            {"point_pct": r.points_pct_a, "games_played": r.games_played_season_a, "goal_diff": r.goal_diff_season_a,
             "last10": r.last10_win_pct_a})
        for r in g.itertuples()]
    homes = tg[tg["is_home"]]
    elo = elo_pre_game(pd.DataFrame({
        "game_id": homes["game_id"], "season": homes["season"], "game_date": pd.to_datetime(homes["game_date"]),
        "home": homes["team"], "away": homes["opponent"], "home_goals": homes["goals_for"],
        "away_goals": homes["goals_against"], "ot": homes["went_past_regulation"].astype(bool)}))
    out["elo_diff"] = elo.set_index("game_id")["elo_diff"].reindex(out.index).fillna(0)
    out["home_won"] = won.reindex(out.index).astype(int)
    return out.reset_index()


def logistic_factory():
    from yunopuck.ml.xg import Factory
    return Factory("logistic", lambda: Pipeline([("scale", StandardScaler()), ("clf", LogisticRegression(max_iter=1000))]))


def xgb_factory(max_depth: int = 3, learning_rate: float = 0.05, n_estimators: int = 300, device: str = "cpu"):
    from yunopuck.ml.xg import Factory

    def make():
        from xgboost import XGBClassifier
        return XGBClassifier(max_depth=max_depth, learning_rate=learning_rate, n_estimators=n_estimators,
                             subsample=0.8, colsample_bytree=0.8, min_child_weight=20, tree_method="hist", random_state=0,
                             device=device, objective="binary:logistic", eval_metric="logloss", n_jobs=16)
    return Factory(f"xgb_d{max_depth}_lr{learning_rate}_n{n_estimators}", make)


WIN_GRID = [dict(max_depth=d, learning_rate=0.05, n_estimators=n) for d, n in ((2, 300), (3, 300), (4, 200))]


def train_and_evaluate(team_games: pd.DataFrame, train_seasons: List[int], test_season: int,
                       model_factory=None, games: pd.DataFrame = None, features: Optional[List[str]] = None) -> dict:
    if test_season in train_seasons:
        raise ValueError("test season must not be in the training seasons")
    games = game_table(team_games) if games is None else games
    train = games[games["season"].isin(train_seasons)]
    test = games[games["season"] == test_season]
    if train.empty or test.empty:
        raise ValueError(f"no games for train {train_seasons} or test season {test_season}")

    features = list(features or FEATURES)
    model_factory = model_factory or logistic_factory()
    model = model_factory().fit(train[features], train["home_won"])
    y = test["home_won"].to_numpy()
    p = model.predict_proba(test[features])[:, 1]
    home_rate = float(train["home_won"].mean())
    heur = test["heuristic_prob"].clip(1e-4, 1 - 1e-4).to_numpy()

    metrics = {
        "model": "winprob", "model_type": model_factory.name,
        "train_seasons": list(train_seasons), "test_season": test_season, "features": features,
        "n_train": int(len(train)), "n_test": int(len(test)),
        "log_loss": float(log_loss(y, p, labels=[0, 1])),
        "brier": float(brier_score_loss(y, p)),
        "accuracy": float(accuracy_score(y, p > 0.5)),
        "auc": float(roc_auc_score(y, p)) if len(set(y)) > 1 else float("nan"),
        "baseline_home_rate": home_rate,
        "baseline_home_log_loss": float(log_loss(y, np.full_like(p, home_rate), labels=[0, 1])),
        "baseline_heuristic_log_loss": float(log_loss(y, heur, labels=[0, 1])),
        "baseline_heuristic_accuracy": float(accuracy_score(y, heur > 0.5)),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    preds = test[["game_id", "game_date", "home_team", "away_team", "home_won"]].assign(home_win_prob=p)
    preds["bin"] = pd.qcut(preds["home_win_prob"], q=10, duplicates="drop")
    calibration = (preds.groupby("bin", observed=True)
                   .agg(n=("home_won", "size"), mean_predicted=("home_win_prob", "mean"), observed_rate=("home_won", "mean"))
                   .reset_index())
    calibration["bin"] = calibration["bin"].astype(str)
    coefs = (dict(zip(features, model.named_steps["clf"].coef_[0].round(4).tolist()))
             if hasattr(model, "named_steps") else
             dict(zip(features, np.round(model.feature_importances_, 4).tolist())))
    return {"metrics": metrics, "calibration": calibration, "predictions": preds.drop(columns="bin"),
            "coefficients": coefs, "model": model}


def select_and_evaluate(team_games: pd.DataFrame, train_seasons: List[int], test_season: int,
                        n_folds: int = 3, device: str = "cpu", features: Optional[List[str]] = None) -> dict:
    """Pick logistic vs small XGBoost configs by season-forward validation, refit the winner, test once."""
    from yunopuck.ml.select import select_model
    if test_season in train_seasons:
        raise ValueError("test season must not be in the training seasons")
    features = list(features or FEATURES)
    games = game_table(team_games)
    factories = [logistic_factory()] + [xgb_factory(device=device, **g) for g in WIN_GRID]

    def fit_predict(factory):
        return lambda train, val: factory().fit(train[features], train["home_won"]).predict_proba(val[features])[:, 1]

    best, cv = select_model(games[games["season"].isin(train_seasons)], train_seasons,
                            {f.name: fit_predict(f) for f in factories}, label="home_won", n_folds=n_folds)
    report = train_and_evaluate(team_games, train_seasons, test_season,
                                model_factory=next(f for f in factories if f.name == best), games=games,
                                features=features)
    report["metrics"]["selected_by"] = f"season-forward validation log loss ({n_folds} folds)"
    report["metrics"]["cv_mean_log_loss"] = {k: round(v, 5) for k, v in cv.groupby("candidate")["log_loss"].mean().items()}
    report["cv"] = cv
    return report


def load_team_games(con: duckdb.DuckDBPyConnection, game_types=(2,), lineups: Optional[str] = None) -> pd.DataFrame:
    """fct_team_games joined with per-game team xG (marts.team_game_xg). ``lineups`` adds the starter's GSAx and the
    lineup delta (yunopuck.ml.lineup): "projected" = what the early-afternoon pick knows (last game's starter and
    skaters; works for unplayed games), "actual" = tonight's real starter and lineup (played games only)."""
    if lineups not in (None, "actual", "projected"):
        raise ValueError(f"lineups must be None, 'actual' or 'projected', not {lineups!r}")
    tg = con.execute(f"""
        select t.game_id, t.season, t.game_date, t.team, t.opponent, t.is_home, t.goals_for, t.goals_against,
               x.xg_for, x.xg_against, t.won, t.went_past_regulation
        from marts.fct_team_games t
        left join marts.team_game_xg x using (game_id, team)   -- seasons before xG (2005-06…2008-09) still feed Elo
        where t.game_type in ({', '.join(map(str, game_types))})
        order by t.game_id, t.team
    """).df()
    if lineups:
        from yunopuck.ml.lineup import load_inputs, projected_lineup_features, team_lineup_features
        shots, player_games = load_inputs(con, game_types)
        feats = (projected_lineup_features(shots, player_games, tg) if lineups == "projected"
                 else team_lineup_features(shots, player_games))
        tg = tg.merge(feats[["game_id", "team", "goalie_gsax", "lineup_delta"]], on=["game_id", "team"], how="left")                .fillna({"goalie_gsax": 0.0, "lineup_delta": 0.0})
    return tg


def save_report(report: dict, out_dir, con: Optional[duckdb.DuckDBPyConnection] = None) -> Path:
    import joblib
    m = report["metrics"]
    out = Path(out_dir) / f"winprob_test_{m['test_season']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps({**m, "coefficients": report["coefficients"]}, indent=2))
    report["calibration"].to_csv(out / "calibration.csv", index=False)
    report["predictions"].to_csv(out / "predictions.csv", index=False)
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
    parser = argparse.ArgumentParser(description="Train and evaluate the game win-probability model")
    parser.add_argument("--train", nargs="+", type=int, required=True)
    parser.add_argument("--test", type=int, required=True)
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    parser.add_argument("--out", default=os.getenv("YUNOPUCK_ARTIFACTS", "ml/artifacts"))
    parser.add_argument("--select", action="store_true", help="choose logistic vs XGBoost by season-forward validation")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--lineups", choices=["projected", "actual"],
                        help="add the starting goalie and lineup features (D21); the live model uses projected")
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse)
    try:
        tg = load_team_games(con, lineups=args.lineups)
        features = FEATURES + LINEUP_FEATURES if args.lineups else FEATURES
        report = (select_and_evaluate(tg, args.train, args.test, n_folds=args.folds, device=args.device, features=features)
                  if args.select else train_and_evaluate(tg, args.train, args.test, features=features))
        report["metrics"]["lineups"] = args.lineups
        out = save_report(report, args.out, con=con)
    finally:
        con.close()
    print(json.dumps({**report["metrics"], "coefficients": report["coefficients"]}, indent=2))
    print(f"saved to {out}")


if __name__ == "__main__":
    main()
