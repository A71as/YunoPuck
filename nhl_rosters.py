"""
Key players per team from the NHL club-stats endpoint.

"Top" means ranked by this season's numbers: forwards and defensemen by
points, goalies by games started. One request per team, cached for a short
TTL. When the endpoint fails, no names are returned (never placeholders).
"""
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

from api_utils import fetch_json

logger = logging.getLogger(__name__)

CLUB_STATS_URL = "https://api-web.nhle.com/v1/club-stats/{abbrev}/now"
FORWARD_CODES = {"C", "L", "R", "F"}


def _name(player: Dict) -> str:
    return f'{player["firstName"]["default"]} {player["lastName"]["default"]}'


def unavailable_roster() -> Dict:
    return {"top_forwards": [], "top_defense": [], "goalies": [], "source": "unavailable"}


def summary_from_club_stats(data: Dict) -> Dict:
    skaters = data.get("skaters", [])
    by_points = sorted(skaters, key=lambda p: -p.get("points", 0))
    forwards = [_name(p) for p in by_points if p.get("positionCode") in FORWARD_CODES]
    defense = [_name(p) for p in by_points if p.get("positionCode") == "D"]
    goalies = [_name(g) for g in sorted(data.get("goalies", []), key=lambda g: -g.get("gamesStarted", 0))]
    return {"top_forwards": forwards[:3], "top_defense": defense[:2], "goalies": goalies[:2],
            "source": "nhl_club_stats"}


class RosterService:
    def __init__(self, ttl: timedelta = timedelta(minutes=30)):
        self.ttl = ttl
        self._cache: Dict[str, Tuple[datetime, Dict]] = {}

    def get_summary(self, abbrev: str) -> Dict:
        cached = self._cache.get(abbrev)
        if cached and datetime.now() - cached[0] < self.ttl:
            return cached[1]
        try:
            summary = summary_from_club_stats(fetch_json(CLUB_STATS_URL.format(abbrev=abbrev)))
        except Exception as e:
            logger.error(f"Roster unavailable for {abbrev}: {e}")
            return cached[1] if cached else unavailable_roster()
        self._cache[abbrev] = (datetime.now(), summary)
        return summary


default_rosters = RosterService()
