"""Trade Block: the dbt models and seeds, built for real on DuckDB from synthetic lake files (no network)."""
import shutil
from pathlib import Path

import duckdb
import pytest

from tb_data import goalies_csv, lines_csv, roster_payload, skaters_csv

REPO = Path(__file__).resolve().parent.parent
SEASON = "20262027"
CONTRACT_HEADER = "player_id,player_name,team_abbrev,position,cap_hit,contract_end_season,expiry_status,signed_season,source_note\n"


def build(tmp_path, monkeypatch, lake, contracts=CONTRACT_HEADER, ceilings="season,cap_ceiling\n"):
    """Copy the dbt project (and a data/ folder holding the given hand-kept CSVs) to tmp, load the lake, dbt build."""
    from dbt.cli.main import dbtRunner
    from yunopuck.warehouse import Warehouse

    root = tmp_path / "repo"
    shutil.copytree(REPO / "dbt" / "yunopuck", root / "dbt" / "yunopuck",
                    ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
    (root / "data").mkdir()
    (root / "data" / "contracts.csv").write_text(contracts, encoding="utf-8")
    (root / "data" / "cap_ceiling.csv").write_text(ceilings, encoding="utf-8")

    lake.put_bytes(lake.moneypuck_skaters_key(SEASON), skaters_csv())
    lake.put_bytes(lake.moneypuck_goalies_key(SEASON), goalies_csv())
    lake.put_bytes(lake.moneypuck_lines_key(SEASON), lines_csv())
    for team in ("NJD", "NYR"):
        lake.put_json(lake.roster_key(SEASON, team), roster_payload(team))
    db = tmp_path / "wh.duckdb"
    wh = Warehouse(str(db), lake)
    wh.setup()
    wh.load_trade_block_sources()
    wh.close()

    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", str(db))
    project = str(root / "dbt" / "yunopuck")
    result = dbtRunner().invoke([
        "build", "--project-dir", project, "--profiles-dir", project, "--select", "tag:trade_block", "teams",
        "--target-path", str(tmp_path / "target"), "--log-path", str(tmp_path / "logs"), "--quiet",
    ])
    return result, db


@pytest.mark.slow
def test_marts_hold_the_impact_metrics_and_empty_contract_seeds_build(tmp_path, monkeypatch, lake):
    result, db = build(tmp_path, monkeypatch, lake)
    assert result.success, result.exception
    con = duckdb.connect(str(db))
    q = lambda sql: con.execute(sql).fetchall()   # noqa: E731

    assert q("select count(*) from marts.contracts") == [(0,)] and q("select count(*) from marts.cap_ceiling") == [(0,)]

    # a forward: on-ice xGF 20 - xGA 18 over 600 minutes = 2 per 600 min = 0.2 per 60
    fwd = q("""select team, position_group, games_played, toi_minutes, points, xg_diff_per60, game_score
               from marts.mart_skater_season_stats where player_id = 101""")[0]
    assert fwd[:5] == ("NJD", "F", 40, 600.0, 23.0) and fwd[5] == pytest.approx(0.2) and fwd[6] == 2.0
    # a traded skater is one row: team rows added up, team = where he played most
    tom = q("select team, games_played, toi_minutes, xg_diff_per60 from marts.mart_skater_season_stats where player_id = 303")[0]
    assert tom[:3] == ("NYR", 30, 450.0) and tom[3] == pytest.approx((13.0 - 9.0) / 450.0 * 60)
    assert q("select count(*) from marts.mart_skater_season_stats where player_id = 101") == [(1,)]   # 'all' only

    g = q("select games_played, save_pct, gsax from marts.mart_goalie_season_stats where player_id = 401")[0]
    assert g[0] == 30 and g[1] == pytest.approx(1 - 62 / 800) and g[2] == pytest.approx(8.0)

    lines = q("select line_type, line_rank, toi_minutes from marts.mart_team_lines where team = 'NJD' order by 1, 2")
    assert lines == [("line", 1, 300.0), ("line", 2, 250.0), ("line", 3, 200.0), ("line", 4, 150.0),
                     ("pairing", 1, 350.0), ("pairing", 2, 290.0), ("pairing", 3, 230.0)]   # the 4on5 row is left out

    h = q("select team, headshot_url, birth_date from marts.mart_player_headshots where player_id = 401")[0]
    assert h[0] == "NJD" and h[1].startswith("https://assets.nhle.com/") and str(h[2]) == "1994-03-03"
    con.close()


@pytest.mark.slow
def test_filled_contract_rows_load_with_their_types(tmp_path, monkeypatch, lake):
    contracts = CONTRACT_HEADER + "101,Fwd01 NJD,NJD,C,5000000,20272028,UFA,20232024,invented test row\n"
    result, db = build(tmp_path, monkeypatch, lake, contracts, "season,cap_ceiling\n20262027,100000000\n")
    assert result.success, result.exception
    con = duckdb.connect(str(db))
    assert con.execute("select player_id, cap_hit, contract_end_season, expiry_status from marts.contracts").fetchall() == [
        (101, 5_000_000.0, 20272028, "UFA")]
    assert con.execute("select season, cap_ceiling from marts.cap_ceiling").fetchall() == [(20262027, 100_000_000.0)]
    con.close()


@pytest.mark.slow
@pytest.mark.parametrize("row", [
    "101,A,NJD,C,5000000,20272028,UNKNOWN,,\n",           # expiry_status not UFA/RFA
    "101,A,NJD,C,-5,20272028,UFA,,\n",                    # negative cap hit
    "101,A,NJD,C,1,20272028,UFA,,\n101,A,NJD,C,2,20272028,RFA,,\n",   # duplicate player_id
    "101,A,ZZZ,C,1,20272028,UFA,,\n",                     # unknown team
])
def test_bad_hand_kept_rows_fail_the_build(tmp_path, monkeypatch, lake, row):
    result, _ = build(tmp_path, monkeypatch, lake, CONTRACT_HEADER + row)
    assert not result.success
