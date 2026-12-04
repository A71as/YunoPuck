"""Trade Block: the pipeline copies the marts into the app database's trade_block_* tables (the app can't read DuckDB)."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from test_trade_block_dbt import CONTRACT_HEADER, build

# Invented contracts for the test only (the real data/contracts.csv is hand-kept and ships empty).
CONTRACTS = CONTRACT_HEADER + "".join([
    "101,Fwd01 NJD,NJD,C,5000000,20262027,UFA,20232024,invented\n",
    "112,Ned Last,NJD,L,1000000,20262027,RFA,20242025,invented\n",
    "301,Cara Bee,NYR,C,7000000,20272028,UFA,20222023,invented\n",
    "401,Gus NJD,NJD,G,4000000,20282029,UFA,20232024,invented\n",
    "402,Hal NJD,NJD,G,2000000,20292030,RFA,20252026,invented\n",
    "999,Contract Only,NJD,R,3000000,20262027,RFA,20242025,invented\n",
])
CEILINGS = "season,cap_ceiling\n20262027,100000000\n20272028,105000000\n"


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory):
    from yunopuck.lake import Lake
    tmp = tmp_path_factory.mktemp("tb_export")
    with pytest.MonkeyPatch.context() as mp:
        result, db = build(tmp, mp, Lake(str(tmp / "lake")), CONTRACTS, CEILINGS)
    assert result.success, result.exception
    # dbt keeps its in-process DuckDB connection open (read-write); close it, as the pipeline's separate process would
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager
    if DuckDBConnectionManager._ENV is not None:
        DuckDBConnectionManager._ENV.close()
        DuckDBConnectionManager._ENV = None
    return str(db)


@pytest.fixture
def session_factory(tmp_path):
    import database
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_export_fills_the_app_tables(warehouse, session_factory):
    import database
    from yunopuck import pipeline
    stats = pipeline.export_trade_block(warehouse=warehouse, session_factory=session_factory)
    assert stats == {"season": 20262027, "players": 25, "lines": 7, "caps": 2, "contracts": 6}

    s = session_factory()
    meta = s.get(database.TradeBlockMeta, 1)
    assert (meta.season, meta.contracts_loaded) == (20262027, 6)

    p = s.get(database.TradeBlockPlayer, 101)
    assert (p.team, p.position_group, p.cap_hit, p.contract_end_season, p.expiry_status) == ("NJD", "F", 5_000_000, 20262027, "UFA")
    assert p.headshot_url.startswith("https://assets.nhle.com/") and p.birth_date == "1998-05-17"
    assert p.xg_diff_per60 == pytest.approx(0.2) and p.game_score == 2.0 and p.games_played == 40

    tom = s.get(database.TradeBlockPlayer, 303)
    assert tom.team == "NYR" and tom.cap_hit is None            # traded: one row, no contract on file
    goalie = s.get(database.TradeBlockPlayer, 401)
    assert goalie.position_group == "G" and goalie.gsax == pytest.approx(8.0) and goalie.save_pct == pytest.approx(1 - 62 / 800)
    ghost = s.get(database.TradeBlockPlayer, 999)               # has a contract but no stats or roster spot
    assert ghost.cap_hit == 3_000_000 and ghost.games_played is None and ghost.headshot_url is None

    line1 = s.get(database.TradeBlockLine, ("NJD", "line", 1))
    assert json.loads(line1.player_ids) == [101, 102, 103] and json.loads(line1.player_names)[0] == "Fwd01 NJD"
    pair1 = s.get(database.TradeBlockLine, ("NJD", "pairing", 1))
    assert json.loads(pair1.player_ids) == [201, 202] and pair1.toi_minutes == 350.0
    assert s.get(database.TradeBlockCap, 20272028).cap_ceiling == 105_000_000
    s.close()


def test_export_is_idempotent_and_replaces_rows(warehouse, session_factory):
    import database
    from yunopuck import pipeline
    first = pipeline.export_trade_block(warehouse=warehouse, session_factory=session_factory)
    s = session_factory()
    s.add(database.TradeBlockPlayer(player_id=5, player_name="Stale Row", team="NJD", position_group="F"))
    s.commit()
    s.close()
    assert pipeline.export_trade_block(warehouse=warehouse, session_factory=session_factory) == first
    s = session_factory()
    assert s.query(database.TradeBlockPlayer).count() == 25 and s.get(database.TradeBlockPlayer, 5) is None
    s.close()


def test_a_warehouse_without_the_marts_exports_nothing(tmp_path, session_factory):
    import duckdb
    from yunopuck import pipeline
    path = str(tmp_path / "empty.duckdb")
    duckdb.connect(path).close()
    assert pipeline.export_trade_block(warehouse=path, session_factory=session_factory)["players"] == 0
