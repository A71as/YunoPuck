"""Team view: next game from a club schedule, the schedule cache, and the Season Analytics payload."""
from datetime import date

from team_view import ScheduleCache, active_team, build_team_season, next_game
from tm_data import schedule


def test_next_game_is_the_first_regular_season_game_after_the_date_and_skips_preseason():
    g = next_game(schedule(), "NJD", date(2026, 12, 3))          # the 3rd itself is not "after"
    assert (g["date"], g["home_away"], g["opponent_abbrev"], g["opponent_name"]) == \
        ("2026-12-06", "away", "TBL", "Tampa Bay Lightning")     # not the Dec 5 preseason game
    assert g["venue"] == "Amalie Arena" and g["start_time_utc"] == "2026-12-06T00:00:00Z"
    home = next_game(schedule(), "NJD", date(2026, 12, 6))
    assert (home["date"], home["home_away"], home["opponent_name"]) == ("2026-12-08", "home", "Ottawa Senators")


def test_next_game_includes_the_playoffs_and_none_when_the_season_is_over():
    assert next_game(schedule(), "NJD", date(2026, 12, 8))["game_type"] == 3
    assert next_game(schedule(), "NJD", date(2027, 4, 30)) is None
    assert next_game({"games": []}, "NJD", date(2026, 12, 1)) is None


def test_active_team_accepts_current_teams_only():
    assert active_team("njd") == "NJD" and active_team("ARI") is None and active_team("XXX") is None
    assert active_team(None) is None


def test_schedule_cache_fetches_once_per_team_until_the_ttl_passes():
    now, calls = [0.0], []
    cache = ScheduleCache(ttl_seconds=100, clock=lambda: now[0])

    def fetch():
        calls.append(1)
        return {"games": []}

    cache.get_or_fetch("NJD", fetch), cache.get_or_fetch("NJD", fetch)
    assert len(calls) == 1
    cache.get_or_fetch("NYR", fetch)
    assert len(calls) == 2
    now[0] = 101.0
    cache.get_or_fetch("NJD", fetch)
    assert len(calls) == 3


def player(pid, name, team, group, gp, gs, xg=0.1, season=20262027, **kw):
    row = dict(player_id=pid, player_name=name, team=team, position="C" if group == "F" else group,
               position_group=group, season=season, headshot_url=None, games_played=gp, toi_minutes=(gp or 0) * 15.0,
               game_score=gs, game_score_per_game=gs / gp if gp and gs is not None else None, xg_diff_per60=xg,
               save_pct=None, gsax=None, gsax_per60=None)
    row.update(kw)
    return row


def test_season_payload_sorts_filters_and_carries_both_metrics():
    players = [player(i, f"Skater {i}", "NJD", "F" if i % 2 else "D", 30, 20.0 - i, xg=i / 10) for i in range(1, 12)]
    players += [player(50, "Small Sample", "NJD", "F", 3, 99.0),               # too few games, would top the list
                player(51, "Other Team", "NYR", "F", 30, 50.0),
                player(52, "Contract Only", "NJD", "F", None, None),
                player(60, "Gus", "NJD", "G", 30, None, save_pct=0.915, gsax=8.0, gsax_per60=0.27),
                player(61, "Hal", "NJD", "G", 10, None, save_pct=0.9, gsax=-1.0, gsax_per60=-0.1)]
    d = build_team_season("NJD", players, None)
    names = [s["name"] for s in d["skaters"]]
    assert names == [f"Skater {i}" for i in range(1, 9)] and d["min_games"] == 8       # top 8; a quarter of 30 games
    assert "Small Sample" not in names and "Other Team" not in names
    first = d["skaters"][0]
    assert first["game_score"] == 19.0 and first["game_score_per_game"] == 19.0 / 30 and first["xg_diff_per60"] == 0.1
    assert [g["name"] for g in d["goalies"]] == ["Gus", "Hal"] and d["goalies"][0]["save_pct"] == 0.915
    assert d["stats"] is None and d["team_name"] == "New Jersey Devils"
    assert "On-ice xG +/- per 60" in d["metrics"]["xg_diff_per60"] and "Game Score" in d["metrics"]["game_score"]


def test_min_games_is_capped_at_ten_and_scales_down_early_in_the_season():
    late = build_team_season("NJD", [player(1, "A", "NJD", "F", 60, 5.0)], None)
    early = build_team_season("NJD", [player(1, "A", "NJD", "F", 4, 1.0), player(2, "B", "NJD", "F", 1, 0.5)], None)
    assert late["min_games"] == 10 and early["min_games"] == 1 and len(early["skaters"]) == 2


def test_stats_row_is_passed_through_and_empty_team_is_not_an_error():
    stats = {"team": "NJD", "season": 20262027, "wins": 20, "losses": 8, "ot_losses": 2, "points": 42,
             "games_played": 30, "goals_for": 100, "goals_against": 80, "goals_for_per_game": 3.33,
             "goals_against_per_game": 2.67, "xgf_pct_5v5": 0.6, "cf_pct_5v5": 0.6, "power_play_pct": 0.25,
             "penalty_kill_pct": 0.8}
    d = build_team_season("NJD", [], stats)
    assert d["stats"]["points"] == 42 and "team" not in d["stats"] and d["skaters"] == [] and d["goalies"] == []
    assert d["season"] == 20262027
