"""
The Tonight page's team view: plain functions over plain data (the routes in ``nhl_daily_predictions`` fetch the
schedule and read the app database).

- ``next_game``: the first regular-season or playoff game after a date on a club's schedule.
- ``ScheduleCache``: a small per-team TTL cache, so the NHL schedule is fetched at most once per team per few hours.
- ``build_team_season``: the Season Analytics payload from ``trade_block_players`` and ``team_season_stats`` rows.
"""
import time
from datetime import date
from typing import Callable, List, Optional

from teams import HISTORICAL, TEAMS

GAME_TYPES = (2, 3)            # regular season, playoffs (1 = preseason, 4 = all-star and other events)
SCHEDULE_TTL_SECONDS = 4 * 3600
SKATERS_SHOWN = 8
MIN_SKATER_GAMES = 10          # a skater needs this many games (or a quarter of the team's, early in the season)

SOURCES = {
    "players": "MoneyPuck (on-ice xG +/- per 60, Game Score) and the NHL (rosters, headshots)",
    "goalies": "MoneyPuck (save percentage, goals saved above expected)",
    "team_xg": "MoneyPuck, five-on-five (xGF%, CF%)",
    "team_record": "NHL (record, goals, power play, penalty kill)",
}
METRICS = {
    "xg_diff_per60": "On-ice xG +/- per 60: expected goals for minus against while the player is on the ice, per 60 "
                     "minutes (MoneyPuck).",
    "game_score": "Game Score (MoneyPuck): one number per game that weighs a player's goals, assists, shots, "
                  "penalties and on-ice results; shown as the season total and per game.",
}


def active_team(abbrev: Optional[str]) -> Optional[str]:
    """'njd' -> 'NJD'; None unless it is a current team (historical codes are not valid for the team view)."""
    a = (abbrev or "").strip().upper()
    return a if a in TEAMS and a not in HISTORICAL else None


def valid_date(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except (TypeError, ValueError):
        return None


def next_game(schedule: dict, team: str, after: date) -> Optional[dict]:
    """The first regular-season or playoff game with ``gameDate`` after ``after``, or None when the season has no
    more. ``schedule`` is the NHL club-schedule-season payload."""
    best = None
    for g in schedule.get("games", []):
        if g.get("gameType") not in GAME_TYPES:
            continue
        day = valid_date(str(g.get("gameDate", "")))
        if day is None or day <= after:
            continue
        if best is None or (day, g.get("startTimeUTC") or "") < best[0]:
            best = ((day, g.get("startTimeUTC") or ""), g)
    if best is None:
        return None
    g = best[1]
    home, away = g["homeTeam"]["abbrev"], g["awayTeam"]["abbrev"]
    at_home = home == team
    opp = away if at_home else home
    return {"date": g["gameDate"], "start_time_utc": g.get("startTimeUTC"), "game_id": g.get("id"),
            "home_away": "home" if at_home else "away", "home_abbrev": home, "away_abbrev": away,
            "opponent_abbrev": opp, "opponent_name": TEAMS.get(opp) or _place(g, "awayTeam" if at_home else "homeTeam"),
            "venue": (g.get("venue") or {}).get("default"), "game_type": g.get("gameType")}


def _place(game: dict, side: str) -> str:
    t = game.get(side) or {}
    return " ".join(x for x in ((t.get("placeName") or {}).get("default"), (t.get("commonName") or {}).get("default"))
                    if x) or t.get("abbrev", "")


class ScheduleCache:
    """Per-team cache of the club schedule payload with a time-to-live (the NHL schedule changes a few times a day
    at most). ``get_or_fetch`` calls ``fetch`` only on a miss or an expired entry; a failed fetch is not cached."""

    def __init__(self, ttl_seconds: float = SCHEDULE_TTL_SECONDS, clock: Callable[[], float] = time.monotonic):
        self.ttl, self.clock, self._items = ttl_seconds, clock, {}

    def get_or_fetch(self, team: str, fetch: Callable[[], dict]) -> dict:
        hit = self._items.get(team)
        if hit and self.clock() - hit[0] < self.ttl:
            return hit[1]
        data = fetch()
        self._items[team] = (self.clock(), data)
        return data

    def clear(self) -> None:
        self._items.clear()


def skater_row(p: dict) -> dict:
    return {"id": p["player_id"], "name": p["player_name"], "position": p["position"],
            "headshot_url": p["headshot_url"], "games_played": p["games_played"], "toi_minutes": p["toi_minutes"],
            "xg_diff_per60": p["xg_diff_per60"], "game_score": p["game_score"],
            "game_score_per_game": p["game_score_per_game"]}


def goalie_row(p: dict) -> dict:
    return {"id": p["player_id"], "name": p["player_name"], "headshot_url": p["headshot_url"],
            "games_played": p["games_played"], "save_pct": p["save_pct"], "gsax": p["gsax"],
            "gsax_per60": p["gsax_per60"]}


STATS_FIELDS = ("games_played", "wins", "losses", "ot_losses", "points", "goals_for", "goals_against",
                "goals_for_per_game", "goals_against_per_game", "xgf_pct_5v5", "cf_pct_5v5", "power_play_pct",
                "penalty_kill_pct")


def build_team_season(team: str, players: List[dict], stats: Optional[dict]) -> dict:
    """``players``: trade_block_players rows as dicts (all teams); ``stats``: the team's team_season_stats row as a
    dict, or None. Skaters: this team's, at least ``min_games`` games, best Game Score first, top ``SKATERS_SHOWN``.
    Goalies: this team's, most games first. ``stats`` is None when the team has no row."""
    mine = [p for p in players if p["team"] == team and p.get("games_played")]
    skaters = [p for p in mine if p["position_group"] in ("F", "D") and p.get("game_score") is not None]
    team_games = max((p["games_played"] for p in skaters), default=0)
    min_games = max(1, min(MIN_SKATER_GAMES, -(-team_games // 4)))     # a quarter of the games, capped at 10
    qualified = [p for p in skaters if p["games_played"] >= min_games]
    qualified.sort(key=lambda p: (-p["game_score"], p["player_name"]))
    goalies = sorted((p for p in mine if p["position_group"] == "G"), key=lambda p: (-p["games_played"], p["player_name"]))
    season = (stats or {}).get("season") or next((p["season"] for p in mine if p.get("season")), None)
    return {"team": team, "team_name": TEAMS[team], "season": season,
            "skaters": [skater_row(p) for p in qualified[:SKATERS_SHOWN]], "min_games": min_games,
            "goalies": [goalie_row(p) for p in goalies],
            "stats": {k: stats.get(k) for k in STATS_FIELDS} if stats else None,
            "metrics": METRICS, "sources": SOURCES}
