"""
Data-quality checks on the warehouse.

    python -m yunopuck.quality [--warehouse warehouse/yunopuck.duckdb]

Each run writes one row per check to ``marts.dq_results`` and, if any check
fails and ``DISCORD_WEBHOOK_URL`` is set, posts a summary to Discord. Exit
code 1 when any check fails, so an orchestrator marks the task failed.
"""
import argparse
import json
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Callable, List, NamedTuple, Optional

import duckdb
import requests

from yunopuck.warehouse import tune  # noqa: E402

logger = logging.getLogger(__name__)

# Fields the pipeline cannot work without.
REQUIRED_KEYS = ["id", "season", "gameType", "gameDate", "gameState", "homeTeam", "awayTeam", "plays"]
# Top-level keys seen in the NHL play-by-play payload (2026-27). New keys are a warning, not a failure.
KNOWN_KEYS = REQUIRED_KEYS + [
    "clock", "displayPeriod", "easternUTCOffset", "gameOutcome", "gameScheduleState", "limitedScoring",
    "maxPeriods", "otInUse", "periodDescriptor", "regPeriods", "rosterSpots", "shootoutInUse", "startTimeUTC",
    "summary", "tvBroadcasts", "venue", "venueLocation", "venueUTCOffset",
    "specialEvent",  # outdoor/showcase games (seen in the real backfill)
]

FRESHNESS_WARN_HOURS, FRESHNESS_FAIL_HOURS = 36, 96
MISSING_COORDS_WARN, MISSING_COORDS_FAIL = 0.02, 0.10
# Shot coordinates exist from 2009-10 on (D18); earlier seasons are not held to this check.
XG_FIRST_SEASON = 20092010
RECENT_GAMES = 300      # the coordinate check reads at most this many of the newest games (about two weeks of play)
SHOT_TYPES = ("goal", "shot-on-goal", "missed-shot")   # unblocked attempts


class CheckResult(NamedTuple):
    name: str
    status: str            # pass / warn / fail
    observed: float
    threshold: str
    detail: str = ""


# Every check run_checks makes, in order (the site counts them; tests/test_site_summary.py keeps this in step).
CHECK_NAMES = ("raw_freshness", "duplicate_games", "games_without_plays", "schema_required_keys", "schema_new_keys",
               "shot_missing_coordinates")


def _grade(value: float, warn: float, fail: float) -> str:
    return "fail" if value > fail else "warn" if value > warn else "pass"


def run_checks(con: duckdb.DuckDBPyConnection, now: Optional[datetime] = None) -> List[CheckResult]:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    results = []

    last_load = q("select max(loaded_at) from raw.play_by_play")[0][0]
    age_h = (now - last_load).total_seconds() / 3600 if last_load else float("inf")
    results.append(CheckResult("raw_freshness", _grade(age_h, FRESHNESS_WARN_HOURS, FRESHNESS_FAIL_HOURS),
                               round(age_h, 1), f"warn>{FRESHNESS_WARN_HOURS}h fail>{FRESHNESS_FAIL_HOURS}h",
                               f"last load {last_load}"))

    dupes = q("select count(*) - count(distinct game_id) from raw.play_by_play")[0][0]
    results.append(CheckResult("duplicate_games", "fail" if dupes else "pass", dupes, "0"))

    # the length is read in place: copying every game's plays list out ran out of memory on the 4 GB server
    empty = q("select list(game_id order by game_id) from raw.play_by_play "
              "where coalesce(json_array_length(payload, '$.plays'), 0) = 0")[0][0] or []
    results.append(CheckResult("games_without_plays", "fail" if empty else "pass", len(empty), "0",
                               ", ".join(map(str, empty[:10]))))

    keys = q("select game_id, json_keys(payload) from raw.play_by_play")
    missing = {gid: sorted(set(REQUIRED_KEYS) - set(k)) for gid, k in keys if set(REQUIRED_KEYS) - set(k)}
    results.append(CheckResult("schema_required_keys", "fail" if missing else "pass", len(missing), "0",
                               "; ".join(f"{g}: missing {', '.join(m)}" for g, m in list(missing.items())[:10])))
    new = sorted({key for _, k in keys for key in k} - set(KNOWN_KEYS))
    results.append(CheckResult("schema_new_keys", "warn" if new else "pass", len(new), "0", ", ".join(new)))

    # Only the newest games of the latest load: this check watches incoming data; history is settled by D18. A full
    # rebuild loads every game at once, so the newest game ids are picked first from the small columns. Each game's
    # payload is then fetched as text and its plays counted in Python: sorting rows that carry every payload, and
    # unnesting plays in DuckDB (even one game at a time), ran DuckDB out of its 2 GB on the server.
    recent = [gid for (gid,) in q(f"""
        select game_id from raw.play_by_play
        where season >= {XG_FIRST_SEASON}
          and loaded_at >= (select max(loaded_at) from raw.play_by_play) - interval 1 day
        order by game_date desc, game_id desc
        limit {int(RECENT_GAMES)}
    """)]
    total = no_coords = 0
    for gid in recent:
        (raw,) = con.execute("select payload::varchar from raw.play_by_play where game_id = ?", [gid]).fetchone()
        for play in (json.loads(raw) or {}).get("plays") or []:
            if play.get("typeDescKey") not in SHOT_TYPES:
                continue
            if (play.get("periodDescriptor") or {}).get("periodType") == "SO":
                continue
            details = play.get("details") or {}
            total += 1
            no_coords += details.get("xCoord") is None or details.get("yCoord") is None
    share = no_coords / total if total else 0.0
    results.append(CheckResult("shot_missing_coordinates", _grade(share, MISSING_COORDS_WARN, MISSING_COORDS_FAIL),
                               round(share, 4), f"warn>{MISSING_COORDS_WARN:.0%} fail>{MISSING_COORDS_FAIL:.0%}",
                               f"{no_coords} of {total} unblocked attempts in the latest {int(RECENT_GAMES)} games "
                               f"of the latest load, seasons from {XG_FIRST_SEASON}"))
    return results


def write_results(con: duckdb.DuckDBPyConnection, run_id: str, results: List[CheckResult]) -> None:
    con.execute("create schema if not exists marts")
    con.execute("""create table if not exists marts.dq_results (
        run_id varchar, check_name varchar, status varchar, observed double, threshold varchar,
        detail varchar, checked_at timestamp)""")
    con.executemany("insert into marts.dq_results values (?, ?, ?, ?, ?, ?, now())",
                    [(run_id, r.name, r.status, r.observed, r.threshold, r.detail) for r in results])


def alert(results: List[CheckResult], webhook_url: Optional[str], post: Callable = requests.post) -> bool:
    """Post failed checks to a Discord webhook. Returns True if a message was sent."""
    failed = [r for r in results if r.status == "fail"]
    if not failed:
        return False
    if not webhook_url:
        logger.warning("Data-quality checks failed but DISCORD_WEBHOOK_URL is not set; no alert sent")
        return False
    lines = [f"**YunoPuck data quality: {len(failed)} check(s) failed**"]
    lines += [f"- `{r.name}`: observed {r.observed} ({r.threshold}) {r.detail}".rstrip() for r in failed]
    post(webhook_url, json={"content": "\n".join(lines)[:1900]}, timeout=10)
    return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run data-quality checks on the warehouse")
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    args = parser.parse_args(argv)
    con = tune(duckdb.connect(args.warehouse))
    try:
        results = run_checks(con)
        run_id = uuid.uuid4().hex[:12]
        write_results(con, run_id, results)
    finally:
        con.close()
    for r in results:
        # "name" would collide with LogRecord.name, so the check name goes under "check"
        logger.info("dq check", extra={"check": r.name, "status": r.status, "observed": r.observed,
                                      "threshold": r.threshold, "detail": r.detail})
    alert(results, os.getenv("DISCORD_WEBHOOK_URL"))
    return 1 if any(r.status == "fail" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
