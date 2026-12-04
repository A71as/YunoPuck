"""T2.2: land standings, rosters and club schedules as raw JSON under deterministic keys.

Fixtures are real API payloads captured once (2026-12-03), trimmed to 3 teams / 3 games."""
import copy
import json
from datetime import date

import pytest
from pydantic import ValidationError

from conftest import FIXTURES, http_error

SEASON = "20252026"
DAY = date(2026, 4, 10)


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


STANDINGS = load("standings_2026-04-10.json")      # UTA, NJD, NYR
ROSTER = load("roster_NJD_20252026.json")
SCHEDULE = load("club_schedule_NJD_20252026.json")
TEAMS = ["NJD", "NYR", "UTA"]


class Router:
    """Fake fetch keyed by API path; unknown paths 404, ``fail`` paths raise."""

    def __init__(self, routes, fail=None):
        self.routes, self.fail, self.calls = routes, fail or {}, []

    def __call__(self, url, params=None, timeout=None):
        path = url.split("/v1", 1)[1]
        self.calls.append(path)
        if path in self.fail:
            raise self.fail[path]
        if path not in self.routes:
            raise http_error(404)
        return copy.deepcopy(self.routes[path])


def routes(standings=STANDINGS, season=SEASON, day=DAY):
    r = {f"/standings/{day.isoformat()}": standings}
    for team in TEAMS:
        r[f"/roster/{team}/{season}"] = ROSTER
        r[f"/club-schedule-season/{team}/{season}"] = SCHEDULE
    return r


def client_for(router):
    from yunopuck.nhl import NHLClient
    return NHLClient(fetch=router, min_interval=0)


def test_snapshot_keys_are_deterministic(lake):
    assert lake.standings_key(SEASON, DAY) == "nhl/standings/season=20252026/date=2026-04-10.json"
    assert lake.roster_key(SEASON, "NJD") == "nhl/roster/season=20252026/team=NJD.json"
    assert lake.schedule_key(SEASON, "NJD") == "nhl/schedule/season=20252026/team=NJD.json"


def test_client_validates_each_snapshot_payload():
    client = client_for(Router(routes()))
    assert client.standings(DAY) == STANDINGS
    assert client.roster("NJD", SEASON) == ROSTER
    assert client.club_schedule("NJD", SEASON) == SCHEDULE

    broken = {k: v for k, v in ROSTER.items() if k != "goalies"}
    with pytest.raises(ValidationError):
        client_for(Router({f"/roster/NJD/{SEASON}": broken})).roster("NJD", SEASON)
    no_ids = copy.deepcopy(SCHEDULE)
    del no_ids["games"][0]["id"]
    with pytest.raises(ValidationError):
        client_for(Router({f"/club-schedule-season/NJD/{SEASON}": no_ids})).club_schedule("NJD", SEASON)


def test_land_snapshots_stores_raw_payloads_for_every_team_in_the_standings(lake):
    from yunopuck.ingest import land_snapshots
    stats = land_snapshots(client_for(Router(routes())), lake, SEASON, DAY)

    assert stats == {"standings": 1, "rosters": 3, "schedules": 3, "failed": 0}
    assert lake.get_json(lake.standings_key(SEASON, DAY)) == STANDINGS
    for team in TEAMS:
        assert lake.get_json(lake.roster_key(SEASON, team)) == ROSTER
        assert lake.get_json(lake.schedule_key(SEASON, team)) == SCHEDULE


def test_rerun_overwrites_the_same_objects(lake):
    from yunopuck.ingest import land_snapshots
    land_snapshots(client_for(Router(routes())), lake, SEASON, DAY)
    before = lake.list("nhl/")

    traded = copy.deepcopy(ROSTER)
    traded["goalies"].append({**traded["goalies"][0], "id": 8_400_000})
    r = routes()
    r[f"/roster/NJD/{SEASON}"] = traded
    land_snapshots(client_for(Router(r)), lake, SEASON, DAY)

    assert lake.list("nhl/") == before
    assert lake.get_json(lake.roster_key(SEASON, "NJD")) == traded


def test_standings_from_another_season_are_rejected_before_writing(lake):
    from yunopuck.ingest import SeasonMismatch, land_snapshots
    with pytest.raises(SeasonMismatch):
        land_snapshots(client_for(Router(routes(season="20262027"))), lake, "20262027", DAY)
    assert lake.list("nhl/") == []


def test_empty_standings_are_an_error(lake):
    from yunopuck.ingest import land_snapshots
    with pytest.raises(ValueError, match="no teams"):
        land_snapshots(client_for(Router(routes(standings={"standings": []}))), lake, SEASON, DAY)
    assert lake.list("nhl/") == []


def test_one_team_failing_does_not_stop_the_others_and_is_journaled(lake):
    from yunopuck.ingest import land_snapshots
    router = Router(routes(), fail={f"/roster/NYR/{SEASON}": http_error(503)})
    stats = land_snapshots(client_for(router), lake, SEASON, DAY)

    assert stats == {"standings": 1, "rosters": 2, "schedules": 3, "failed": 1}
    assert not lake.exists(lake.roster_key(SEASON, "NYR"))
    journal = [json.loads(line) for line in lake.get_text(f"_journal/snapshots_{SEASON}.jsonl").splitlines()]
    failed = [e for e in journal if e["status"] == "failed"]
    assert len(failed) == 1 and failed[0]["key"] == lake.roster_key(SEASON, "NYR") and "503" in failed[0]["error"]
    assert sum(e["status"] == "landed" for e in journal) == 6 and len(journal) == 7


def test_pipeline_step_fails_the_task_when_a_snapshot_failed(lake):
    from yunopuck import pipeline
    router = Router(routes(), fail={f"/club-schedule-season/UTA/{SEASON}": http_error(500)})
    with pytest.raises(pipeline.SnapshotsIncomplete, match="1 of 7"):
        pipeline.land_snapshots(client=client_for(router), lake=lake, today=DAY)
    assert lake.exists(lake.schedule_key(SEASON, "NJD"))      # the rest still landed


def test_pipeline_step_defaults_to_today_and_the_current_season(lake):
    from yunopuck import pipeline
    stats = pipeline.land_snapshots(client=client_for(Router(routes())), lake=lake, today=DAY)
    assert stats["failed"] == 0 and lake.exists(lake.standings_key(SEASON, DAY))


def test_cli_lands_snapshots_for_a_date(lake, monkeypatch, capsys):
    from yunopuck import ingest
    router = Router(routes())
    monkeypatch.setattr(ingest, "NHLClient", lambda: client_for(router))
    ingest.main(["--lake", lake.url, "snapshots", "--season", SEASON, "--date", DAY.isoformat()])
    assert "'failed': 0" in capsys.readouterr().out
    assert lake.exists(lake.schedule_key(SEASON, "UTA"))
