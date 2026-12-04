"""
Generate metrics.md from measured numbers only (warehouse, data-quality results, model artifacts, tests).

    python -m yunopuck.metrics [--tests-passed N]

Anything that can't be measured is written as "not measured yet", never estimated.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import duckdb

NOT_MEASURED = "not measured yet"


def _try(con, sql):
    try:
        return con.execute(sql).fetchall()
    except duckdb.Error:
        return None


def collect(con: duckdb.DuckDBPyConnection, artifacts_dir, tests_passed: Optional[int]) -> dict:
    by_season = _try(con, """
        select g.season, count(*) as games, coalesce(s.attempts, 0) as attempts
        from raw.play_by_play g
        left join (select season, count(*) attempts from marts.fct_shot_attempts group by season) s using (season)
        group by g.season, s.attempts order by g.season""")
    if by_season is None:  # shot mart may not exist yet
        by_season = _try(con, "select season, count(*), null from raw.play_by_play group by season order by season")
    dq = _try(con, """select check_name, status, observed, threshold from marts.dq_results
                      where run_id = (select run_id from marts.dq_results order by checked_at desc limit 1)
                      order by check_name""")
    models = []
    for f in sorted(Path(artifacts_dir).glob("*/metrics.json")) if Path(artifacts_dir).exists() else []:
        models.append(json.loads(f.read_text()))
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "by_season": by_season or [],
        "games": sum(r[1] for r in by_season) if by_season else None,
        "seasons": len(by_season) if by_season else None,
        "shot_attempts": sum(r[2] or 0 for r in by_season) if by_season else None,
        "dq": dq or [],
        "models": models,
        "tests_passed": tests_passed,
    }


def _fmt(v, nd=3):
    if v is None:
        return NOT_MEASURED
    return f"{v:,.{nd}f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)


def render(d: dict) -> str:
    lines = ["# YunoPuck metrics", "",
             f"Generated {d['generated_at']} by `python -m yunopuck.metrics` from the warehouse, data-quality results,",
             "model artifacts and the test run. Nothing here is estimated; missing numbers say so.", "",
             "## Data", "",
             f"- Games in the warehouse: {_fmt(d['games'])} across {_fmt(d['seasons'])} seasons",
             f"- Unblocked shot attempts (xG features): {_fmt(d['shot_attempts'])}", ""]
    if d["by_season"]:
        lines += ["| Season | Games | Shot attempts |", "|---|---|---|"]
        lines += [f"| {s} | {g} | {a if a is not None else NOT_MEASURED} |" for s, g, a in d["by_season"]]
        lines.append("")
    lines += ["## Data quality (latest run)", ""]
    if d["dq"]:
        lines += ["| Check | Status | Observed | Threshold |", "|---|---|---|---|"]
        lines += [f"| {c} | {s} | {o} | {t} |" for c, s, o, t in d["dq"]]
    else:
        lines.append(f"- {NOT_MEASURED}")
    lines += ["", "## Models (held-out season)", ""]
    if d["models"]:
        for m in d["models"]:
            lines.append(f"### {m['model']}: train {', '.join(map(str, m['train_seasons']))} → test {m['test_season']}")
            for k in ("model_type", "train_window", "selected_by", "n_train", "n_test", "log_loss", "baseline_log_loss", "baseline_home_log_loss",
                      "baseline_heuristic_log_loss", "brier", "auc", "accuracy", "baseline_heuristic_accuracy",
                      "goals_total", "xg_total"):
                if k in m:
                    lines.append(f"- {k}: {_fmt(m[k])}")
            lines.append("")
    else:
        lines += [f"- {NOT_MEASURED}", ""]
    lines += ["## Tests", "", f"- Passing tests: {_fmt(d['tests_passed'])}", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write metrics.md from measured numbers")
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    parser.add_argument("--artifacts", default=os.getenv("YUNOPUCK_ARTIFACTS", "ml/artifacts"))
    parser.add_argument("--tests-passed", type=int)
    parser.add_argument("--out", default="metrics.md")
    args = parser.parse_args(argv)
    con = duckdb.connect(args.warehouse, read_only=True)
    try:
        Path(args.out).write_text(render(collect(con, args.artifacts, args.tests_passed)), encoding="utf-8")
    finally:
        con.close()
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
