"""T2.1: typed, polite NHL API client."""
import pytest
from pydantic import ValidationError

from conftest import PBP, FakeNHL, pbp_for


def test_play_by_play_returns_the_validated_payload():
    from yunopuck.nhl import NHLClient
    client = NHLClient(fetch=FakeNHL({2026020437: PBP}), min_interval=0)

    data = client.play_by_play(2026020437)

    assert data["id"] == 2026020437 and data["homeTeam"]["abbrev"] == "NJD"
    assert len(data["plays"]) == len(PBP["plays"])  # raw payload is kept as-is


@pytest.mark.parametrize("broken", [
    {"plays": None},
    {"homeTeam": {"id": 1}},          # no abbrev
    {"season": "not-a-season"},
])
def test_malformed_payload_is_rejected(broken):
    from yunopuck.nhl import NHLClient
    client = NHLClient(fetch=FakeNHL({1: pbp_for(1, **broken)}), min_interval=0)

    with pytest.raises(ValidationError):
        client.play_by_play(1)


def test_missing_game_raises_game_not_found():
    from yunopuck.nhl import GameNotFound, NHLClient
    client = NHLClient(fetch=FakeNHL({}), min_interval=0)

    with pytest.raises(GameNotFound):
        client.play_by_play(2026029999)


def test_requests_are_spaced_by_min_interval():
    from yunopuck.nhl import NHLClient
    now, slept = [100.0], []

    def clock():
        return now[0]

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    client = NHLClient(fetch=FakeNHL({1: pbp_for(1), 2: pbp_for(2)}), min_interval=0.5, clock=clock, sleep=sleep)
    client.play_by_play(1)
    now[0] += 0.1  # next call comes 0.1 s later
    client.play_by_play(2)

    assert slept == [pytest.approx(0.4)]


def test_game_ids_for_a_season():
    from yunopuck.nhl import season_game_ids
    ids = season_game_ids("20242025", game_type=2)
    assert [next(ids) for _ in range(3)] == [2024020001, 2024020002, 2024020003]


def test_game_roster_lists_each_teams_active_players():
    """Pre-game, rosterSpots is tonight's active roster: who could play (D21 game-time decisions)."""
    from yunopuck.nhl import NHLClient
    client = NHLClient(fetch=FakeNHL({2026020437: PBP}), min_interval=0)
    roster = client.game_roster(2026020437)
    assert list(roster.columns) == ["team", "player_id", "position"]
    assert set(roster["team"]) == {PBP["homeTeam"]["abbrev"], PBP["awayTeam"]["abbrev"]}
    assert len(roster) == len(PBP["rosterSpots"]) and roster["player_id"].is_unique
