"""Team view data: land the NHL team summary, load it with MoneyPuck's team file, build the mart, export to the app DB."""
import shutil
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from tm_data import NHL_SUMMARY, SEASON, NHLStats, teams_csv

REPO = Path(__file__).resolve().parent.parent


def client_for(fetch):
    from yunopuck.nhl import NHLClient
    return NHLClient(fetch=fetch, min_interval=0)


# ---- landing ------------------------------------------------------------------------------------------------------

def test_team_summary_url_and_key(lake):
    fetch = NHLStats()
    client_for(fetch).team_summary(SEASON)
    assert fetch.calls == ["https://api.nhle.com/stats/rest/en/team/summary?cayenneExp=seasonId=20262027%20and%20gameTypeId=2"]
    assert lake.team_summary_key(SEASON) == "nhl/team_summary/season=20262027/team_summary.json"


def test_landing_stores_the_payload_and_overwrites_on_a_rerun(lake):
    from yunopuck import pipeline
    fetch = NHLStats()
    key = pipeline.land_team_stats(season=SEASON, client=client_for(fetch), lake=lake)
    assert key == lake.team_summary_key(SEASON) and lake.get_json(key) == NHL_SUMMARY
    pipeline.land_team_stats(season=SEASON, client=client_for(fetch), lake=lake)
    assert len(fetch.calls) == 2 and lake.list("nhl/team_summary/") == [key]            # one request per run, same key
    assert "team_summary_20262027.jsonl" in " ".join(lake.list("_journal/"))


def test_landing_rejects_a_payload_with_no_teams(lake):
    from yunopuck import pipeline
    with pytest.raises(ValueError, match="no teams"):
        pipeline.land_team_stats(season=SEASON, client=client_for(NHLStats({"data": [], "total": 0})), lake=lake)
    assert lake.list("nhl/team_summary/") == []


def test_the_client_is_polite_between_requests():
    from yunopuck.nhl import NHLClient
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s
    c = NHLClient(fetch=NHLStats(), min_interval=0.5, clock=lambda: now[0], sleep=sleep)
    c.team_summary(SEASON), c.team_summary(SEASON)
    assert slept == [0.5]


# ---- warehouse load -----------------------------------------------------------------------------------------------

@pytest.fixture
def wh(tmp_path, lake):
    from yunopuck.warehouse import Warehouse
    w = Warehouse(str(tmp_path / "wh.duckdb"), lake)
    w.setup()
    yield w
    w.close()


def land_files(lake, csv=None):
    lake.put_json(lake.team_summary_key(SEASON), NHL_SUMMARY)
    lake.put_bytes(lake.moneypuck_teams_key(SEASON), csv or teams_csv())


def test_an_empty_lake_loads_nothing(wh):
    assert wh.load_team_sources() == {"loaded": 0, "skipped": 0}


def test_files_load_into_typed_raw_tables_and_reloads_are_idempotent(wh, lake):
    land_files(lake)
    assert wh.load_team_sources() == {"loaded": 2, "skipped": 0}
    assert wh.load_team_sources() == {"loaded": 0, "skipped": 2}
    rows = {r[0]: r for r in wh.query("""select team, team_name, games_played, wins, losses, ot_losses, points, goals_for,
                                          power_play_pct, penalty_kill_pct from raw.nhl_team_summary""")}
    assert rows["NJD"] == ("NJD", "New Jersey Devils", 30, 20, 8, 2, 42, 100, 0.25, 0.8)
    assert "MTL" in rows and rows["MTL"][1] == "Montréal Canadiens"                      # accent: mapped through teams.py
    mp = wh.query("""select season, situation, games_played, xgoals_for, xgoals_against, shot_attempts_for,
                            shot_attempts_against from raw.moneypuck_teams where team = 'NJD' order by situation""")
    assert mp == [(20262027, "5on5", 30, 60.0, 40.0, 1200.0, 800.0), (20262027, "all", 30, 90.0, 80.0, 1900.0, 1700.0)]
    assert wh.query("select count(*) from raw.moneypuck_teams")[0][0] == 4


def test_a_teams_file_without_the_shot_attempt_columns_still_loads(wh, lake):
    land_files(lake, teams_csv(drop=("shotAttemptsFor", "shotAttemptsAgainst")))
    wh.load_team_sources()
    assert wh.query("select shot_attempts_for, corsi_pct from raw.moneypuck_teams limit 1") == [(None, 0.5)]


def test_dotted_moneypuck_codes_map_to_nhl_codes(wh, lake):
    from tm_data import mp_row
    land_files(lake, teams_csv([mp_row("N.J", "5on5", 30, 60.0, 40.0, 50, 35, 1200, 800)]))
    wh.load_team_sources()
    assert wh.query("select team from raw.moneypuck_teams") == [("NJD",)]


# ---- dbt mart and export ------------------------------------------------------------------------------------------

def build(tmp_path, monkeypatch, lake, csv=None):
    """Copy the dbt project to tmp, load the lake files into a fresh warehouse, `dbt build` the team-stats models."""
    from dbt.cli.main import dbtRunner
    from yunopuck.warehouse import Warehouse

    root = tmp_path / "repo"
    shutil.copytree(REPO / "dbt" / "yunopuck", root / "dbt" / "yunopuck",
                    ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
    (root / "data").mkdir()
    (root / "data" / "contracts.csv").write_text(
        "player_id,player_name,team_abbrev,position,cap_hit,contract_end_season,expiry_status,signed_season,"
        "source_note\n", encoding="utf-8")
    (root / "data" / "cap_ceiling.csv").write_text("season,cap_ceiling\n", encoding="utf-8")
    land_files(lake, csv)
    db = tmp_path / "wh.duckdb"
    wh = Warehouse(str(db), lake)
    wh.setup()
    wh.load_team_sources()
    wh.close()
    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", str(db))
    project = str(root / "dbt" / "yunopuck")
    result = dbtRunner().invoke([
        "build", "--project-dir", project, "--profiles-dir", project, "--select", "tag:team_stats",
        "--target-path", str(tmp_path / "target"), "--log-path", str(tmp_path / "logs"), "--quiet"])
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager
    if DuckDBConnectionManager._ENV is not None:
        DuckDBConnectionManager._ENV.close()
        DuckDBConnectionManager._ENV = None
    return result, str(db)


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory):
    from yunopuck.lake import Lake
    tmp = tmp_path_factory.mktemp("team_stats")
    with pytest.MonkeyPatch.context() as mp:
        result, db = build(tmp, mp, Lake(str(tmp / "lake")))
    assert result.success, result.exception
    return db


@pytest.fixture
def session_factory(tmp_path):
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.mark.slow
def test_mart_joins_the_nhl_totals_with_the_moneypuck_shares(warehouse):
    con = duckdb.connect(warehouse, read_only=True)
    rows = {r[0]: r for r in con.execute("""select team, season, games_played, wins, losses, ot_losses, points,
        goals_for_per_game, xgf_pct_5v5, cf_pct_5v5, power_play_pct, penalty_kill_pct
        from marts.mart_team_season_stats""").fetchall()}
    assert set(rows) == {"NJD", "NYR", "MTL", "OTT"}
    njd = rows["NJD"]
    assert njd[:7] == ("NJD", 20262027, 30, 20, 8, 2, 42) and njd[7] == pytest.approx(100 / 30)
    assert njd[8] == pytest.approx(0.6) and njd[9] == pytest.approx(0.6)               # 60/(60+40); 1200/(1200+800)
    assert njd[10] == pytest.approx(0.25) and njd[11] == pytest.approx(0.8)
    assert rows["NYR"][8] == pytest.approx(0.45) and rows["NYR"][9] == pytest.approx(1000 / 2100)
    assert rows["NYR"][10] == pytest.approx(0.215) and rows["NYR"][11] == pytest.approx(0.78)   # percent-style input
    assert rows["MTL"][8] is None and rows["MTL"][9] is None and rows["MTL"][3] == 12            # NHL only
    assert rows["OTT"][3] is None and rows["OTT"][10] is None and rows["OTT"][8] == pytest.approx(0.5)   # MoneyPuck only


@pytest.mark.slow
def test_export_fills_team_season_stats_and_is_idempotent(warehouse, session_factory):
    import database
    from yunopuck import pipeline
    assert pipeline.export_team_stats(warehouse=warehouse, session_factory=session_factory) == {"season": 20262027, "teams": 4}
    s = session_factory()
    njd = s.get(database.TeamSeasonStats, "NJD")
    assert (njd.wins, njd.points, njd.goals_for) == (20, 42, 100) and njd.xgf_pct_5v5 == pytest.approx(0.6)
    ott = s.get(database.TeamSeasonStats, "OTT")
    assert ott.wins is None and ott.xgf_pct_5v5 == pytest.approx(0.5)                   # missing source stays null
    s.add(database.TeamSeasonStats(team="BOS"))
    s.commit()
    s.close()
    pipeline.export_team_stats(warehouse=warehouse, session_factory=session_factory)
    s = session_factory()
    assert s.query(database.TeamSeasonStats).count() == 4 and s.get(database.TeamSeasonStats, "BOS") is None
    s.close()


def test_a_warehouse_without_the_mart_exports_nothing_and_keeps_the_table(tmp_path, session_factory):
    import database
    from yunopuck import pipeline
    path = str(tmp_path / "empty.duckdb")
    duckdb.connect(path).close()
    s = session_factory()
    s.add(database.TeamSeasonStats(team="NJD", season=20262027, wins=1))
    s.commit()
    s.close()
    assert pipeline.export_team_stats(warehouse=path, session_factory=session_factory) == {"season": None, "teams": 0}
    s = session_factory()
    assert s.get(database.TeamSeasonStats, "NJD").wins == 1
    s.close()


# ---- migration ----------------------------------------------------------------------------------------------------

def test_migration_0005_adds_and_drops_the_table(tmp_path):
    from alembic import command
    from sqlalchemy import inspect
    from test_migrations import _config
    url = f"sqlite:///{tmp_path / 'app.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "0004")
    assert "team_season_stats" not in inspect(create_engine(url)).get_table_names()
    command.upgrade(cfg, "0005")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("team_season_stats")}
    assert {"team", "season", "wins", "points", "xgf_pct_5v5", "cf_pct_5v5", "power_play_pct",
            "penalty_kill_pct"} <= cols
    command.downgrade(cfg, "0004")
    assert "team_season_stats" not in inspect(create_engine(url)).get_table_names()
