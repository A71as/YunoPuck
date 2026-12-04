"""
The numbers behind the site's "Our Model" page, written by the pipeline as one JSON file.

The web app can't read the DuckDB warehouse, so the export step writes this summary and the page renders
it. Model numbers come from the selected models' artifacts (``ml/artifacts/*/metrics.json``) through
``metrics.collect``, the same source as ``metrics.md``, so the page and ``metrics.md`` can't disagree.
The forward test is graded only against finished games; with none graded, accuracy is ``None``.
"""
import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Optional

import duckdb

from yunopuck.metrics import collect


def _calibration(artifact_dir: Path) -> list:
    path = artifact_dir / "calibration.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return [{"n": int(r["n"]), "predicted": float(r["mean_predicted"]), "observed": float(r["observed_rate"])}
                for r in csv.DictReader(f)]


def _latest_model(artifacts: Path, name: str) -> Optional[dict]:
    dirs = sorted(artifacts.glob(f"{name}_test_*/metrics.json")) if artifacts.exists() else []
    if not dirs:
        return None
    metrics = json.loads(dirs[-1].read_text(encoding="utf-8"))
    metrics["calibration"] = _calibration(dirs[-1].parent)
    predictions = dirs[-1].parent / "predictions.csv"
    if name == "winprob" and predictions.exists():
        # metrics.json's baseline_home_rate is the training-season home win rate. "Always pick the home
        # team" has to be scored on the held-out season itself to be compared with the model's accuracy.
        with predictions.open(encoding="utf-8", newline="") as f:
            won = [int(r["home_won"]) for r in csv.DictReader(f)]
        metrics["always_home_accuracy"] = sum(won) / len(won) if won else None
    return metrics


def _forward_test(con: duckdb.DuckDBPyConnection) -> dict:
    rows = con.execute("""
        select cast(f.game_date as varchar), f.away_team, f.home_team, f.home_win_prob,
               g.home_score, g.away_score
        from marts.forward_predictions f
        left join marts.fct_games g using (game_id)
        order by f.game_date desc, f.game_id desc""").fetchall()
    graded = [r for r in rows if r[4] is not None]
    correct = sum((r[3] > 0.5) == (r[4] > r[5]) for r in graded)
    recent = [{"game_date": r[0], "away_team": r[1], "home_team": r[2], "home_win_prob": round(r[3], 3),
               "result": None if r[4] is None else {"home_score": r[4], "away_score": r[5],
                                                    "correct": (r[3] > 0.5) == (r[4] > r[5])}}
              for r in rows[:8]]
    return {
        "predicted": len(rows),
        "graded": len(graded),
        "correct": correct,
        "accuracy": correct / len(graded) if graded else None,
        "first_date": min(r[0] for r in rows) if rows else None,
        "recent": recent,
    }


def _dbt_test_count() -> Optional[int]:
    """Tests in dbt's manifest (written by every dbt build), or None before the first build."""
    target = Path(os.getenv("DBT_TARGET_PATH") or Path(__file__).resolve().parents[2] / "dbt" / "yunopuck" / "target")
    try:
        nodes = json.loads((target / "manifest.json").read_text(encoding="utf-8"))["nodes"]
    except (OSError, ValueError, KeyError):
        return None
    return sum(1 for n in nodes.values() if n.get("resource_type") == "test")


def _checks() -> dict:
    from yunopuck.quality import CHECK_NAMES
    dbt_tests = _dbt_test_count()
    return {"quality": len(CHECK_NAMES), "dbt_tests": dbt_tests, "total": len(CHECK_NAMES) + (dbt_tests or 0)}


def build_summary(con: duckdb.DuckDBPyConnection, artifacts) -> dict:
    artifacts = Path(artifacts)
    base = collect(con, artifacts, None)
    seasons = [r[0] for r in base["by_season"]]
    xg = _latest_model(artifacts, "xg")
    if xg and xg.get("baseline_log_loss"):
        xg["improvement_pct"] = round((xg["baseline_log_loss"] - xg["log_loss"]) / xg["baseline_log_loss"] * 100, 1)
    try:
        forward = _forward_test(con)
    except duckdb.CatalogException:          # forecasting hasn't run yet
        forward = {"predicted": 0, "graded": 0, "correct": 0, "accuracy": None, "first_date": None, "recent": []}
    return {
        "generated_at": base["generated_at"],
        "data": {"games": base["games"], "seasons": base["seasons"], "shot_attempts": base["shot_attempts"],
                 "first_season": min(seasons) if seasons else None,
                 "last_season": max(seasons) if seasons else None},
        "quality": [{"check": r[0], "status": r[1]} for r in base["dq"]],
        "checks": _checks(),
        "xg": xg,
        "winprob": _latest_model(artifacts, "winprob"),
        "forward_test": forward,
    }


def write_summary(summary: dict, path) -> None:
    """Write atomically, so the app never reads a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, default=str)
    os.replace(tmp, path)
