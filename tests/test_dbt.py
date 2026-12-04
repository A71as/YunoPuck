"""T3: dbt project builds on DuckDB from raw play-by-play, and its tests catch bad data.

Runs real `dbt build` (dbt-duckdb) against a throwaway warehouse loaded from a
lake of real play-by-play payloads. Slower than the unit tests (~10-20 s).
"""
from pathlib import Path

import pytest

from conftest import PBP, pbp_for

PROJECT = Path(__file__).resolve().parent.parent / "dbt" / "yunopuck"
SEASON = "20262027"
IDS = [2026020437, 2026020901, 2026020902]


def expected_attempts():
    return sum(
        1 for p in PBP["plays"]
        if p["typeDescKey"] in ("goal", "shot-on-goal", "missed-shot")
        and p["periodDescriptor"].get("periodType") != "SO"
        and p.get("details", {}).get("xCoord") is not None
    )


def build(tmp_path, monkeypatch, lake, games):
    from dbt.cli.main import dbtRunner
    from yunopuck.warehouse import Warehouse

    for game_id, payload in games.items():
        lake.put_json(lake.play_by_play_key(SEASON, game_id), payload)
    db = tmp_path / "wh.duckdb"
    wh = Warehouse(str(db), lake)
    wh.setup()
    wh.load_play_by_play()
    wh.close()

    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", str(db))
    result = dbtRunner().invoke([
        "build", "--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT),
        "--target-path", str(tmp_path / "target"), "--log-path", str(tmp_path / "logs"), "--quiet",
    ])
    return result, db


@pytest.mark.slow
def test_dbt_build_succeeds_and_marts_match_the_raw_data(tmp_path, monkeypatch, lake):
    import duckdb
    result, db = build(tmp_path, monkeypatch, lake, {i: pbp_for(i) for i in IDS})

    assert result.success, result.exception
    con = duckdb.connect(str(db))  # same config as dbt-duckdb's in-process connection
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    assert q("select count(*) from marts.fct_games") == 3
    assert q("select count(*) from marts.fct_team_games") == 6
    assert q("select count(*) from marts.fct_shot_attempts") == 3 * expected_attempts()
    assert q("select count(*) from marts.fct_shot_attempts where is_goal") == 3 * (PBP["homeTeam"]["score"] + PBP["awayTeam"]["score"])
    assert q("select min(x_norm) >= -100 and max(x_norm) <= 100 and min(distance) >= 0 from marts.fct_shot_attempts")
    assert q("select count(*) from marts.dim_teams") == 35   # 32 current + ARI, PHX, ATL


@pytest.mark.slow
def test_every_built_column_is_documented(tmp_path, monkeypatch, lake):
    """The data dictionary has no blanks: each column dbt builds has a description in the YAML (T6.1)."""
    import duckdb
    from yunopuck.docs import load_descriptions, undocumented
    result, db = build(tmp_path, monkeypatch, lake, {IDS[0]: pbp_for(IDS[0])})

    assert result.success, result.exception
    assert undocumented(duckdb.connect(str(db)), load_descriptions(PROJECT)) == []


@pytest.mark.slow
def test_older_payloads_build_cleanly(tmp_path, monkeypatch, lake):
    """Pre-2009-10 style data: empty situationCode, no defending side, historical team codes."""
    import duckdb
    old = pbp_for(IDS[1])
    old["homeTeam"]["abbrev"], old["awayTeam"]["abbrev"] = "ATL", "PHX"
    for p in old["plays"]:
        p["situationCode"] = ""
        p.pop("homeTeamDefendingSide", None)
    result, db = build(tmp_path, monkeypatch, lake, {IDS[0]: pbp_for(IDS[0]), IDS[1]: old})

    assert result.success, result.exception
    con = duckdb.connect(str(db))
    states = dict(con.execute("select game_id, count(distinct strength_state) filter (where strength_state = 'unknown') "
                              "from marts.fct_shot_attempts group by game_id").fetchall())
    assert states[IDS[1]] == 1 and states[IDS[0]] == 0


@pytest.mark.slow
def test_incremental_rebuild_replaces_a_corrected_game_completely(tmp_path, monkeypatch, lake):
    import duckdb
    from dbt.cli.main import dbtRunner
    from yunopuck.warehouse import Warehouse

    result, db = build(tmp_path, monkeypatch, lake, {i: pbp_for(i) for i in IDS})
    assert result.success, result.exception

    # The NHL corrects game IDS[0]: only its first 60 plays remain (goals removed, score set to match).
    plays = [p for p in PBP["plays"][:60] if p["typeDescKey"] != "goal"]
    corrected = pbp_for(IDS[0], plays=plays)
    corrected["homeTeam"]["score"] = corrected["awayTeam"]["score"] = 0
    corrected["gameOutcome"] = {"lastPeriodType": "REG"}
    lake.put_json(lake.play_by_play_key(SEASON, IDS[0]), corrected)
    wh = Warehouse(str(db), lake)
    assert wh.load_play_by_play() == {"loaded": 1, "skipped": 2}
    wh.close()

    rerun = dbtRunner().invoke(["run", "--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT),
                                "--target-path", str(tmp_path / "target"), "--log-path", str(tmp_path / "logs"),
                                "--quiet", "--select", "fct_shot_attempts"])
    assert rerun.success, rerun.exception
    want = sum(1 for p in plays if p["typeDescKey"] in ("shot-on-goal", "missed-shot")
               and p.get("details", {}).get("xCoord") is not None)
    con = duckdb.connect(str(db))
    got = con.execute("select count(*) from marts.fct_shot_attempts where game_id = ?", [IDS[0]]).fetchone()[0]
    assert got == want


@pytest.mark.slow
def test_dbt_build_fails_when_goals_do_not_match_the_final_score(tmp_path, monkeypatch, lake):
    bad = pbp_for(IDS[1])
    bad["homeTeam"]["score"] += 1  # a final score the play-by-play can't explain
    result, _ = build(tmp_path, monkeypatch, lake, {IDS[0]: pbp_for(IDS[0]), IDS[1]: bad})

    assert not result.success
    failed = [r.node.name for r in result.result if str(r.status) in ("fail", "error")]
    assert "assert_goals_match_final_score" in failed


@pytest.mark.slow
def test_players_resolve_by_nhl_id_across_games_teams_and_spellings(tmp_path, monkeypatch, lake):
    """T3.2: one row per NHL player id; the latest spelling wins; names normalize for joins; trades split
    a player's season by team; every shooter and goalie is a known player (relationship tests)."""
    import copy
    import duckdb
    early, late, again = pbp_for(IDS[0], gameDate="2026-10-10"), pbp_for(IDS[1], gameDate="2026-11-20"), \
        pbp_for(IDS[2], gameDate="2026-10-12")
    late["rosterSpots"] = copy.deepcopy(late["rosterSpots"])
    moved = late["rosterSpots"][0]
    pid, old_team = moved["playerId"], moved["teamId"]
    moved["teamId"] = late["awayTeam"]["id"] if old_team == late["homeTeam"]["id"] else late["homeTeam"]["id"]
    moved["firstName"], moved["lastName"] = {"default": "Øskar"}, {"default": "Bäck-O'Néil Jr."}
    moved["positionCode"] = "C"
    namesake = late["rosterSpots"][5]    # a different player whose name normalizes to the same key
    namesake["firstName"], namesake["lastName"] = {"default": "Oskar"}, {"default": "Back O'Neil, Jr"}

    result, db = build(tmp_path, monkeypatch, lake, {IDS[0]: early, IDS[1]: late, IDS[2]: again})

    assert result.success, result.exception
    con = duckdb.connect(str(db))
    q = lambda sql, *p: con.execute(sql, list(p)).fetchall()  # noqa: E731
    assert q("select count(*), count(distinct player_id) from marts.dim_players")[0] == \
        (len({s["playerId"] for s in PBP["rosterSpots"]}),) * 2
    assert q("""select full_name, name_normalized, position_code, position_group, games, name_variants, teams
                from marts.dim_players where player_id = ?""", pid) == \
        [("Øskar Bäck-O'Néil Jr.", "oskar back oneil jr", "C", "F", 3, 2, 2)]
    assert sorted(q("""select team_id, games, first_game_date::varchar from marts.fct_player_team_seasons
                       where player_id = ?""", pid)) == sorted([(old_team, 2, "2026-10-10"), (moved["teamId"], 1, "2026-11-20")])
    assert q("select count(*) from marts.fct_player_team_seasons where team is null") == [(0,)]
    # a name alone can't identify these two: flagged, so name-keyed joins must add position/team/season
    assert sorted(q("select player_id from marts.dim_players where name_is_ambiguous")) ==         sorted([(pid,), (namesake["playerId"],)])
