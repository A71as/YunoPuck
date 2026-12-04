"""Trade Block: land MoneyPuck's season skaters, goalies and lines files (data from MoneyPuck.com, credit required)."""
import json

import pytest

from conftest import http_error
from tb_data import PlayerFiles, goalies_csv, lines_csv, skaters_csv


def client_for(fetch):
    from yunopuck.moneypuck import MoneyPuckClient
    return MoneyPuckClient(fetch=fetch, min_interval=0)


def test_keys_follow_the_season_layout(lake):
    assert lake.moneypuck_skaters_key("20262027") == "moneypuck/skaters/season=20262027/skaters.csv"
    assert lake.moneypuck_goalies_key("20262027") == "moneypuck/goalies/season=20262027/goalies.csv"
    assert lake.moneypuck_lines_key("20262027") == "moneypuck/lines/season=20262027/lines.csv"


def test_urls_are_the_files_listed_on_moneypucks_data_page():
    from yunopuck.moneypuck import GOALIES_URL, LINES_URL, SKATERS_URL
    assert SKATERS_URL.format(year=2026) == "https://moneypuck.com/moneypuck/playerData/seasonSummary/2026/regular/skaters.csv"
    assert GOALIES_URL.endswith("/{year}/regular/goalies.csv") and LINES_URL.endswith("/{year}/regular/lines.csv")


def test_valid_files_pass_and_report_rows():
    from yunopuck.moneypuck import validate_goalies, validate_lines, validate_skaters
    assert validate_skaters(skaters_csv(), 2026) > 20
    assert validate_goalies(goalies_csv(), 2026) == 4
    assert validate_lines(lines_csv(), 2026) == 8


def test_missing_columns_and_wrong_season_are_rejected():
    from yunopuck.moneypuck import SchemaError, validate_goalies, validate_skaters
    with pytest.raises(SchemaError, match="OnIce_A_xGoals"):
        validate_skaters(skaters_csv().replace(b"OnIce_A_xGoals", b"OnIce_A_x"), 2026)
    with pytest.raises(SchemaError, match="season"):
        validate_goalies(goalies_csv(2025), 2026)
    with pytest.raises(SchemaError, match="no rows"):
        validate_goalies(goalies_csv().split(b"\n")[0] + b"\n", 2026)


def test_client_is_polite_between_requests():
    from yunopuck.moneypuck import MoneyPuckClient
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s

    client = MoneyPuckClient(fetch=PlayerFiles(), min_interval=3.0, clock=lambda: now[0], sleep=sleep)
    client.skaters(2026), client.goalies(2026), client.lines(2026)
    assert slept == [3.0, 3.0]


def test_land_players_stores_files_byte_for_byte_and_relands_only_the_current_season(lake):
    from yunopuck.moneypuck import land_players
    fetch = PlayerFiles(years=(2025, 2026))
    stats = land_players(client_for(fetch), lake, ["20252026", "20262027"], current="20262027")
    assert stats == {"landed": 6, "skipped": 0, "failed": 0}
    assert lake.get_text(lake.moneypuck_skaters_key("20262027")).encode() == skaters_csv(2026)
    before = len(fetch.calls)
    stats = land_players(client_for(fetch), lake, ["20252026", "20262027"], current="20262027")
    assert stats == {"landed": 3, "skipped": 3, "failed": 0}      # finished season skipped, current re-landed
    assert len(fetch.calls) - before == 3


def test_a_failed_file_is_journaled_and_nothing_is_written_for_it(lake):
    from yunopuck.moneypuck import GOALIES_URL, land_players
    fetch = PlayerFiles(fail={GOALIES_URL.format(year=2026): http_error(503)})
    stats = land_players(client_for(fetch), lake, ["20262027"], current="20262027")
    assert stats == {"landed": 2, "skipped": 0, "failed": 1}
    assert not lake.exists(lake.moneypuck_goalies_key("20262027"))
    journal = [json.loads(x) for x in lake.get_text("_journal/moneypuck.jsonl").splitlines()]
    assert [e["status"] for e in journal].count("failed") == 1


def test_pipeline_step_lands_everything_and_fails_on_errors(lake):
    from datetime import date
    from yunopuck import pipeline
    from yunopuck.moneypuck import GOALIES_URL
    from test_moneypuck import Files, files_for
    both = {**files_for(2026), **PlayerFiles().files}
    stats = pipeline.land_moneypuck_all(client=client_for(Files(both)), lake=lake, today=date(2026, 12, 3))
    assert stats == {"landed": 5, "skipped": 0, "failed": 0}
    broken = Files(both, fail={GOALIES_URL.format(year=2026): http_error(500)})
    with pytest.raises(pipeline.MoneyPuckIncomplete):
        pipeline.land_moneypuck_all(client=client_for(broken), lake=lake, today=date(2026, 12, 3))


def test_cli_land_players(lake, monkeypatch, capsys):
    from yunopuck import moneypuck
    fetch = PlayerFiles(years=(2026,))
    real = moneypuck.MoneyPuckClient
    monkeypatch.setattr(moneypuck, "MoneyPuckClient", lambda: real(fetch=fetch, min_interval=0))
    moneypuck.main(["--lake", lake.url, "land-players", "--current", "20262027"])
    assert "'landed': 3" in capsys.readouterr().out
