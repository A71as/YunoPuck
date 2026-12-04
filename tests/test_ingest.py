"""T2.2/T2.3: land raw play-by-play with deterministic keys; resumable season backfill with a journal."""
import json

import pytest

from conftest import FakeNHL, http_error, pbp_for

SEASON = "20242025"
IDS = [2024020001, 2024020002, 2024020003]


def client_for(games, fail=None):
    from yunopuck.nhl import NHLClient
    fake = FakeNHL(games, fail)
    return NHLClient(fetch=fake, min_interval=0), fake


def test_history_seasons_from_2005_skipping_2020_21():
    from yunopuck.ingest import history_seasons
    seasons = history_seasons("20052006", "20252026", skip=["20202021"])

    assert seasons[0] == "20052006" and seasons[-1] == "20252026"
    assert "20202021" not in seasons and "20122013" in seasons and "20192020" in seasons
    assert len(seasons) == 20


def test_local_writes_are_atomic(lake, monkeypatch):
    """A crash mid-write must not leave a truncated file under the real key."""
    key = "nhl/play_by_play/season=20242025/game_id=1.json"
    real_pipe = lake.fs.pipe_file

    def crash_after_partial_write(path, data, **kw):
        real_pipe(path, data[:10])
        raise KeyboardInterrupt

    monkeypatch.setattr(lake.fs, "pipe_file", crash_after_partial_write)
    with pytest.raises(KeyboardInterrupt):
        lake.put_json(key, {"plays": list(range(100))})

    assert not lake.exists(key)


def test_listing_ignores_in_flight_temp_files(lake):
    key = lake.play_by_play_key("20242025", 2024020001)
    lake.put_json(key, {"id": 1})
    lake.put_bytes(key + ".tmp-abc123", b'{"half')    # another writer mid-write

    assert lake.list("nhl/play_by_play/") == [key]


def test_key_layout_is_deterministic(lake):
    assert lake.play_by_play_key("20242025", 2024020001) == \
        "nhl/play_by_play/season=20242025/game_id=2024020001.json"


def test_land_game_writes_raw_json_once(lake):
    from yunopuck.ingest import land_game
    client, fake = client_for({IDS[0]: pbp_for(IDS[0], season=20242025)})

    assert land_game(client, lake, SEASON, IDS[0]) == "landed"
    assert land_game(client, lake, SEASON, IDS[0]) == "skipped"   # already landed: no request
    assert len(fake.calls) == 1

    stored = lake.get_json(lake.play_by_play_key(SEASON, IDS[0]))
    assert stored["id"] == IDS[0] and len(stored["plays"]) > 0


def test_force_overwrites_the_same_key(lake):
    from yunopuck.ingest import land_game
    client, _ = client_for({IDS[0]: pbp_for(IDS[0], season=20242025, gameState="FINAL")})
    land_game(client, lake, SEASON, IDS[0])

    assert land_game(client, lake, SEASON, IDS[0], force=True) == "landed"
    assert lake.list("nhl/play_by_play/") == [lake.play_by_play_key(SEASON, IDS[0])]


def test_malformed_payload_is_not_landed(lake):
    from yunopuck.ingest import land_game
    client, _ = client_for({IDS[0]: pbp_for(IDS[0], plays=None)})

    with pytest.raises(Exception):
        land_game(client, lake, SEASON, IDS[0])
    assert lake.list("nhl/") == []


def test_backfill_lands_a_season_and_stops_after_missing_games(lake):
    from yunopuck.ingest import backfill_season
    client, _ = client_for({i: pbp_for(i, season=20242025) for i in IDS})

    stats = backfill_season(client, lake, SEASON, stop_after_missing=2)

    assert stats == {"landed": 3, "skipped": 0, "failed": 0, "missing": 2, "not_final": 0}
    assert len(lake.list("nhl/play_by_play/season=20242025/")) == 3


def test_backfill_resumes_without_refetching(lake):
    from yunopuck.ingest import backfill_season
    client, fake = client_for({i: pbp_for(i, season=20242025) for i in IDS})
    backfill_season(client, lake, SEASON, stop_after_missing=2)
    calls_first_run = len(fake.calls)

    stats = backfill_season(client, lake, SEASON, stop_after_missing=2)

    assert stats["skipped"] == 3 and stats["landed"] == 0
    assert len(fake.calls) - calls_first_run == 2  # only the two missing ids are probed again


def test_unfinished_games_are_not_landed(lake):
    from yunopuck.ingest import land_game
    client, _ = client_for({IDS[0]: pbp_for(IDS[0], season=20242025, gameState="FUT", plays=[])})

    assert land_game(client, lake, SEASON, IDS[0]) == "not_final"
    assert lake.list("nhl/") == []


def test_backfill_stops_after_a_run_of_unplayed_games(lake):
    from yunopuck.ingest import backfill_season
    games = {i: pbp_for(i, season=20242025) for i in IDS}                       # played
    games.update({2024020000 + n: pbp_for(2024020000 + n, season=20242025, gameState="FUT", plays=[])
                  for n in range(4, 30)})                                      # scheduled, not played
    client, fake = client_for(games)

    stats = backfill_season(client, lake, SEASON, stop_after_missing=2, stop_after_not_final=3)

    assert stats["landed"] == 3 and stats["not_final"] == 3
    assert len(fake.calls) == 6


def test_backfill_journals_failures_and_keeps_going(lake):
    from yunopuck.ingest import backfill_season
    client, _ = client_for({i: pbp_for(i, season=20242025) for i in IDS}, fail={IDS[1]: http_error(500)})

    stats = backfill_season(client, lake, SEASON, stop_after_missing=2)

    assert stats["landed"] == 2 and stats["failed"] == 1
    journal = [json.loads(line) for line in lake.get_text(f"_journal/backfill_{SEASON}.jsonl").splitlines()]
    assert {"game_id": IDS[1], "status": "failed"}.items() <= journal[1].items()
    assert journal[1]["error"].startswith("HTTP 500")
