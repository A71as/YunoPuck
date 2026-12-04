"""
Land raw NHL data in the lake.

    python -m yunopuck.ingest backfill --season 20242025 [--max-games N] [--force]
    python -m yunopuck.ingest game --season 20242025 --game-id 2024020001
    python -m yunopuck.ingest snapshots --season 20262027 [--date 2026-12-03]

Keys are deterministic, so a game that is already landed is skipped without a
request (resumable), and ``--force`` overwrites the same key. Every backfill
attempt is appended to ``_journal/backfill_<season>.jsonl``.
"""
import argparse
import json
import logging
import os
from datetime import date, datetime, timezone
from typing import Dict

from yunopuck.lake import Lake
from yunopuck.nhl import GameNotFound, NHLClient, season_game_ids

logger = logging.getLogger(__name__)


FINAL_STATES = {"OFF", "FINAL"}


def land_game(client: NHLClient, lake: Lake, season: str, game_id: int, force: bool = False) -> str:
    """Fetch, validate and store one finished game's play-by-play.

    Returns 'landed', 'skipped' (already in the lake) or 'not_final' (scheduled
    or in progress: nothing is written, so a later run lands the final version)."""
    key = lake.play_by_play_key(season, game_id)
    if not force and lake.exists(key):
        return "skipped"
    payload = client.play_by_play(game_id)  # raises GameNotFound / ValidationError / HTTPError
    if payload.get("gameState") not in FINAL_STATES:
        return "not_final"
    lake.put_json(key, payload)
    return "landed"


def backfill_season(client: NHLClient, lake: Lake, season: str, game_type: int = 2,
                    stop_after_missing: int = 5, stop_after_not_final: int = 25,
                    max_games: int = None, force: bool = False) -> Dict[str, int]:
    """Land every finished game of a season in id order.

    Stops after ``stop_after_missing`` consecutive missing ids (end of season) or
    ``stop_after_not_final`` consecutive unplayed games (caught up to today)."""
    stats = {"landed": 0, "skipped": 0, "failed": 0, "missing": 0, "not_final": 0}
    journal, missing_run, not_final_run = [], 0, 0
    for n, game_id in enumerate(season_game_ids(season, game_type)):
        if max_games is not None and n >= max_games:
            break
        entry = {"game_id": game_id}
        try:
            entry["status"] = land_game(client, lake, season, game_id, force=force)
            missing_run = 0
            not_final_run = not_final_run + 1 if entry["status"] == "not_final" else 0
        except GameNotFound:
            entry["status"] = "missing"
            missing_run += 1
        except Exception as e:  # noqa: BLE001 - journal it and keep going
            entry.update(status="failed", error=str(e))
            missing_run = 0
            logger.error(f"Game {game_id} failed: {e}")
        stats[entry["status"]] += 1
        entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        journal.append(json.dumps(entry))
        if missing_run >= stop_after_missing or not_final_run >= stop_after_not_final:
            break
    lake.append_lines(f"_journal/backfill_{season}.jsonl", journal)
    logger.info("Backfill finished", extra={"season": season, **stats})
    return stats


class SeasonMismatch(ValueError):
    """The standings for the requested date belong to a different season."""


def land_snapshots(client: NHLClient, lake: Lake, season: str, day: date) -> Dict[str, int]:
    """Land the standings for ``day``, then the roster and club schedule of every team in them.

    Snapshots are overwritten on every run (same key), so re-running a day is safe. The team list
    comes from the standings, so relocations (ARI -> UTA) need no hard-coded list. A team that
    fails is journaled and skipped; the caller decides whether a partial run is an error."""
    standings = client.standings(day)
    seasons = {str(row["seasonId"]) for row in standings["standings"]}
    if not standings["standings"]:
        raise ValueError(f"Standings for {day} list no teams (offseason date?)")
    if seasons != {str(season)}:
        raise SeasonMismatch(f"Standings for {day} are season {sorted(seasons)}, not {season}")
    teams = sorted({row["teamAbbrev"]["default"] for row in standings["standings"]})

    stats = {"standings": 0, "rosters": 0, "schedules": 0, "failed": 0}
    journal = []

    def record(key, status, error=None):
        entry = {"key": key, "status": status, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if error:
            entry["error"] = error
        journal.append(json.dumps(entry))

    key = lake.standings_key(season, day)
    lake.put_json(key, standings)
    stats["standings"] += 1
    record(key, "landed")
    for team in teams:
        for kind, key, fetch in (("rosters", lake.roster_key(season, team), client.roster),
                                 ("schedules", lake.schedule_key(season, team), client.club_schedule)):
            try:
                lake.put_json(key, fetch(team, season))
                stats[kind] += 1
                record(key, "landed")
            except Exception as e:  # noqa: BLE001 - journal it and keep going
                stats["failed"] += 1
                record(key, "failed", str(e))
                logger.error(f"Snapshot {key} failed: {e}")
    lake.append_lines(f"_journal/snapshots_{season}.jsonl", journal)
    logger.info("Snapshots finished", extra={"season": season, "date": day.isoformat(), **stats})
    return stats


def land_team_summary(client: NHLClient, lake: Lake, season: str) -> str:
    """Land every team's season totals (one NHL stats API request) under a fixed key, overwritten on each run.
    Returns the lake key. Nothing is written if the request fails or the payload has no teams."""
    payload = client.team_summary(season)
    if not payload.get("data"):
        raise ValueError(f"NHL team summary for {season} lists no teams")
    key = lake.team_summary_key(season)
    lake.put_json(key, payload)
    lake.append_lines(f"_journal/team_summary_{season}.jsonl", [json.dumps(
        {"key": key, "status": "landed", "teams": len(payload["data"]),
         "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})])
    logger.info("Team summary landed", extra={"season": season, "teams": len(payload["data"])})
    return key


def history_seasons(first: str, last: str, skip=()) -> list:
    """Seasons from ``first`` to ``last`` inclusive ('20052006' .. '20252026'), minus ``skip``."""
    start, end = int(first[:4]), int(last[:4])
    return [f"{y}{y + 1}" for y in range(start, end + 1) if f"{y}{y + 1}" not in set(skip)]


def backfill_history(client: NHLClient, lake: Lake, seasons: list, game_type: int = 2) -> Dict[str, Dict[str, int]]:
    """Backfill several seasons in order. Resumable: re-running skips everything already landed."""
    summary = {}
    for season in seasons:
        summary[season] = backfill_season(client, lake, season, game_type)
        logger.info(f"Season {season} done: {summary[season]}")
        print(season, summary[season], flush=True)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Land raw NHL data in the lake")
    parser.add_argument("--lake", default=os.getenv("YUNOPUCK_LAKE_URL", "lake"))
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("backfill", help="land a whole season of play-by-play")
    b.add_argument("--season", required=True, help="e.g. 20242025")
    b.add_argument("--game-type", type=int, default=2, help="2 = regular season, 3 = playoffs")
    b.add_argument("--max-games", type=int)
    b.add_argument("--force", action="store_true")
    h = sub.add_parser("history", help="land many seasons (default: 2005-06 to 2025-26, skipping 2020-21)")
    h.add_argument("--first", default="20052006")
    h.add_argument("--last", default="20252026")
    h.add_argument("--skip", nargs="*", default=["20202021"])
    h.add_argument("--game-type", type=int, default=2)
    g = sub.add_parser("game", help="land one game")
    g.add_argument("--season", required=True)
    g.add_argument("--game-id", type=int, required=True)
    g.add_argument("--force", action="store_true")
    s = sub.add_parser("snapshots", help="land standings for a date plus every team's roster and schedule")
    s.add_argument("--season", required=True)
    s.add_argument("--date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD (default: today)")
    args = parser.parse_args(argv)

    from logging_config import setup_logging
    setup_logging()
    lake, client = Lake(args.lake), NHLClient()
    if args.command == "backfill":
        print(backfill_season(client, lake, args.season, args.game_type, max_games=args.max_games, force=args.force))
    elif args.command == "history":
        backfill_history(client, lake, history_seasons(args.first, args.last, args.skip), args.game_type)
    elif args.command == "snapshots":
        stats = land_snapshots(client, lake, args.season, args.date)
        print(stats)
        if stats["failed"]:
            raise SystemExit(1)
    else:
        print(land_game(client, lake, args.season, args.game_id, force=args.force))


if __name__ == "__main__":
    main()
