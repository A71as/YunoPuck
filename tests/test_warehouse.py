"""T1.4/T2.5: DuckDB warehouse loads raw files from the lake, idempotent by file, rebuildable."""
from datetime import date

from conftest import PBP, pbp_for

SEASON = "20242025"
IDS = [2024020001, 2024020002, 2024020003]


def land(lake, game_id, **overrides):
    lake.put_json(lake.play_by_play_key(SEASON, game_id), pbp_for(game_id, season=20242025, **overrides))


def warehouse(tmp_path, lake, name="wh.duckdb"):
    from yunopuck.warehouse import Warehouse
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


def test_rebuild_reloads_the_lake_but_keeps_the_forward_test(tmp_path, lake):
    """`rebuild` recreates everything derivable from the lake, but forward predictions (made before the
    games, so they can't be regenerated) and the model-metrics log survive it."""
    import duckdb
    from yunopuck.warehouse import rebuild
    for i in IDS:
        land(lake, i)
    path = str(tmp_path / "wh.duckdb")
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()
    wh.con.execute("create table marts.forward_predictions as select 2026020500::bigint game_id, 0.61::double home_win_prob")
    wh.con.execute("create table marts.ml_metrics as select 'winprob' model, 'log_loss' metric, 0.68::double value")
    wh.con.execute("create table marts.shot_xg as select 1 game_id")       # derivable: rebuilt by score_shots
    wh.close()

    assert rebuild(path, lake) == {"loaded": 3, "skipped": 0, "kept": {"forward_predictions": 1, "ml_metrics": 1}}

    con = duckdb.connect(path)
    assert con.execute("select game_id, home_win_prob from marts.forward_predictions").fetchall() == [(2026020500, 0.61)]
    assert con.execute("select count(*) from marts.ml_metrics").fetchone()[0] == 1
    assert con.execute("select count(*) from information_schema.tables where table_name = 'shot_xg'").fetchone()[0] == 0
    assert con.execute("select count(*) from raw.play_by_play").fetchone()[0] == 3


def test_rebuild_without_an_existing_warehouse(tmp_path, lake):
    from yunopuck.warehouse import rebuild
    land(lake, IDS[0])
    assert rebuild(str(tmp_path / "new.duckdb"), lake) == {"loaded": 1, "skipped": 0, "kept": {}}


def test_a_failed_rebuild_leaves_the_old_warehouse_intact(tmp_path, lake):
    import duckdb
    import pytest
    from yunopuck.warehouse import rebuild
    land(lake, IDS[0])
    path = str(tmp_path / "wh.duckdb")
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()
    wh.con.execute("create table marts.forward_predictions as select 2026020500::bigint game_id, 0.61::double home_win_prob")
    wh.close()
    lake.put_bytes(lake.play_by_play_key(SEASON, IDS[1]), b"{not json")   # breaks the reload

    with pytest.raises(Exception):
        rebuild(path, lake)

    con = duckdb.connect(path)
    assert con.execute("select count(*) from marts.forward_predictions").fetchone()[0] == 1
    assert con.execute("select count(*) from raw.play_by_play").fetchone()[0] == 1


# ---- plays and roster spots, one row each (server first boot, 2026-12-04) ----------------------------------------
# dbt unnested every game's JSON lists in one pass and ran out of memory at 2 GB on the 4 GB server. The loader now
# splits the lists into one row per play and per roster spot, a batch of games at a time, so nothing downstream
# holds whole games in memory.

N_PLAYS, N_SPOTS = len(PBP["plays"]), len(PBP["rosterSpots"])


def test_loading_splits_plays_and_roster_spots_into_rows(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    assert wh.load_play_by_play() == {"loaded": 3, "skipped": 0}
    assert wh.query("select count(*), count(distinct game_id) from raw.plays")[0] == (3 * N_PLAYS, 3)
    assert wh.query("select count(*) from raw.roster_spots")[0][0] == 3 * N_SPOTS
    first = wh.query("select play->>'$.eventId' from raw.plays where game_id = ? limit 1", [IDS[0]])[0][0]
    assert first is not None


def test_a_reloaded_game_replaces_its_rows(tmp_path, lake):
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()
    land(lake, IDS[0], gameState="FINAL", plays=PBP["plays"][:10])
    wh.load_play_by_play()
    counts = dict(wh.query("select game_id, count(*) from raw.plays group by game_id"))
    assert counts == {IDS[0]: 10, IDS[1]: N_PLAYS, IDS[2]: N_PLAYS}
    assert wh.load_play_by_play() == {"loaded": 0, "skipped": 3}
    assert wh.query("select count(*) from raw.plays")[0][0] == 10 + 2 * N_PLAYS     # nothing added twice


def test_a_warehouse_loaded_before_the_split_is_backfilled_in_batches(tmp_path, lake):
    """The server's warehouse already holds every game: the next load splits them all, a few games at a time."""
    ids = [2024020001 + i for i in range(5)]
    for i in ids:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()
    wh.con.execute("delete from raw.plays; delete from raw.roster_spots; delete from raw.split_games")

    assert wh.split_lists(batch_size=2) == 5
    assert wh.query("select count(distinct game_id) from raw.plays")[0][0] == 5
    assert wh.split_lists(batch_size=2) == 0


def test_splitting_fits_where_unnesting_every_game_does_not(tmp_path, lake):
    """The server's failure in miniature: under one memory cap, unnesting all 200 games at once runs out of memory
    (as dbt did with 24,880 games at 2 GB), while splitting them 10 at a time fits."""
    import duckdb
    import pytest
    ids = [2024020001 + i for i in range(200)]
    for i in ids:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play(batch_size=50)
    wh.con.execute("delete from raw.plays; delete from raw.roster_spots; delete from raw.split_games")
    wh.con.execute("set memory_limit = '128MB'")
    wh.con.execute("set threads = 1")
    with pytest.raises(duckdb.OutOfMemoryException):
        wh.query("""select count(play->>'$.eventId') from (
                        select unnest(cast(payload->'$.plays' as json[])) as play from raw.play_by_play)""")
    assert wh.split_lists(batch_size=10) == 200
    assert wh.query("select count(*) from raw.plays")[0][0] == 200 * N_PLAYS


def test_staging_reads_the_split_rows_instead_of_unnesting_games():
    from pathlib import Path
    staging = Path(__file__).resolve().parents[1] / "dbt" / "yunopuck" / "models" / "staging"
    for name, source in (("stg_plays", "plays"), ("stg_roster_spots", "roster_spots")):
        sql = (staging / f"{name}.sql").read_text(encoding="utf-8")
        assert "unnest" not in sql and f"source('raw', '{source}')" in sql, name


def test_each_game_gets_a_small_summary_without_the_two_lists(tmp_path, lake):
    """Pulling a dozen fields out of every whole payload (~140 KB each) ran out of memory at 1.5 GB even on two
    threads. raw.games keeps each payload minus plays and rosterSpots (~1.4 KB), and stg_games reads that."""
    from pathlib import Path
    for i in IDS:
        land(lake, i)
    wh = warehouse(tmp_path, lake)
    wh.load_play_by_play()
    rows = wh.query("select game_id, game->>'$.homeTeam.abbrev', json_keys(game) from raw.games order by game_id")
    assert [r[0] for r in rows] == IDS and rows[0][1] == PBP["homeTeam"]["abbrev"]
    assert "plays" not in rows[0][2] and "rosterSpots" not in rows[0][2] and "homeTeam" in rows[0][2]
    sql = (Path(__file__).resolve().parents[1] / "dbt" / "yunopuck" / "models" / "staging" / "stg_games.sql").read_text(
        encoding="utf-8")
    assert "source('raw', 'games')" in sql and "payload" not in sql
