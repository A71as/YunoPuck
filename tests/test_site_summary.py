"""Site revamp: the 'Our Model' page reads a summary the pipeline writes, so its numbers always equal the
model artifacts (the same source as metrics.md) and the live forward test."""
import json

import duckdb
import pytest

XG = {"model": "xg", "model_type": "xgb_d3_lr0.05_n600", "train_seasons": [20222023, 20232024, 20242025],
      "test_season": 20252026, "n_train": 338714, "n_test": 111099, "log_loss": 0.2180, "baseline_log_loss": 0.2490,
      "brier": 0.059, "auc": 0.766, "goals_total": 7578, "xg_total": 7903.6,
      "selected_by": "season-forward validation log loss (3 folds)"}
WIN = {"model": "winprob", "model_type": "logistic", "train_seasons": [20212022, 20222023, 20232024, 20242025],
       "test_season": 20252026, "n_train": 18202, "n_test": 1312, "log_loss": 0.687, "brier": 0.247,
       "accuracy": 0.535, "auc": 0.564, "baseline_home_log_loss": 0.693, "baseline_heuristic_accuracy": 0.529,
       "baseline_home_rate": 0.544, "selected_by": "season-forward validation log loss (3 folds)"}
CALIBRATION = 'bin,n,mean_predicted,observed_rate\n"(0.0, 0.1]",10,0.05,0.04\n"(0.1, 0.2]",12,0.15,0.17\n'


@pytest.fixture
def artifacts(tmp_path):
    for name, metrics in (("xg_test_20252026", XG), ("winprob_test_20252026", WIN)):
        d = tmp_path / "artifacts" / name
        d.mkdir(parents=True)
        (d / "metrics.json").write_text(json.dumps(metrics))
        (d / "calibration.csv").write_text(CALIBRATION)
    # held-out games: the home team won 2 of 4
    (tmp_path / "artifacts" / "winprob_test_20252026" / "predictions.csv").write_text(
        "game_id,game_date,home_team,away_team,home_won,home_win_prob\n"
        "1,2025-10-07,NJD,NYR,1,0.6\n2,2025-10-07,BOS,TOR,0,0.55\n"
        "3,2025-10-08,PIT,PHI,0,0.4\n4,2025-10-08,SEA,VAN,1,0.52\n")
    return tmp_path / "artifacts"


@pytest.fixture
def warehouse(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    con = duckdb.connect(path)
    con.execute("create schema raw; create schema marts")
    con.execute("create table raw.play_by_play (game_id bigint, season integer)")
    con.execute("insert into raw.play_by_play values (1, 20242025), (2, 20242025), (3, 20252026)")
    con.execute("create table marts.fct_shot_attempts (season integer)")
    con.execute("insert into marts.fct_shot_attempts select 20242025 from range(5)")
    con.execute("""create table marts.fct_games (game_id bigint, game_date date, home_abbrev varchar,
                   away_abbrev varchar, home_score integer, away_score integer)""")
    con.execute("""insert into marts.fct_games values
                   (2026020001, '2026-12-01', 'NJD', 'NYR', 4, 2),
                   (2026020002, '2026-12-01', 'BOS', 'TOR', 1, 3)""")
    con.execute("""create table marts.forward_predictions (game_id bigint, game_date date, home_team varchar,
                   away_team varchar, home_win_prob double, model_version varchar, predicted_at timestamp,
                   features varchar)""")
    con.execute("""insert into marts.forward_predictions values
                   (2026020001, '2026-12-01', 'NJD', 'NYR', 0.61, 'v1', '2026-12-01 10:00', null),
                   (2026020002, '2026-12-01', 'BOS', 'TOR', 0.58, 'v1', '2026-12-01 10:00', null),
                   (2026020003, '2026-12-02', 'PIT', 'PHI', 0.52, 'v1', '2026-12-02 10:00', null)""")
    con.close()
    return path


def build(warehouse, artifacts):
    from yunopuck.site_summary import build_summary
    con = duckdb.connect(warehouse, read_only=True)
    try:
        return build_summary(con, artifacts)
    finally:
        con.close()


def test_model_numbers_equal_the_artifacts(warehouse, artifacts):
    s = build(warehouse, artifacts)
    assert s["xg"]["log_loss"] == XG["log_loss"] and s["xg"]["baseline_log_loss"] == XG["baseline_log_loss"]
    assert s["xg"]["improvement_pct"] == pytest.approx(12.4, abs=0.05)      # (0.249 - 0.218) / 0.249
    assert s["xg"]["auc"] == XG["auc"] and s["xg"]["goals_total"] == 7578
    assert s["winprob"]["accuracy"] == WIN["accuracy"]
    assert s["winprob"]["baseline_heuristic_accuracy"] == WIN["baseline_heuristic_accuracy"]
    assert s["winprob"]["baseline_home_rate"] == WIN["baseline_home_rate"]


def test_calibration_bins_are_included_for_the_charts(warehouse, artifacts):
    s = build(warehouse, artifacts)
    assert s["xg"]["calibration"] == [{"n": 10, "predicted": 0.05, "observed": 0.04},
                                      {"n": 12, "predicted": 0.15, "observed": 0.17}]


def test_data_scale_comes_from_the_warehouse(warehouse, artifacts):
    s = build(warehouse, artifacts)
    assert s["data"] == {"games": 3, "seasons": 2, "shot_attempts": 5, "first_season": 20242025,
                         "last_season": 20252026}


def test_forward_test_grades_only_finished_games(warehouse, artifacts):
    ft = build(warehouse, artifacts)["forward_test"]
    assert ft["predicted"] == 3 and ft["graded"] == 2
    assert ft["correct"] == 1                     # NJD 61% and won; BOS 58% but lost
    assert ft["accuracy"] == pytest.approx(0.5)
    assert ft["first_date"] == "2026-12-01"
    latest = ft["recent"][0]
    assert latest["game_date"] == "2026-12-02" and latest["result"] is None   # not played yet


def test_no_graded_games_means_no_accuracy_claim(warehouse, artifacts):
    con = duckdb.connect(warehouse)
    con.execute("delete from marts.fct_games")
    con.close()
    ft = build(warehouse, artifacts)["forward_test"]
    assert ft["graded"] == 0 and ft["accuracy"] is None


def test_missing_artifacts_leave_the_model_sections_empty(warehouse, tmp_path):
    s = build(warehouse, tmp_path / "nowhere")
    assert s["xg"] is None and s["winprob"] is None and s["data"]["games"] == 3


def test_pipeline_step_writes_the_summary_file(warehouse, artifacts, tmp_path, monkeypatch):
    from yunopuck import pipeline
    out = tmp_path / "site" / "model_summary.json"
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(out))
    pipeline.export_model_summary(warehouse=warehouse, artifacts=str(artifacts))
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["xg"]["log_loss"] == XG["log_loss"] and "generated_at" in written


def test_always_home_baseline_is_measured_on_the_test_season(warehouse, artifacts):
    """metrics.json's baseline_home_rate is the *training* home win rate; the page needs the test-season one."""
    s = build(warehouse, artifacts)
    assert s["winprob"]["always_home_accuracy"] == pytest.approx(0.5)


def test_summary_defaults_next_to_the_warehouse(tmp_path, monkeypatch):
    """The Compose stack mounts the repo read-only and keeps the warehouse in a volume (YUNOPUCK_WAREHOUSE),
    so the summary must default to the warehouse's folder, not <repo>/warehouse."""
    import site_pages
    from yunopuck import pipeline

    monkeypatch.delenv("YUNOPUCK_MODEL_SUMMARY", raising=False)
    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", str(tmp_path / "data" / "yunopuck.duckdb"))
    expected = str(tmp_path / "data" / "model_summary.json")
    assert pipeline.model_summary_path() == expected
    assert str(site_pages.summary_path()) == expected
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", "")          # an empty line copied from .env.example
    assert pipeline.model_summary_path() == expected
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "elsewhere.json"))
    assert pipeline.model_summary_path() == str(tmp_path / "elsewhere.json")
    assert str(site_pages.summary_path()) == str(tmp_path / "elsewhere.json")


def _app_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_pipeline_step_also_serves_the_summary_in_the_app_database(warehouse, artifacts, tmp_path, monkeypatch):
    """T4.5 / decision Q6: the app reads a served table, not a file the Docker image doesn't contain.
    Re-running the step replaces the one row (idempotent)."""
    import database
    from yunopuck import pipeline
    monkeypatch.setenv("YUNOPUCK_MODEL_SUMMARY", str(tmp_path / "model_summary.json"))
    Session = _app_db(tmp_path)
    pipeline.export_model_summary(warehouse=warehouse, artifacts=str(artifacts), session_factory=Session)
    pipeline.export_model_summary(warehouse=warehouse, artifacts=str(artifacts), session_factory=Session)
    with Session() as s:
        rows = s.query(database.ModelSummary).all()
    assert len(rows) == 1
    assert json.loads(rows[0].payload)["xg"]["log_loss"] == XG["log_loss"]
    assert (tmp_path / "model_summary.json").exists()          # the file stays as a fallback


def test_check_count_comes_from_the_pipeline_even_before_a_quality_run(warehouse, artifacts, tmp_path, monkeypatch):
    """The live page said "0 automated checks": it counted rows of the last quality run, and the server's
    warehouse had none yet. The count is the checks the pipeline defines plus the dbt tests it builds."""
    from yunopuck.quality import CHECK_NAMES
    from yunopuck.site_summary import build_summary
    target = tmp_path / "dbt_target"
    target.mkdir()
    nodes = {f"test.yunopuck.t{i}": {"resource_type": "test"} for i in range(40)}
    nodes["model.yunopuck.m"] = {"resource_type": "model"}
    (target / "manifest.json").write_text(json.dumps({"nodes": nodes}))
    monkeypatch.setenv("DBT_TARGET_PATH", str(target))
    con = duckdb.connect(warehouse)
    checks = build_summary(con, artifacts)["checks"]
    con.close()
    assert checks == {"quality": len(CHECK_NAMES), "dbt_tests": 40, "total": len(CHECK_NAMES) + 40}


def test_quality_check_names_match_what_the_run_checks():
    import inspect
    from yunopuck import quality
    source = inspect.getsource(quality.run_checks)
    assert quality.CHECK_NAMES and all(f'"{name}"' in source for name in quality.CHECK_NAMES)
    assert source.count("CheckResult(") == len(quality.CHECK_NAMES)
