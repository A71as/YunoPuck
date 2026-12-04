"""T4.2/T4.3: data-quality checks on the warehouse, results table, Discord alert on failure."""
import json
from datetime import timedelta

import pytest

from conftest import PBP, pbp_for

SEASON = "20262027"
IDS = [2026020437, 2026020901]


@pytest.fixture
def wh(tmp_path, lake):
    from yunopuck.warehouse import Warehouse
    for i in IDS:
        lake.put_json(lake.play_by_play_key(SEASON, i), pbp_for(i))
    w = Warehouse(str(tmp_path / "wh.duckdb"), lake)
    w.setup()
    w.load_play_by_play()
    yield w
    w.close()


def by_name(results):
    return {r.name: r for r in results}


def now_after_load(wh, hours):
    loaded = wh.query("select max(loaded_at) from raw.play_by_play")[0][0]
    return loaded + timedelta(hours=hours)


def test_all_checks_pass_on_good_fresh_data(wh):
    from yunopuck.quality import run_checks
    results = run_checks(wh.con, now=now_after_load(wh, 1))

    assert {r.status for r in results} == {"pass"}, [(r.name, r.status, r.observed) for r in results]
    assert set(by_name(results)) == {"raw_freshness", "duplicate_games", "games_without_plays",
                                     "schema_required_keys", "schema_new_keys", "shot_missing_coordinates"}


def test_freshness_right_after_a_load_is_near_zero(wh):
    """loaded_at and the check's clock must be in the same timezone (UTC)."""
    from yunopuck.quality import run_checks
    assert by_name(run_checks(wh.con))["raw_freshness"].observed < 0.1


@pytest.mark.parametrize("hours, status", [(1, "pass"), (40, "warn"), (100, "fail")])
def test_freshness(wh, hours, status):
    from yunopuck.quality import run_checks
    assert by_name(run_checks(wh.con, now=now_after_load(wh, hours)))["raw_freshness"].status == status


def insert_raw(wh, game_id, payload):
    wh.con.execute("insert into raw.play_by_play values (?, 20262027, 2, date '2026-12-01', 'NJD', 'SJS', 'OFF', ?, ?, now())",
                   [game_id, f"manual/{game_id}.json", json.dumps(payload)])


def test_missing_required_key_fails_schema_check(wh):
    from yunopuck.quality import run_checks
    broken = pbp_for(2026020999)
    del broken["gameState"]
    insert_raw(wh, 2026020999, broken)

    check = by_name(run_checks(wh.con, now=now_after_load(wh, 1)))["schema_required_keys"]
    assert check.status == "fail" and "gameState" in check.detail


def test_new_top_level_key_warns(wh):
    from yunopuck.quality import run_checks
    insert_raw(wh, 2026020999, pbp_for(2026020999, brandNewField=1))

    check = by_name(run_checks(wh.con, now=now_after_load(wh, 1)))["schema_new_keys"]
    assert check.status == "warn" and "brandNewField" in check.detail


def test_game_without_plays_fails(wh):
    from yunopuck.quality import run_checks
    insert_raw(wh, 2026020999, pbp_for(2026020999, plays=[]))

    assert by_name(run_checks(wh.con, now=now_after_load(wh, 1)))["games_without_plays"].status == "fail"


def test_shots_without_coordinates_fail_above_threshold(wh):
    from yunopuck.quality import run_checks
    plays = [dict(p, details={k: v for k, v in p.get("details", {}).items() if k not in ("xCoord", "yCoord")})
             for p in PBP["plays"]]
    insert_raw(wh, 2026020999, pbp_for(2026020999, plays=plays))  # 1 of 3 games has no coordinates

    check = by_name(run_checks(wh.con, now=now_after_load(wh, 1)))["shot_missing_coordinates"]
    assert check.status == "fail" and check.observed == pytest.approx(1 / 3, abs=0.01)


def test_seasons_before_xg_coverage_do_not_fail_the_coordinate_check(wh):
    """Shot coordinates only exist from 2009-10 (D18); older seasons are reported, not failed."""
    from yunopuck.quality import run_checks
    plays = [dict(p, details={k: v for k, v in p.get("details", {}).items() if k not in ("xCoord", "yCoord")})
             for p in PBP["plays"]]
    wh.con.execute("insert into raw.play_by_play values (?, 20052006, 2, date '2005-10-05', 'ATL', 'PHX', 'OFF', ?, ?, now())",
                   [2005020001, "manual/2005020001.json", json.dumps(pbp_for(2005020001, season=20052006, plays=plays))])

    check = by_name(run_checks(wh.con, now=now_after_load(wh, 1)))["shot_missing_coordinates"]
    assert check.status == "pass" and "from 20092010" in check.detail


def test_coordinate_check_reads_only_the_most_recent_games(wh, monkeypatch):
    """On the server a full rebuild loads every game at once, so "the latest load" was the whole history: unnesting
    every play since 2009 ran DuckDB out of its 2 GB (2026-12-04). The check now reads only the newest games."""
    import yunopuck.quality as dq
    monkeypatch.setattr(dq, "RECENT_GAMES", 2)
    plays = [dict(p, details={k: v for k, v in p.get("details", {}).items() if k not in ("xCoord", "yCoord")})
             for p in PBP["plays"]]
    wh.con.execute("insert into raw.play_by_play values (?, 20262027, 2, date '2026-10-09', 'NJD', 'SJS', 'OFF', ?, ?, now())",
                   [2026020002, "manual/2026020002.json", json.dumps(pbp_for(2026020002, plays=plays))])  # older game

    check = by_name(dq.run_checks(wh.con, now=now_after_load(wh, 1)))["shot_missing_coordinates"]
    assert check.status == "pass" and "latest 2 games" in check.detail


def test_results_are_written_with_a_run_id(wh):
    from yunopuck.quality import run_checks, write_results
    results = run_checks(wh.con, now=now_after_load(wh, 1))

    write_results(wh.con, "run-1", results)
    write_results(wh.con, "run-2", results)

    rows = wh.query("select run_id, count(*) from marts.dq_results group by run_id order by run_id")
    assert rows == [("run-1", len(results)), ("run-2", len(results))]


def test_alert_posts_failed_checks_to_discord(wh):
    from yunopuck.quality import alert, run_checks
    insert_raw(wh, 2026020999, pbp_for(2026020999, plays=[]))
    posts = []

    sent = alert(run_checks(wh.con, now=now_after_load(wh, 1)), "https://discord.test/webhook",
                 post=lambda url, json, timeout: posts.append((url, json)))

    assert sent is True and len(posts) == 1
    assert posts[0][0] == "https://discord.test/webhook"
    assert "games_without_plays" in posts[0][1]["content"]


def test_no_alert_when_everything_passes_or_no_webhook(wh):
    from yunopuck.quality import alert, run_checks
    results = run_checks(wh.con, now=now_after_load(wh, 1))
    posts = []

    assert alert(results, "https://discord.test/webhook", post=lambda *a, **k: posts.append(a)) is False
    failing = [r._replace(status="fail") for r in results[:1]]
    assert alert(failing, None, post=lambda *a, **k: posts.append(a)) is False
    assert posts == []


def test_cli_exits_nonzero_on_failure(tmp_path, lake, wh, caplog):
    import logging
    from yunopuck.quality import main
    caplog.set_level(logging.INFO)  # per-check INFO log lines must be emitted without errors
    insert_raw(wh, 2026020999, pbp_for(2026020999, plays=[]))
    wh.close()

    assert main(["--warehouse", wh.path]) == 1
    assert any(getattr(r, "check", None) == "games_without_plays" for r in caplog.records)
