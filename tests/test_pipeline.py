"""T4.1/T4.3: the steps the Airflow DAGs run, tested without Airflow."""
import subprocess
from datetime import date
from types import SimpleNamespace

import pytest

from conftest import FakeNHL, pbp_for


@pytest.mark.parametrize("today, season", [
    (date(2026, 12, 2), "20262027"),
    (date(2026, 9, 29), "20262027"),   # this season opened Sep 29
    (date(2027, 4, 10), "20262027"),
    (date(2026, 7, 1), "20252026"),    # offseason: the latest season is the one that ended
])
def test_current_season(today, season):
    from yunopuck.pipeline import current_season
    assert current_season(today) == season


def test_land_defaults_to_the_current_season(lake):
    from yunopuck.nhl import NHLClient
    from yunopuck.pipeline import land
    first = 2026020001
    client = NHLClient(fetch=FakeNHL({first: pbp_for(first, season=20262027)}), min_interval=0)

    stats = land(client=client, lake=lake, today=date(2026, 12, 2))

    assert stats["landed"] == 1
    assert lake.exists(lake.play_by_play_key("20262027", first))


def test_dbt_build_runs_dbt_against_the_warehouse(tmp_path):
    from yunopuck.pipeline import dbt_build
    calls = []

    def run(cmd, env, check, cwd):
        calls.append((cmd, env["YUNOPUCK_WAREHOUSE"], check))
        return subprocess.CompletedProcess(cmd, 0)

    dbt_build(run=run, dbt="dbt", project_dir="/repo/dbt/yunopuck", warehouse="/data/wh.duckdb")

    cmd, warehouse, check = calls[0]
    assert cmd == ["dbt", "build", "--project-dir", "/repo/dbt/yunopuck", "--profiles-dir", "/repo/dbt/yunopuck"]
    assert warehouse == "/data/wh.duckdb" and check is True


def test_quality_step_fails_the_task_and_alerts(tmp_path, lake):
    from yunopuck.pipeline import DataQualityFailed, quality
    from yunopuck.warehouse import Warehouse
    lake.put_json(lake.play_by_play_key("20262027", 2026020001), pbp_for(2026020001, plays=[]))
    wh = Warehouse(str(tmp_path / "wh.duckdb"), lake)
    wh.setup()
    wh.load_play_by_play()
    wh.close()
    posts = []

    with pytest.raises(DataQualityFailed, match="games_without_plays"):
        quality(warehouse=str(tmp_path / "wh.duckdb"), webhook="https://discord.test/hook",
                post=lambda url, json, timeout: posts.append(json))

    assert len(posts) == 1


def test_upcoming_games_from_the_score_feed():
    import json
    from conftest import FIXTURES
    from yunopuck.nhl import NHLClient
    feed = json.loads((FIXTURES / "score_2026-12-01.json").read_text(encoding="utf-8"))
    feed["games"][0]["gameState"] = "FUT"           # one game not played yet
    client = NHLClient(fetch=lambda url, timeout=None: feed, min_interval=0)

    up = client.upcoming_games(date(2026, 12, 1))

    assert list(up["game_id"]) == [feed["games"][0]["id"]]
    assert up.iloc[0]["home_team"] == feed["games"][0]["homeTeam"]["abbrev"]


def test_model_steps_skip_cleanly_without_a_trained_model(tmp_path):
    from yunopuck.pipeline import forecast, score
    assert score(warehouse=str(tmp_path / "wh.duckdb"), artifacts=str(tmp_path / "none")) == "skipped: no xG model"
    assert forecast(warehouse=str(tmp_path / "wh.duckdb"), artifacts=str(tmp_path / "none")) == \
        "skipped: no win-probability model"


def test_daily_scoring_is_out_of_fold(tmp_path):
    """The daily score step must not reintroduce in-sample xG: every season is scored by earlier seasons' model."""
    import json
    import duckdb
    from test_xg import synthetic_shots
    from yunopuck.pipeline import score
    shots = synthetic_shots(n_per_season=150, seasons=(20212022, 20222023, 20232024))
    shots["game_id"] = shots["season"] * 1000 + (shots.index % 150) // 30
    shots["event_id"], shots["is_home"], shots["game_type"] = shots.index + 1, shots.index % 2 == 0, 2
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    con.execute("create schema marts")
    con.register("s", shots)
    con.execute("create table marts.fct_shot_attempts as select * from s")
    con.execute("create table marts.fct_games as select distinct game_id, 'NJD' home_abbrev, 'NYR' away_abbrev from s")
    con.close()
    art = tmp_path / "artifacts" / "xg_test_20232024"
    art.mkdir(parents=True)
    (art / "model.pkl").write_bytes(b"unused")
    (art / "metrics.json").write_text(json.dumps({"model_type": "logistic_spline", "train_window": 1}))

    msg = score(warehouse=str(tmp_path / "wh.duckdb"), artifacts=str(tmp_path / "artifacts"))

    assert msg.startswith("scored out-of-fold")
    con = duckdb.connect(str(tmp_path / "wh.duckdb"))
    assert con.execute("select min(model_version) from marts.shot_xg").fetchone()[0].startswith("oof_")


def test_failure_callback_posts_dag_task_and_error():
    from yunopuck.pipeline import notify_failure
    posts = []
    context = {
        "dag": SimpleNamespace(dag_id="yunopuck_daily"),
        "task_instance": SimpleNamespace(task_id="load_warehouse", try_number=2, log_url="http://airflow/log"),
        "logical_date": "2026-12-02T09:00:00+00:00",
        "exception": RuntimeError("disk full"),
    }

    assert notify_failure(context, webhook="https://discord.test/hook",
                          post=lambda url, json, timeout: posts.append(json)) is True
    text = posts[0]["content"]
    assert "yunopuck_daily" in text and "load_warehouse" in text and "disk full" in text


def test_failure_callback_without_webhook_does_nothing():
    from yunopuck.pipeline import notify_failure
    assert notify_failure({"dag": SimpleNamespace(dag_id="d"), "task_instance": SimpleNamespace(task_id="t")},
                          webhook=None, post=lambda *a, **k: pytest.fail("should not post")) is False


def test_dbt_build_runs_outside_the_repo_so_dbt_never_reads_the_env_file():
    """dbt's CLI calls load_dotenv(find_dotenv(usecwd=True)) on import: it walks up from the working directory and
    loads the first .env it finds. Run from the repo, that is the server's secrets file (root-only, mode 600), which
    the airflow user can't read: first boot failed with PermissionError on /opt/yunopuck/.env (2026-12-04)."""
    from pathlib import Path
    from yunopuck.pipeline import REPO, dbt_build
    seen = {}

    def run(cmd, env, check, cwd):
        seen["cwd"] = Path(cwd).resolve()
        return subprocess.CompletedProcess(cmd, 0)

    dbt_build(run=run, dbt="dbt", project_dir=str(REPO / "dbt" / "yunopuck"), warehouse="/data/wh.duckdb")
    cwd = seen["cwd"]
    assert REPO.resolve() not in (cwd, *cwd.parents)
    assert not any((d / ".env").exists() for d in (cwd, *cwd.parents))
