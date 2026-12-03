"""T1.4/T2.5: DuckDB warehouse loads raw files from the lake, idempotent by file, rebuildable."""
from datetime import date

from conftest import PBP, pbp_for

SEASON = "20242025"
IDS = [2024020001, 2024020002, 2024020003]


def land(lake, game_id, **overrides):
    lake.put_json(lake.play_by_play_key(SEASON, game_id), pbp_for(game_id, season=20242025, **overrides))


def warehouse(tmp_path, lake, name="wh.duckdb"):
    from puckiq.warehouse import Warehouse
    wh = Warehouse(str(tmp_path / name), lake)
    wh.setup()
    return wh


def test_load_play_by_play_inserts_one_row_per_game(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)

    assert wh.load_play_by_play() == {"loaded": 3, "skipped": 0}
    rows = wh.query("select game_id, season, game_date, home_abbrev, away_abbrev from raw.play_by_play order by game_id")
    assert [r[0] for r in rows] == IDS
    assert rows[0][1:] == (20242025, date.fromisoformat(PBP["gameDate"]), "NJD", "SJS")


def test_reloading_unchanged_files_is_a_no_op(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()

    assert wh.load_play_by_play() == {"loaded": 0, "skipped": 3}
    assert wh.query("select count(*) from raw.play_by_play")[0][0] == 3
    assert wh.query("select count(*) from raw.load_manifest")[0][0] == 3


def test_a_changed_file_is_reloaded_in_place(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()

    land(lake, IDS[0], gameState="FINAL", plays=PBP["plays"][:10])  # NHL corrected the game
    assert wh.load_play_by_play() == {"loaded": 1, "skipped": 2}

    n_rows, n_plays = wh.query(
        "select count(*), max(json_array_length(payload->'$.plays')) filter (where game_id = ?) from raw.play_by_play",
        [IDS[0]])[0]
    assert (n_rows, n_plays) == (3, 10)


def test_warehouse_rebuilds_from_the_lake(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    warehouse(tmp_path, lake, "first.duckdb").load_play_by_play()

    rebuilt = warehouse(tmp_path, lake, "rebuilt.duckdb")
    assert rebuilt.load_play_by_play() == {"loaded": 3, "skipped": 0}


def test_loads_in_parallel_batches(tmp_path, lake):
    ids = [2024020001 + n for n in range(7)]
    for i in ids:
        land(lake, i)
    wh = warehouse(tmp_path, lake)

    assert wh.load_play_by_play(batch_size=3, workers=4) == {"loaded": 7, "skipped": 0}
    assert [r[0] for r in wh.query("select game_id from raw.play_by_play order by game_id")] == ids
    assert wh.query("select count(*) from raw.load_manifest")[0][0] == 7
    assert wh.load_play_by_play(batch_size=3, workers=4) == {"loaded": 0, "skipped": 7}


def test_a_bad_file_rolls_back_only_its_batch_and_the_next_run_resumes(tmp_path, lake):
    import pytest
    ids = [2024020001 + n for n in range(6)]
    for i in ids:
        land(lake, i)
    bad_key = lake.play_by_play_key(SEASON, ids[4])
    lake.put_bytes(bad_key, b'{"truncated": ')                       # second batch has a broken file
    wh = warehouse(tmp_path, lake)

    with pytest.raises(Exception):
        wh.load_play_by_play(batch_size=3, workers=2)
    assert wh.query("select count(*) from raw.play_by_play")[0][0] == 3   # first batch committed
    assert wh.query("select count(*) from raw.load_manifest")[0][0] == 3

    land(lake, ids[4])                                                 # file fixed
    assert wh.load_play_by_play(batch_size=3, workers=2) == {"loaded": 3, "skipped": 3}


def test_raw_json_is_queryable(tmp_path, lake):
    land(lake, IDS[0])
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()

    shots = wh.query("""
        select count(*) from raw.play_by_play, unnest(cast(payload->'$.plays' as json[])) as p(play)
        where play->>'$.typeDescKey' = 'shot-on-goal'
    """)[0][0]
    assert shots == sum(1 for p in PBP["plays"] if p["typeDescKey"] == "shot-on-goal")
