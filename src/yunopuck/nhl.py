"""
Typed, polite client for the NHL API (api-web.nhle.com).

- Every request goes through ``api_utils.fetch_json`` (retry with backoff on
  transient errors, no retry on 4xx).
- Requests are spaced at least ``min_interval`` seconds apart.
- Payloads are validated at the edge with pydantic, then returned unchanged,
  so the raw file in the lake is exactly what the API sent.
"""
import time
from datetime import date
from itertools import count
from typing import Callable, Iterator, List

import requests
from pydantic import BaseModel, ConfigDict

from api_utils import fetch_json

NHL_API = "https://api-web.nhle.com/v1"
NHL_STATS_API = "https://api.nhle.com/stats/rest/en"   # team season totals: record, goals, power play, penalty kill


class GameNotFound(Exception):
    """The NHL API has no game with this id (HTTP 404)."""


# ---- edge validation (only the fields the pipeline depends on) ----------

class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow")


class Team(_Loose):
    id: int
    abbrev: str


class PeriodDescriptor(_Loose):
    number: int


class Play(_Loose):
    typeDescKey: str
    periodDescriptor: PeriodDescriptor


class PlayByPlay(_Loose):
    id: int
    season: int
    gameType: int
    gameDate: date
    homeTeam: Team
    awayTeam: Team
    plays: List[Play]


class LocalizedName(_Loose):
    default: str


class StandingRow(_Loose):
    teamAbbrev: LocalizedName
    seasonId: int


class Standings(_Loose):
    standings: List[StandingRow]


class RosterPlayer(_Loose):
    id: int
    positionCode: str


class Roster(_Loose):
    forwards: List[RosterPlayer]
    defensemen: List[RosterPlayer]
    goalies: List[RosterPlayer]


class ScheduledGame(_Loose):
    id: int
    season: int
    gameType: int
    gameDate: date
    homeTeam: Team
    awayTeam: Team


class ClubSchedule(_Loose):
    games: List[ScheduledGame]


class TeamSummaryRow(_Loose):
    teamId: int
    teamFullName: str
    gamesPlayed: int


class TeamSummary(_Loose):
    data: List[TeamSummaryRow]


# ---- client -------------------------------------------------------------

class NHLClient:
    def __init__(self, fetch: Callable = fetch_json, min_interval: float = 0.5,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.fetch, self.min_interval, self.clock, self.sleep = fetch, min_interval, clock, sleep
        self._last_request = None

    def _get(self, path: str, base: str = NHL_API) -> dict:
        if self._last_request is not None:
            wait = self.min_interval - (self.clock() - self._last_request)
            if wait > 0:
                self.sleep(wait)
        try:
            return self.fetch(f"{base}{path}", timeout=15)
        except requests.HTTPError as e:
            if getattr(e.response, "status_code", None) == 404:
                raise GameNotFound(path) from e
            raise
        finally:
            self._last_request = self.clock()

    def play_by_play(self, game_id: int) -> dict:
        """Full play-by-play for one game, validated, returned as the raw payload."""
        data = self._get(f"/gamecenter/{game_id}/play-by-play")
        PlayByPlay.model_validate(data)
        return data

    def standings(self, day: date) -> dict:
        """League standings as of a date (the season that date belongs to)."""
        data = self._get(f"/standings/{day.isoformat()}")
        Standings.model_validate(data)
        return data

    def roster(self, team: str, season: str) -> dict:
        """A team's roster for a season: forwards, defensemen, goalies."""
        data = self._get(f"/roster/{team}/{season}")
        Roster.model_validate(data)
        return data

    def club_schedule(self, team: str, season: str) -> dict:
        """Every game on a team's schedule for a season (preseason, regular season, playoffs)."""
        data = self._get(f"/club-schedule-season/{team}/{season}")
        ClubSchedule.model_validate(data)
        return data

    def team_summary(self, season: str, game_type: int = 2) -> dict:
        """Every team's season totals from the NHL stats API, in one request: record, goals for and against, power
        play and penalty kill. Returned as the raw payload, ``{"data": [...], "total": n}``."""
        data = self._get(f"/team/summary?cayenneExp=seasonId={season}%20and%20gameTypeId={game_type}",
                         base=NHL_STATS_API)
        TeamSummary.model_validate(data)
        return data

    def game_roster(self, game_id: int):
        """Tonight's active roster for a game (play-by-play rosterSpots): team, player_id, position. Before puck drop
        it lists who could play, not who dresses, and it never says who starts in goal."""
        import pandas as pd
        data = self.play_by_play(game_id)
        abbrev = {data["homeTeam"]["id"]: data["homeTeam"]["abbrev"], data["awayTeam"]["id"]: data["awayTeam"]["abbrev"]}
        rows = [{"team": abbrev.get(s["teamId"]), "player_id": s["playerId"], "position": s.get("positionCode")}
                for s in data.get("rosterSpots", [])]
        return pd.DataFrame(rows, columns=["team", "player_id", "position"]).drop_duplicates("player_id")

    def upcoming_games(self, day: date):
        """Games on a date that haven't started (FUT/PRE): game_id, game_date, home_team, away_team (abbrevs)."""
        import pandas as pd
        data = self._get(f"/score/{day.isoformat()}")
        rows = [{"game_id": g["id"], "game_date": pd.Timestamp(day), "home_team": g["homeTeam"]["abbrev"],
                 "away_team": g["awayTeam"]["abbrev"]}
                for g in data.get("games", []) if g.get("gameState") in ("FUT", "PRE")]
        return pd.DataFrame(rows, columns=["game_id", "game_date", "home_team", "away_team"])


def season_game_ids(season: str, game_type: int = 2) -> Iterator[int]:
    """Game ids for a season in order: '20242025', regular season (2) -> 2024020001, 2024020002, ..."""
    start_year = int(str(season)[:4])
    for n in count(1):
        yield int(f"{start_year}{game_type:02d}{n:04d}")
