"""T2.4: land MoneyPuck team and shot files with schema validation, then check their player ids.

Data from MoneyPuck.com (free for non-commercial use, credit required). Fixtures are real rows captured
2026-12-03: the team CSV header + 2 rows, and the shots CSV header + 5 rows (one an empty-net shot)."""
import io
import json
import zipfile

import duckdb
import pytest

from conftest import FIXTURES, http_error

SHOTS_CSV = (FIXTURES / "moneypuck_shots_2026_sample.csv").read_text(encoding="utf-8")
TEAMS_CSV = (FIXTURES / "moneypuck_teams_2025_sample.csv").read_text(encoding="utf-8")


def zipped(name, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, text)
    return buf.getvalue()


def with_season(csv_text, year):
    """The same rows relabelled to another MoneyPuck season (column 'season')."""
    lines = csv_text.splitlines(keepends=True)
    header = lines[0].rstrip("\r\n").split(",")
    i = header.index("season")
    out = [lines[0]]
    for line in lines[1:]:
        cells = line.rstrip("\r\n").split(",")
        cells[i] = str(year)
        out.append(",".join(cells) + "\n")
    return "".join(out)


def shots_zip(year=2026):
    return zipped(f"shots_{year}.csv", with_season(SHOTS_CSV, year))


def teams_csv(year=2025):
    return with_season(TEAMS_CSV, year).encode("utf-8")


class Files:
    """Fake fetch for MoneyPuck URLs: url -> bytes; unknown urls 404."""

    def __init__(self, files, fail=None):
        self.files, self.fail, self.calls = files, fail or {}, []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(url)
        if url in self.fail:
            raise self.fail[url]
        if url not in self.files:
            raise http_error(404)
        return self.files[url]


def urls(year):
    from yunopuck.moneypuck import SHOTS_URL, TEAMS_URL
    return SHOTS_URL.format(year=year), TEAMS_URL.format(year=year)


def files_for(*years):
    out = {}
    for y in years:
        s, t = urls(y)
        out[s], out[t] = shots_zip(y), teams_csv(y)
    return out


def client_for(fetch):
    from yunopuck.moneypuck import MoneyPuckClient
    return MoneyPuckClient(fetch=fetch, min_interval=0)


# ---- seasons and keys ---------------------------------------------------

def test_moneypuck_files_a_season_under_its_start_year(lake):
    from yunopuck.moneypuck import mp_year
    assert mp_year("20252026") == 2025
    assert lake.moneypuck_shots_key("20252026") == "moneypuck/shots/season=20252026/shots_2025.zip"
    assert lake.moneypuck_teams_key("20252026") == "moneypuck/teams/season=20252026/teams.csv"


# ---- validation ---------------------------------------------------------

def test_valid_files_pass_and_report_their_row_count():
    from yunopuck.moneypuck import validate_shots, validate_teams
    assert validate_shots(shots_zip(2026), 2026) == 5
    assert validate_teams(teams_csv(2025), 2025) == 2


def test_shots_missing_a_required_column_are_rejected():
    from yunopuck.moneypuck import SchemaError, validate_shots
    header, rest = SHOTS_CSV.split("\n", 1)
    broken = header.replace("shooterPlayerId", "shooterId") + "\n" + rest
    with pytest.raises(SchemaError, match="shooterPlayerId"):
        validate_shots(zipped("shots_2026.csv", broken), 2026)


def test_shots_from_the_wrong_season_are_rejected():
    from yunopuck.moneypuck import SchemaError, validate_shots
    with pytest.raises(SchemaError, match="season"):
        validate_shots(shots_zip(2025), 2026)


def test_a_zip_must_hold_exactly_one_csv_with_rows():
    from yunopuck.moneypuck import SchemaError, validate_shots
    two = io.BytesIO()
    with zipfile.ZipFile(two, "w") as z:
        z.writestr("a.csv", SHOTS_CSV)
        z.writestr("b.csv", SHOTS_CSV)
    with pytest.raises(SchemaError, match="one CSV"):
        validate_shots(two.getvalue(), 2026)
    with pytest.raises(SchemaError, match="no rows"):
        validate_shots(zipped("shots_2026.csv", SHOTS_CSV.split("\n", 1)[0] + "\n"), 2026)
    with pytest.raises(SchemaError, match="zip"):
        validate_shots(b"<html>blocked</html>", 2026)


def test_teams_missing_a_required_column_are_rejected():
    from yunopuck.moneypuck import SchemaError, validate_teams
    header, rest = TEAMS_CSV.split("\n", 1)
    broken = header.replace("situation", "sit") + "\n" + rest
    with pytest.raises(SchemaError, match="situation"):
        validate_teams(broken.encode(), 2025)


# ---- client -------------------------------------------------------------

def test_client_returns_raw_bytes_after_validating():
    files = files_for(2025)
    client = client_for(Files(files))
    s, t = urls(2025)
    assert client.shots(2025) == files[s]
    assert client.teams(2025) == files[t]


def test_client_spaces_its_requests():
    from yunopuck.moneypuck import MoneyPuckClient
    now, slept = [0.0], []
    client = MoneyPuckClient(fetch=Files(files_for(2025)), min_interval=3.0,
                             clock=lambda: now[0], sleep=lambda s: slept.append(s))
    client.teams(2025)
    client.shots(2025)
    assert slept == [3.0]


# ---- landing ------------------------------------------------------------

def test_land_writes_raw_files_under_season_keys(lake):
    from yunopuck.moneypuck import land_moneypuck
    files = files_for(2024, 2025)
    stats = land_moneypuck(client_for(Files(files)), lake, ["20242025", "20252026"], current="20262027")

    assert stats == {"landed": 4, "skipped": 0, "failed": 0}
    s, t = urls(2025)
    assert lake.fs.cat_file(lake._path(lake.moneypuck_shots_key("20252026"))) == files[s]
    assert lake.fs.cat_file(lake._path(lake.moneypuck_teams_key("20252026"))) == files[t]


def test_past_seasons_are_skipped_but_the_current_season_is_relanded(lake):
    from yunopuck.moneypuck import land_moneypuck
    fetch = Files(files_for(2025, 2026))
    land_moneypuck(client_for(fetch), lake, ["20252026", "20262027"], current="20262027")
    fetch.calls.clear()

    stats = land_moneypuck(client_for(fetch), lake, ["20252026", "20262027"], current="20262027")

    assert stats == {"landed": 2, "skipped": 2, "failed": 0}
    assert sorted(fetch.calls) == sorted(urls(2026))         # MoneyPuck updates the current season nightly


def test_team_files_start_in_2008(lake):
    """MoneyPuck's season team summaries begin with 2008-09; its shots begin with 2007-08."""
    from yunopuck.moneypuck import land_moneypuck
    fetch = Files({urls(2007)[0]: shots_zip(2007)})
    stats = land_moneypuck(client_for(fetch), lake, ["20072008"], current="20262027")
    assert stats == {"landed": 1, "skipped": 0, "failed": 0}
    assert fetch.calls == [urls(2007)[0]]


def test_an_invalid_or_failed_file_is_journaled_and_not_written(lake):
    from yunopuck.moneypuck import land_moneypuck
    files = files_for(2025)
    s, t = urls(2025)
    files[s] = b"<html>blocked</html>"
    stats = land_moneypuck(client_for(Files(files, fail={t: http_error(503)})), lake, ["20252026"],
                           current="20262027")

    assert stats == {"landed": 0, "skipped": 0, "failed": 2}
    assert lake.list("moneypuck/") == []
    journal = [json.loads(x) for x in lake.get_text("_journal/moneypuck.jsonl").splitlines()]
    assert [e["status"] for e in journal] == ["failed", "failed"]
    assert any("zip" in e["error"] for e in journal) and any("503" in e["error"] for e in journal)


def test_pipeline_step_lands_the_current_season_and_fails_on_errors(lake):
    from datetime import date
    from yunopuck import pipeline
    stats = pipeline.land_moneypuck(client=client_for(Files(files_for(2026))), lake=lake, today=date(2026, 12, 3))
    assert stats == {"landed": 2, "skipped": 0, "failed": 0}

    s, _ = urls(2026)
    with pytest.raises(pipeline.MoneyPuckIncomplete):
        pipeline.land_moneypuck(client=client_for(Files(files_for(2026), fail={s: http_error(500)})), lake=lake,
                                today=date(2026, 12, 3))


def test_cli_lands_a_range_of_seasons(lake, monkeypatch, capsys):
    from yunopuck import moneypuck
    fetch = Files(files_for(2024, 2025))
    real = moneypuck.MoneyPuckClient
    monkeypatch.setattr(moneypuck, "MoneyPuckClient", lambda: real(fetch=fetch, min_interval=0))
    moneypuck.main(["--lake", lake.url, "land", "--first", "20242025", "--last", "20252026",
                    "--current", "20262027"])
    assert "'landed': 4" in capsys.readouterr().out


# ---- player id check ----------------------------------------------------

def sample_ids():
    import csv
    rows = list(csv.DictReader(io.StringIO(SHOTS_CSV)))
    return rows


@pytest.fixture
def warehouse(tmp_path):
    """A warehouse with marts.dim_players / marts.fct_games holding every id in the shot sample but one shooter."""
    rows = sample_ids()
    path = str(tmp_path / "wh.duckdb")
    con = duckdb.connect(path)
    con.execute("create schema marts")
    con.execute("create table marts.dim_players (player_id bigint, full_name varchar)")
    con.execute("create table marts.fct_games (game_id bigint, season integer)")
    shooters = sorted({int(r["shooterPlayerId"]) for r in rows})
    goalies = sorted({int(r["goalieIdForShot"]) for r in rows if r["goalieIdForShot"] not in ("", "0")})
    known = [p for p in shooters[1:]] + goalies                 # drop the first shooter on purpose
    con.executemany("insert into marts.dim_players values (?, 'x')", [[p] for p in sorted(set(known))])
    games = sorted({2026 * 1_000_000 + int(r["game_id"]) for r in rows})
    con.executemany("insert into marts.fct_games values (?, 20262027)", [[g] for g in games])
    con.close()
    return path, shooters[0]


def test_id_check_joins_on_nhl_ids_and_full_game_ids(lake, warehouse):
    from yunopuck.moneypuck import check_player_ids
    path, missing_shooter = warehouse
    lake.put_bytes(lake.moneypuck_shots_key("20262027"), shots_zip(2026))

    report = check_player_ids(lake, path, ["20262027"])

    season = report["20262027"]
    assert season["shots"] == 5
    assert season["games_unmatched"] == 0
    assert season["shooters_unmatched"] == [missing_shooter]
    assert season["goalies_unmatched"] == []
    assert season["shots_without_goalie"] == 1       # goalie id 0: empty net (or unrecorded), not an unknown player
