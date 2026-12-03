"""
Model selection by season-forward validation.

For each of the last ``n_folds`` training seasons: train on every earlier
training season, predict that season, score log loss. The candidate with the
lowest mean validation log loss wins. The held-out test season is never
passed in, so it can't influence the choice.
"""
from typing import Callable, Dict, List, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss


def season_forward_folds(train_seasons: List[int], n_folds: int = 3) -> List[Tuple[List[int], int]]:
    seasons = sorted(train_seasons)
    if len(seasons) <= n_folds:
        raise ValueError(f"need more than {n_folds} training seasons for {n_folds} folds")
    return [(seasons[:i], seasons[i]) for i in range(len(seasons) - n_folds, len(seasons))]


def select_model(df: pd.DataFrame, train_seasons: List[int], candidates: Dict[str, Callable],
                 label: str, n_folds: int = 3) -> Tuple[str, pd.DataFrame]:
    """candidates: name -> fit_predict(train_frame, val_frame) returning P(label = 1) for val rows."""
    rows = []
    for fit_seasons, val_season in season_forward_folds(train_seasons, n_folds):
        train = df[df["season"].isin(fit_seasons)]
        val = df[df["season"] == val_season]
        y = val[label].astype(int).to_numpy()
        for name, fit_predict in candidates.items():
            p = np.clip(np.asarray(fit_predict(train, val), dtype=float), 1e-6, 1 - 1e-6)
            rows.append({"candidate": name, "val_season": val_season, "n_val": len(val),
                         "log_loss": float(log_loss(y, p, labels=[0, 1]))})
    table = pd.DataFrame(rows)
    best = table.groupby("candidate")["log_loss"].mean().idxmin()
    return best, table
