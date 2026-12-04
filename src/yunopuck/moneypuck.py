"""
Land MoneyPuck's season files in the lake, validated, then check their player ids against ``dim_players``.

    python -m yunopuck.moneypuck land [--first 20072008] [--last 20252026] [--current 20262027] [--force]
    python -m yunopuck.moneypuck land-players [--first 20262027] [--last 20262027] [--current 20262027] [--force]
    python -m yunopuck.moneypuck check-ids [--first 20072008] [--last 20262027]

Data from MoneyPuck.com (https://moneypuck.com/data.htm): free for non-commercial use, and MoneyPuck.com
must be credited wherever anything built from it is shown. Only files listed on that page are downloaded,
one at a time, a few seconds apart.

- Shots: ``shots_<year>.zip`` (one CSV, one row per unblocked shot attempt), 2007-08 onward.
- Teams: ``seasonSummary/<year>/regular/teams.csv`` (one row per team and situation), 2008-09 onward.

- Players: ``seasonSummary/<year>/regular/{skaters,goalies,lines}.csv`` (one row per player or line and situation).

Files are stored byte-for-byte as downloaded. A finished season is landed once (``--force`` re-lands it).
The current season is re-landed on every run, because MoneyPuck updates it nightly; same key, overwritten.
"""
import argparse
import csv
import io
import json
import logging
import os
import time
import zipfile
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, List

from api_utils import fetch_bytes
from yunopuck.ingest import history_seasons
from yunopuck.lake import Lake

logger = logging.getLogger(__name__)

SHOTS_URL = "https://peter-tanner.com/moneypuck/downloads/shots_{year}.zip"
TEAMS_URL = "https://moneypuck.com/moneypuck/playerData/seasonSummary/{year}/regular/teams.csv"
_PLAYER_URL = "https://moneypuck.com/moneypuck/playerData/seasonSummary/{{year}}/regular/{name}.csv"
SKATERS_URL = _PLAYER_URL.format(name="skaters")
GOALIES_URL = _PLAYER_URL.format(name="goalies")
LINES_URL = _PLAYER_URL.format(name="lines")
SHOTS_FIRST_SEASON = "20072008"
TEAMS_FIRST_YEAR = 2008

# Columns the pipeline relies on (names from MoneyPuck's shot data dictionary and the teams file header).
SHOT_COLUMNS = (
    "shotID", "season", "game_id", "isPlayoffGame", "id", "event", "goal", "xCord", "yCord", "shotType",
    "homeSkatersOnIce", "awaySkatersOnIce", "teamCode", "isHomeTeam", "homeTeamCode", "awayTeamCode",
    "shooterPlayerId", "shooterName", "goalieIdForShot", "goalieNameForShot", "xGoal",
)
TEAM_COLUMNS = ("team", "season", "name", "position", "situation", "games_played", "iceTime",
                "xGoalsFor", "xGoalsAgainst", "goalsFor", "goalsAgainst")

# What the Trade Block needs from the player files (names from MoneyPuck's data dictionary; the files carry more).
# icetime is seconds; OnIce_F/A_xGoals are expected goals for/against while the player is on the ice.
SKATER_COLUMNS = ("playerId", "season", "name", "team", "position", "situation", "games_played", "icetime",
                  "gameScore", "I_F_goals", "I_F_primaryAssists", "I_F_secondaryAssists",
                  "OnIce_F_xGoals", "OnIce_A_xGoals")
GOALIE_COLUMNS = ("playerId", "season", "name", "team", "situation", "games_played", "icetime",
                  "xGoals", "goals", "ongoal")
LINE_COLUMNS = ("lineId", "season", "name", "team", "position", "situation", "games_played", "icetime")


class SchemaError(ValueError):
    """A MoneyPuck file is not shaped the way the pipeline expects."""


def mp_year(season: str) -> int:
    """MoneyPuck names a season by its start year: '20252026' -> 2025."""
    return int(str(season)[:4])


# ---- validation ---------------------------------------------------------

def _validate_csv(text_stream, required: Iterable[str], year: int, what: str) -> int:
    reader = csv.reader(text_stream)
    header = next(reader, None)
    if not header:
        raise SchemaError(f"{what} {year}: empty file")
    missing = [c for c in required if c not in header]
    if missing:
        raise SchemaError(f"{what} {year}: missing columns {missing}")
    season_at, rows, seasons = header.index("season"), 0, set()
    for row in reader:
        if not row:
            continue
        rows += 1
        seasons.add(row[season_at])
    if rows == 0:
        raise SchemaError(f"{what} {year}: no rows")
    if seasons != {str(year)}:
        raise SchemaError(f"{what} {year}: season column holds {sorted(seasons)[:5]}, expected {year}")
    return rows


def validate_shots(data: bytes, year: int) -> int:
    """Check a shots zip: exactly one CSV, the required columns, at least one row, every row in ``year``."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise SchemaError(f"shots {year}: not a zip file ({len(data)} bytes)") from e
    names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
    if len(names) != 1:
        raise SchemaError(f"shots {year}: expected one CSV in the zip, found {names}")
    with archive.open(names[0]) as f:
        return _validate_csv(io.TextIOWrapper(f, encoding="utf-8", newline=""), SHOT_COLUMNS, year, "shots")


def validate_teams(data: bytes, year: int) -> int:
    """Check a teams CSV: the required columns, at least one row, every row in ``year``."""
    return _validate_csv(io.StringIO(data.decode("utf-8"), newline=""), TEAM_COLUMNS, year, "teams")


def validate_skaters(data: bytes, year: int) -> int:
    return _validate_csv(io.StringIO(data.decode("utf-8"), newline=""), SKATER_COLUMNS, year, "skaters")


def validate_goalies(data: bytes, year: int) -> int:
    return _validate_csv(io.StringIO(data.decode("utf-8"), newline=""), GOALIE_COLUMNS, year, "goalies")


def validate_lines(data: bytes, year: int) -> int:
    return _validate_csv(io.StringIO(data.decode("utf-8"), newline=""), LINE_COLUMNS, year, "lines")


# ---- client -------------------------------------------------------------

class MoneyPuckClient:
    """Downloads MoneyPuck files one at a time, ``min_interval`` seconds apart, and validates them."""

    def __init__(self, fetch: Callable = fetch_bytes, min_interval: float = 3.0,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.fetch, self.min_interval, self.clock, self.sleep = fetch, min_interval, clock, sleep
        self._last = None

    def _get(self, url: str) -> bytes:
        if self._last is not None:
            wait = self.min_interval - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
        try:
            return self.fetch(url, timeout=120)
        finally:
            self._last = self.clock()

    def shots(self, year: int) -> bytes:
        data = self._get(SHOTS_URL.format(year=year))
        validate_shots(data, year)
        return data

    def teams(self, year: int) -> bytes:
        data = self._get(TEAMS_URL.format(year=year))
        validate_teams(data, year)
        return data

    def skaters(self, year: int) -> bytes:
        data = self._get(SKATERS_URL.format(year=year))
        validate_skaters(data, year)
        return data

    def goalies(self, year: int) -> bytes:
        data = self._get(GOALIES_URL.format(year=year))
        validate_goalies(data, year)
        return data

    def lines(self, year: int) -> bytes:
        data = self._get(LINES_URL.format(year=year))
        validate_lines(data, year)
        return data


# ---- landing ------------------------------------------------------------

def _land_jobs(jobs_for, lake: Lake, seasons: List[str], current: str, force: bool) -> Dict[str, int]:
    """Shared landing loop: ``jobs_for(season, year)`` gives (key, fetch(year)) pairs. Finished seasons already in
    the lake are skipped; the current season is always re-landed. A file that fails to download or validate is
    journaled and nothing is written for it."""
    stats = {"landed": 0, "skipped": 0, "failed": 0}
    journal = []
    for season in seasons:
        year = mp_year(season)
        for key, fetch in jobs_for(season, year):
            entry = {"key": key}
            if season != current and not force and lake.exists(key):
                entry["status"] = "skipped"
            else:
                try:
                    data = fetch(year)
                    lake.put_bytes(key, data)
                    entry.update(status="landed", bytes=len(data))
                except Exception as e:  # noqa: BLE001 - journal it and keep going
                    entry.update(status="failed", error=str(e))
                    logger.error(f"MoneyPuck {key} failed: {e}")
            stats[entry["status"]] += 1
            entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            journal.append(json.dumps(entry))
    lake.append_lines("_journal/moneypuck.jsonl", journal)
    logger.info("MoneyPuck landing finished", extra=stats)
    return stats


def land_moneypuck(client: MoneyPuckClient, lake: Lake, seasons: List[str], current: str,
                   force: bool = False) -> Dict[str, int]:
    """Land shots (and, from 2008-09, team) files for each season."""
    def jobs(season, year):
        out = [(lake.moneypuck_shots_key(season), client.shots)]
        if year >= TEAMS_FIRST_YEAR:
            out.append((lake.moneypuck_teams_key(season), client.teams))
        return out
    return _land_jobs(jobs, lake, seasons, current, force)


def land_players(client: MoneyPuckClient, lake: Lake, seasons: List[str], current: str,
                 force: bool = False) -> Dict[str, int]:
    """Land the skaters, goalies and lines files for each season (the Trade Block's source)."""
    def jobs(season, year):
        return [(lake.moneypuck_skaters_key(season), client.skaters),
                (lake.moneypuck_goalies_key(season), client.goalies),
                (lake.moneypuck_lines_key(season), client.lines)]
    return _land_jobs(jobs, lake, seasons, current, force)


# ---- player id check ----------------------------------------------------

def _shot_ids(lake: Lake, season: str):
    import pandas as pd
    raw = lake.fs.cat_file(lake._path(lake.moneypuck_shots_key(season)))
    frame = pd.read_csv(io.BytesIO(raw), compression="zip",
                        usecols=["game_id", "shooterPlayerId", "goalieIdForShot"])
    for col in frame.columns:
        frame[col] = pd.to_numeric(frame[col], errors="coerce").fillna(0).astype("int64")
    frame["full_game_id"] = mp_year(season) * 1_000_000 + frame["game_id"]
    return frame


def check_player_ids(lake: Lake, warehouse: str, seasons: List[str]) -> Dict[str, dict]:
    """For each landed season: how many MoneyPuck shooter/goalie ids and games are missing from the warehouse.

    MoneyPuck uses NHL player ids and short game ids (``20001``); the full NHL id is
    ``<start year> * 1,000,000 + game_id``. Goalie id 0 is not an unknown player: it means an empty net, or
    (mostly in early seasons, e.g. 2,757 shots in 2007-08) a goalie MoneyPuck didn't record."""
    import duckdb
    con = duckdb.connect(warehouse, read_only=True)
    try:
        known_players = {r[0] for r in con.execute("select player_id from marts.dim_players").fetchall()}
        report = {}
        for season in seasons:
            if not lake.exists(lake.moneypuck_shots_key(season)):
                continue
            f = _shot_ids(lake, season)
            games = set(f["full_game_id"])
            known_games = {r[0] for r in con.execute(
                "select game_id from marts.fct_games where season = ?", [int(season)]).fetchall()}
            shooters = set(f.loc[f["shooterPlayerId"] > 0, "shooterPlayerId"])
            goalies = set(f.loc[f["goalieIdForShot"] > 0, "goalieIdForShot"])
            report[season] = {
                "shots": len(f),
                "games": len(games),
                "games_unmatched": len(games - known_games),
                "shooters": len(shooters),
                "shooters_unmatched": sorted(int(p) for p in shooters - known_players),
                "goalies": len(goalies),
                "goalies_unmatched": sorted(int(p) for p in goalies - known_players),
                "shots_without_goalie": int((f["goalieIdForShot"] == 0).sum()),
                "shots_without_shooter": int((f["shooterPlayerId"] == 0).sum()),
            }
        return report
    finally:
        con.close()


# ---- CLI ----------------------------------------------------------------

def main(argv=None):
    from yunopuck.pipeline import current_season, warehouse_path
    parser = argparse.ArgumentParser(description="Land MoneyPuck files (data from MoneyPuck.com)")
    parser.add_argument("--lake", default=os.getenv("YUNOPUCK_LAKE_URL", "lake"))
    sub = parser.add_subparsers(dest="command", required=True)
    land = sub.add_parser("land", help="land shots and team files for a range of seasons")
    land.add_argument("--first", default=SHOTS_FIRST_SEASON)
    land.add_argument("--last", default=None, help="default: the current season")
    land.add_argument("--current", default=None, help="season MoneyPuck still updates (default: today's)")
    land.add_argument("--force", action="store_true")
    land.add_argument("--skip", nargs="*", default=["20202021"], help="seasons to leave out (D11)")
    players = sub.add_parser("land-players", help="land skaters, goalies and lines files (default: the current season)")
    players.add_argument("--first", default=None, help="default: the current season")
    players.add_argument("--last", default=None, help="default: the current season")
    players.add_argument("--current", default=None)
    players.add_argument("--force", action="store_true")
    check = sub.add_parser("check-ids", help="MoneyPuck player and game ids missing from the warehouse")
    check.add_argument("--first", default=SHOTS_FIRST_SEASON)
    check.add_argument("--last", default=None)
    check.add_argument("--warehouse", default=None)
    check.add_argument("--skip", nargs="*", default=["20202021"])
    args = parser.parse_args(argv)

    current = getattr(args, "current", None) or current_season()
    lake = Lake(args.lake)
    if args.command == "land-players":
        stats = land_players(MoneyPuckClient(), lake, history_seasons(args.first or current, args.last or current),
                             current, force=args.force)
        print(stats)
        if stats["failed"]:
            raise SystemExit(1)
        return
    seasons = history_seasons(args.first, args.last or current, args.skip)
    if args.command == "land":
        stats = land_moneypuck(MoneyPuckClient(), lake, seasons, current, force=args.force)
        print(stats)
        if stats["failed"]:
            raise SystemExit(1)
    else:
        report = check_player_ids(lake, args.warehouse or warehouse_path(), seasons)
        print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
