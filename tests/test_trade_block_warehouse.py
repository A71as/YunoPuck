"""Trade Block: roster snapshots and MoneyPuck player files load into raw tables, idempotently."""
import pytest

from tb_data import goalies_csv, lines_csv, roster_payload, skaters_csv

SEASON = "20262027"


def land_everything(lake, skaters=None):
    lake.put_bytes(lake.moneypuck_skaters_key(SEASON), skaters or skaters_csv())
    lake.put_bytes(lake.moneypuck_goalies_key(SEASON), goalies_csv())
    lake.put_bytes(lake.moneypuck_lines_key(SEASON), lines_csv())
    for team in ("NJD", "NYR"):
        lake.put_json(lake.roster_key(SEASON, team), roster_payload(team))


@pytest.fixture
def wh(tmp_path, lake):
    from yunopuck.warehouse import Warehouse
    w = Warehouse(str(tmp_path / "wh.duckdb"), lake)
    w.setup()
    yield w
    w.close()


def count(wh, table):
    return wh.query(f"select count(*) from raw.{table}")[0][0]


def test_an_empty_lake_loads_nothing_and_does_not_fail(wh):
    assert wh.load_trade_block_sources() == {"loaded": 0, "skipped": 0}
    assert count(wh, "moneypuck_skaters") == 0


def test_files_load_into_typed_raw_tables(wh, lake):
    land_everything(lake)
    stats = wh.load_trade_block_sources()
    assert stats == {"loaded": 5, "skipped": 0}
    assert count(wh, "nhl_rosters") == 2
    assert count(wh, "moneypuck_goalies") == 4 and count(wh, "moneypuck_lines") == 8
    row = wh.query("""select season, player_id, team, situation, games_played, icetime_seconds, game_score,
                             goals, primary_assists, secondary_assists, onice_xgf, onice_xga
                      from raw.moneypuck_skaters where player_id = 301 and situation = 'all'""")[0]
    assert row == (20262027, 301, "NYR", "all", 30, 450 * 60.0, 3.0, 12, 10, 4, 18.0, 12.0)
    g = wh.query("select xgoals, goals, shots_on_goal from raw.moneypuck_goalies where player_id = 403")[0]
    assert g == (80.0, 70, 790)
    assert wh.query("select count(*) from raw.nhl_rosters where season = 20262027 and team = 'NJD'")[0][0] == 1


def test_reloading_is_idempotent_and_a_changed_file_replaces_its_rows(wh, lake):
    land_everything(lake)
    wh.load_trade_block_sources()
    before = count(wh, "moneypuck_skaters")
    assert wh.load_trade_block_sources() == {"loaded": 0, "skipped": 5}
    assert count(wh, "moneypuck_skaters") == before

    land_everything(lake, skaters=skaters_csv().replace(b"Cara Bee", b"Cara Renamed"))
    assert wh.load_trade_block_sources() == {"loaded": 1, "skipped": 4}
    assert count(wh, "moneypuck_skaters") == before
    assert wh.query("select name from raw.moneypuck_skaters where player_id = 301 and situation = 'all'")[0][0] == "Cara Renamed"
