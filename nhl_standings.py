"""
Official team records from the NHL standings endpoint.

One request returns all 32 teams, so the whole table is cached for a short
TTL and looked up by team abbreviation. If the endpoint is unavailable the
record is reported as missing (None); it is never estimated.
"""
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional

from api_utils import fetch_json

logger = logging.getLogger(__name__)

STANDINGS_URL = "https://api-web.nhle.com/v1/standings/now"

# Record fields a team-stats dict carries; all None when standings are unavailable.
RECORD_FIELDS = ("wins", "losses", "ot_losses", "games_played", "points", "point_pct",
                 "streak", "last_10", "home_record", "road_record")


def _wlo(wins, losses, ot) -> str:
    return f"{wins}-{losses}-{ot}"


def record_from_row(row: Dict) -> Dict:
    """Map one standings row to the app's record fields."""
    streak = f"{row.get('streakCode', '')}{row.get('streakCount', '')}" or None
    return {
        "wins": row["wins"],
        "losses": row["losses"],
        "ot_losses": row["otLosses"],
        "games_played": row["gamesPlayed"],
        "points": row["points"],
        "point_pct": round(float(row["pointPctg"]), 3),
        "streak": streak,
        "last_10": _wlo(row["l10Wins"], row["l10Losses"], row["l10OtLosses"]),
        "home_record": _wlo(row["homeWins"], row["homeLosses"], row["homeOtLosses"]),
        "road_record": _wlo(row["roadWins"], row["roadLosses"], row["roadOtLosses"]),
        "standings_date": row.get("date"),
    }


def missing_record() -> Dict:
    return {field: None for field in RECORD_FIELDS}


class StandingsService:
    def __init__(self, ttl: timedelta = timedelta(minutes=30)):
        self.ttl = ttl
        self._by_abbrev: Optional[Dict[str, Dict]] = None
        self._fetched_at: Optional[datetime] = None

    def _table(self) -> Optional[Dict[str, Dict]]:
        fresh = self._fetched_at and datetime.now() - self._fetched_at < self.ttl
        if self._by_abbrev is not None and fresh:
            return self._by_abbrev
        try:
            data = fetch_json(STANDINGS_URL)
            self._by_abbrev = {row["teamAbbrev"]["default"]: row for row in data.get("standings", [])}
            self._fetched_at = datetime.now()
            logger.info("Loaded NHL standings", extra={"teams": len(self._by_abbrev)})
        except Exception as e:
            logger.error(f"NHL standings unavailable: {e}")
            return self._by_abbrev  # last good table, if any
        return self._by_abbrev

    def get_record(self, abbrev: str) -> Optional[Dict]:
        """Official record for a team abbreviation (e.g. 'NJD'), or None if unavailable."""
        table = self._table()
        row = table.get(abbrev) if table else None
        return record_from_row(row) if row else None


default_standings = StandingsService()
