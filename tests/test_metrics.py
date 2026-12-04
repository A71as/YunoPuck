"""T6.2: metrics.md is generated from measured numbers only."""
import json

import duckdb


def make_warehouse(tmp_path):
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema raw; create schema marts")
    con.execute("""create table raw.play_by_play as select * from (values
        (2024020001, 20242025, 2), (2024020002, 20242025, 2), (2025020001, 20252026, 2)) t(game_id, season, game_type)""")
    con.execute("""create table marts.fct_shot_attempts as select * from (values
        (2024020001, 20242025, true), (2024020001, 20242025, false), (2025020001, 20252026, false)) t(game_id, season, is_goal)""")
    con.execute("""create table marts.dq_results as select * from (values
        ('r1', 'raw_freshness', 'pass', 1.0, 'x', '', timestamp '2026-12-02 10:00:00'),
        ('r1', 'duplicate_games', 'pass', 0.0, '0', '', timestamp '2026-12-02 10:00:00')
    ) t(run_id, check_name, status, observed, threshold, detail, checked_at)""")
    return con


def test_metrics_markdown_contains_measured_counts(tmp_path):
    from yunopuck.metrics import collect, render
    con = make_warehouse(tmp_path)
    art = tmp_path / "artifacts" / "xg_test_20252026"
    art.mkdir(parents=True)
    (art / "metrics.json").write_text(json.dumps({"model": "xg", "test_season": 20252026, "train_seasons": [20242025],
                                                   "n_train": 2, "n_test": 1, "log_loss": 0.2, "baseline_log_loss": 0.25,
                                                   "auc": 0.77, "brier": 0.05, "xg_total": 1.1, "goals_total": 1}))

    data = collect(con, tmp_path / "artifacts", tests_passed=123)
    md = render(data)

    assert data["games"] == 3 and data["seasons"] == 2 and data["shot_attempts"] == 3
    assert "| 20242025 | 2 | 2 |" in md          # season, games, shot attempts
    assert "123" in md and "0.770" in md
    assert "raw_freshness" in md


def test_missing_tables_are_reported_not_invented(tmp_path):
    from yunopuck.metrics import collect, render
    con = duckdb.connect(str(tmp_path / "empty.duckdb"))

    md = render(collect(con, tmp_path / "nothing", tests_passed=None))

    assert "not measured yet" in md
