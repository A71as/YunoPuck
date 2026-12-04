"""
DuckDB warehouse, loaded straight from the lake.

    python -m yunopuck.warehouse load      # load new or changed raw files
    python -m yunopuck.warehouse rebuild   # recreate the warehouse from the lake (keeps the forward test)

DuckDB reads each raw file itself (``read_text``). ``raw.load_manifest``
records every file's fingerprint (S3 ETag or MD5), so unchanged files are
skipped and a changed file replaces its rows in one transaction.
"""
import argparse
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Dict

import duckdb
import pandas as pd

from yunopuck.lake import Lake

logger = logging.getLogger(__name__)

DDL = """
create schema if not exists raw;
create schema if not exists staging;
create schema if not exists marts;

create table if not exists raw.play_by_play (
    game_id      bigint primary key,
    season       integer not null,
    game_type    integer not null,
    game_date    date not null,
    home_abbrev  varchar not null,
    away_abbrev  varchar not null,
    game_state   varchar,
    source_key   varchar not null,
    payload      json not null,
    loaded_at    timestamp not null
);

create table if not exists raw.load_manifest (
    source_key   varchar primary key,
    fingerprint  varchar not null,
    row_count    integer not null,
    loaded_at    timestamp not null
);

-- The payload's two big lists, one row per element, and the rest of it as a small summary, split a batch of games
-- at a time (split_lists): reading every whole payload at once in dbt ran out of memory at 2 GB on the 4 GB server. No primary keys: DuckDB keeps those
-- indexes in memory, and a game's rows are always replaced together.
create table if not exists raw.plays (
    game_id      bigint not null,
    play         json not null
);

create table if not exists raw.roster_spots (
    game_id      bigint not null,
    spot         json not null
);

-- Each payload minus those two lists (~1.4 KB instead of ~140 KB): the game-level fields stg_games reads.
create table if not exists raw.games (
    game_id      bigint not null,
    game         json not null
);

-- Which version of each game is split: a reloaded game gets a new loaded_at and is split again.
create table if not exists raw.split_games (
    game_id      bigint primary key,
    loaded_at    timestamp not null
);

-- Trade Block sources (T5.x): NHL roster snapshots and MoneyPuck's season player files, one lake file each.
-- A reloaded file replaces its own rows (delete by source_key, insert), so loads are idempotent.
create table if not exists raw.nhl_rosters (
    source_key   varchar primary key,
    season       integer not null,
    team         varchar not null,
    payload      json not null,
    loaded_at    timestamp not null
);

create table if not exists raw.moneypuck_skaters (
    source_key        varchar not null,
    season            integer not null,
    player_id         bigint not null,
    name              varchar,
    team              varchar,
    position          varchar,
    situation         varchar not null,
    games_played      integer,
    icetime_seconds   double,
    game_score        double,
    goals             double,
    primary_assists   double,
    secondary_assists double,
    onice_xgf         double,
    onice_xga         double,
    loaded_at         timestamp not null
);

create table if not exists raw.moneypuck_goalies (
    source_key        varchar not null,
    season            integer not null,
    player_id         bigint not null,
    name              varchar,
    team              varchar,
    situation         varchar not null,
    games_played      integer,
    icetime_seconds   double,
    xgoals            double,
    goals             double,
    shots_on_goal     double,
    loaded_at         timestamp not null
);

create table if not exists raw.moneypuck_lines (
    source_key        varchar not null,
    season            integer not null,
    line_id           varchar,
    name              varchar not null,
    team              varchar not null,
    position          varchar not null,
    situation         varchar not null,
    games_played      integer,
    icetime_seconds   double,
    loaded_at         timestamp not null
);

-- Team view sources: MoneyPuck's team file (one row per team and situation) and the NHL's team season totals.
create table if not exists raw.moneypuck_teams (
    source_key        varchar not null,
    season            integer not null,
    team              varchar,
    situation         varchar not null,
    games_played      integer,
    icetime_seconds   double,
    xgoals_for        double,
    xgoals_against    double,
    goals_for         double,
    goals_against     double,
    shot_attempts_for double,
    shot_attempts_against double,
    corsi_pct         double,
    loaded_at         timestamp not null
);

create table if not exists raw.nhl_team_summary (
    source_key        varchar not null,
    season            integer not null,
    team              varchar,
    team_id           integer,
    team_name         varchar not null,
    games_played      integer,
    wins              integer,
    losses            integer,
    ot_losses         integer,
    points            integer,
    goals_for         integer,
    goals_against     integer,
    goals_for_per_game double,
    goals_against_per_game double,
    power_play_pct    double,
    penalty_kill_pct  double,
    loaded_at         timestamp not null
);
"""

# The games of one batch (split_batch.game_id) whose plays and roster spots are replaced together.
SPLIT_BATCH = """
delete from raw.plays where game_id in (select game_id from split_batch);
delete from raw.roster_spots where game_id in (select game_id from split_batch);
delete from raw.games where game_id in (select game_id from split_batch);
insert into raw.plays
select game_id, unnest(cast(payload -> '$.plays' as json[]))
from raw.play_by_play where game_id in (select game_id from split_batch);
insert into raw.roster_spots
select game_id, unnest(cast(payload -> '$.rosterSpots' as json[]))
from raw.play_by_play where game_id in (select game_id from split_batch);
insert into raw.games
select game_id, json_merge_patch(payload, '{"plays": null, "rosterSpots": null}')
from raw.play_by_play where game_id in (select game_id from split_batch);
insert or replace into raw.split_games
select game_id, loaded_at from raw.play_by_play where game_id in (select game_id from split_batch);
"""

# One batch of files: DuckDB reads them in parallel (read_text over a list); batch_files maps uri -> key.
LOAD_PBP_BATCH = """
insert into raw.play_by_play
select cast(j->>'$.id' as bigint), cast(j->>'$.season' as integer), cast(j->>'$.gameType' as integer),
       cast(j->>'$.gameDate' as date), j->>'$.homeTeam.abbrev', j->>'$.awayTeam.abbrev', j->>'$.gameState',
       b.source_key, j, now()
from (select filename, cast(content as json) as j from read_text($uris)) r
join batch_files b on b.uri = r.filename
"""


# MoneyPuck names a season by its start year in the file (2026); the warehouse uses 20262027 everywhere.
_MP_SEASON = "cast(try_cast(r.season as integer) * 10001 + 1 as integer)"

# table -> (lake prefix, insert ... select over read_csv(all_varchar); $key is the source_key). Only the columns
# the pipeline uses are kept; the validators in moneypuck.py guarantee they exist.
PLAYER_FILE_LOADS = {
    "moneypuck_skaters": ("moneypuck/skaters/", f"""
        insert into raw.moneypuck_skaters
        select $key, {_MP_SEASON}, try_cast(playerId as bigint), name, team, position, situation,
               try_cast(games_played as integer), try_cast(icetime as double), try_cast(gameScore as double),
               try_cast(I_F_goals as double), try_cast(I_F_primaryAssists as double),
               try_cast(I_F_secondaryAssists as double), try_cast(OnIce_F_xGoals as double),
               try_cast(OnIce_A_xGoals as double), now()
        from read_csv($uri, header = true, all_varchar = true, hive_partitioning = false) as r"""),
    "moneypuck_goalies": ("moneypuck/goalies/", f"""
        insert into raw.moneypuck_goalies
        select $key, {_MP_SEASON}, try_cast(playerId as bigint), name, team, situation,
               try_cast(games_played as integer), try_cast(icetime as double), try_cast(xGoals as double),
               try_cast(goals as double), try_cast(ongoal as double), now()
        from read_csv($uri, header = true, all_varchar = true, hive_partitioning = false) as r"""),
    "moneypuck_lines": ("moneypuck/lines/", f"""
        insert into raw.moneypuck_lines
        select $key, {_MP_SEASON}, lineId, name, team, position, situation,
               try_cast(games_played as integer), try_cast(icetime as double), now()
        from read_csv($uri, header = true, all_varchar = true, hive_partitioning = false) as r"""),
}


def tune(con: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    """Bound memory for season-scale JSON work (unnesting every play can need tens of GB otherwise)."""
    con.execute(f"set memory_limit = '{os.getenv('YUNOPUCK_DUCKDB_MEMORY') or '20GB'}'")
    con.execute("set preserve_insertion_order = false")
    con.execute("set TimeZone = 'UTC'")  # now() and loaded_at in UTC, like the checks' clock
    return con


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def configure_s3(con: duckdb.DuckDBPyConnection) -> None:
    """Let DuckDB read s3:// objects: load httpfs and create a session-only secret (never persisted).
    Uses AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY when set, otherwise the AWS credential chain;
    YUNOPUCK_S3_ENDPOINT (e.g. http://localhost:9000) targets MinIO or a mock with path-style URLs."""
    from urllib.parse import urlparse
    con.execute("install httpfs; load httpfs")
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
    if os.getenv("AWS_ACCESS_KEY_ID"):
        parts = ["type s3", f"key_id {_quote(os.environ['AWS_ACCESS_KEY_ID'])}",
                 f"secret {_quote(os.getenv('AWS_SECRET_ACCESS_KEY', ''))}", f"region {_quote(region)}"]
        if os.getenv("AWS_SESSION_TOKEN"):
            parts.append(f"session_token {_quote(os.environ['AWS_SESSION_TOKEN'])}")
    else:
        con.execute("install aws; load aws")
        parts = ["type s3", "provider credential_chain", f"region {_quote(region)}"]
    endpoint = os.getenv("YUNOPUCK_S3_ENDPOINT")
    if endpoint:
        e = urlparse(endpoint)
        parts += [f"endpoint {_quote(e.netloc)}", "url_style 'path'", f"use_ssl {str(e.scheme == 'https').lower()}"]
    con.execute(f"create or replace temporary secret yunopuck_s3 ({', '.join(parts)})")


class Warehouse:
    def __init__(self, path: str, lake: Lake):
        self.path, self.lake = path, lake
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.con = tune(duckdb.connect(path))
        if not lake.is_local:
            configure_s3(self.con)

    def setup(self) -> None:
        self.con.execute(DDL)

    def query(self, sql: str, params=None):
        return self.con.execute(sql, params or []).fetchall()

    def close(self) -> None:
        self.con.close()

    def load_play_by_play(self, batch_size: int = 500, workers: int = 16) -> Dict[str, int]:
        """Load new or changed play-by-play files. Safe to re-run.

        Fingerprints are computed in a thread pool, and changed files are loaded in batches:
        DuckDB reads each batch in parallel, and each batch commits (rows + manifest) as one
        transaction. A bad file rolls back only its batch; the next run picks up from there."""
        manifest = dict(self.query("select source_key, fingerprint from raw.load_manifest"))
        keys = self.lake.list("nhl/play_by_play/")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fingerprints = dict(zip(keys, pool.map(self.lake.fingerprint, keys)))
        changed = [k for k in keys if manifest.get(k) != fingerprints[k]]
        for i in range(0, len(changed), batch_size):
            batch = changed[i:i + batch_size]
            frame = pd.DataFrame({"source_key": batch, "uri": [self.lake.uri(k) for k in batch],
                                  "fingerprint": [fingerprints[k] for k in batch]})
            self.con.register("batch_files", frame)
            self.con.execute("begin")
            try:
                self.con.execute("delete from raw.play_by_play where source_key in (select source_key from batch_files)")
                self.con.execute(LOAD_PBP_BATCH, {"uris": frame["uri"].tolist()})
                self.con.execute("""insert or replace into raw.load_manifest
                                    select source_key, fingerprint, 1, now() from batch_files""")
                self.con.execute("commit")
            except Exception:
                self.con.execute("rollback")
                raise
            finally:
                self.con.unregister("batch_files")
        loaded, skipped = len(changed), len(keys) - len(changed)
        logger.info("Loaded play-by-play", extra={"loaded": loaded, "skipped": skipped})
        self.split_lists(batch_size=batch_size)
        return {"loaded": loaded, "skipped": skipped}

    def load_trade_block_sources(self) -> Dict[str, int]:
        """Load the landed NHL roster snapshots and MoneyPuck skaters/goalies/lines files into their raw tables.
        A file is loaded when its fingerprint differs from the manifest's; its old rows are replaced in one
        transaction. Safe to re-run; an empty lake loads nothing."""
        manifest = dict(self.query("select source_key, fingerprint from raw.load_manifest"))
        loaded = skipped = 0
        todo = [(table, key) for table, (prefix, _) in PLAYER_FILE_LOADS.items() for key in self.lake.list(prefix)]
        todo += [("nhl_rosters", key) for key in self.lake.list("nhl/roster/")]
        for table, key in todo:
            fingerprint = self.lake.fingerprint(key)
            if manifest.get(key) == fingerprint:
                skipped += 1
                continue
            self.con.execute("begin")
            try:
                if table == "nhl_rosters":
                    parts = dict(p.split("=", 1) for p in key.split("/") if "=" in p)
                    self.con.execute("delete from raw.nhl_rosters where source_key = ?", [key])
                    self.con.execute("insert into raw.nhl_rosters values (?, ?, ?, ?, now())",
                                     [key, int(parts["season"]), parts["team"].removesuffix(".json"),
                                      self.lake.get_text(key)])
                else:
                    self.con.execute(f"delete from raw.{table} where source_key = ?", [key])
                    self.con.execute(PLAYER_FILE_LOADS[table][1], {"key": key, "uri": self.lake.uri(key)})
                rows = self.con.execute(f"select count(*) from raw.{table} where source_key = ?", [key]).fetchone()[0]
                self.con.execute("insert or replace into raw.load_manifest values (?, ?, ?, now())",
                                 [key, fingerprint, rows])
                self.con.execute("commit")
            except Exception:
                self.con.execute("rollback")
                raise
            loaded += 1
        logger.info("Loaded Trade Block sources", extra={"loaded": loaded, "skipped": skipped})
        return {"loaded": loaded, "skipped": skipped}

    def _mp_teams_select(self, uri: str) -> str:
        """Insert-select for one MoneyPuck teams file. Columns the pipeline only prefers (shot attempts, Corsi %)
        become null when a file lacks them, so a changed header never blocks the load."""
        have = {r[0] for r in self.con.execute(
            f"describe select * from read_csv({_quote(uri)}, header = true, all_varchar = true)").fetchall()}

        def col(name):
            return f"try_cast(r.{name} as double)" if name in have else "null::double"
        code = ("case upper(r.team) when 'N.J' then 'NJD' when 'T.B' then 'TBL' when 'S.J' then 'SJS' "
                "when 'L.A' then 'LAK' else upper(r.team) end")
        return f"""
            insert into raw.moneypuck_teams
            select $key, {_MP_SEASON}, {code}, r.situation, try_cast(r.games_played as integer),
                   try_cast(r.iceTime as double), try_cast(r.xGoalsFor as double), try_cast(r.xGoalsAgainst as double),
                   try_cast(r.goalsFor as double), try_cast(r.goalsAgainst as double), {col('shotAttemptsFor')},
                   {col('shotAttemptsAgainst')}, {col('corsiPercentage')}, now()
            from read_csv($uri, header = true, all_varchar = true, hive_partitioning = false) as r"""

    def _insert_team_summary(self, key: str) -> None:
        """Replace one NHL team-summary file's rows. The team abbreviation comes from the registry in teams.py
        (any known spelling of the full name); a name it does not know is kept with a null team."""
        import json
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[2])
        if root not in sys.path:
            sys.path.append(root)
        from teams import team_abbrev
        parts = dict(p.split("=", 1) for p in key.split("/") if "=" in p)
        season = int(parts["season"])
        self.con.execute("delete from raw.nhl_team_summary where source_key = ?", [key])
        for t in json.loads(self.lake.get_text(key)).get("data", []):
            self.con.execute(
                "insert into raw.nhl_team_summary values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())",
                [key, season, team_abbrev(t.get("teamFullName")), t.get("teamId"), t.get("teamFullName"),
                 t.get("gamesPlayed"), t.get("wins"), t.get("losses"), t.get("otLosses"), t.get("points"),
                 t.get("goalsFor"), t.get("goalsAgainst"), t.get("goalsForPerGame"), t.get("goalsAgainstPerGame"),
                 t.get("powerPlayPct"), t.get("penaltyKillPct")])

    def load_team_sources(self) -> Dict[str, int]:
        """Load the landed MoneyPuck team files and NHL team-summary files into their raw tables (the team view's
        sources). Same rules as ``load_trade_block_sources``: a file loads when its fingerprint changed, its old rows
        are replaced in one transaction, an empty lake loads nothing."""
        manifest = dict(self.query("select source_key, fingerprint from raw.load_manifest"))
        loaded = skipped = 0
        todo = [("moneypuck_teams", k) for k in self.lake.list("moneypuck/teams/")]
        todo += [("nhl_team_summary", k) for k in self.lake.list("nhl/team_summary/")]
        for table, key in todo:
            fingerprint = self.lake.fingerprint(key)
            if manifest.get(key) == fingerprint:
                skipped += 1
                continue
            self.con.execute("begin")
            try:
                if table == "nhl_team_summary":
                    self._insert_team_summary(key)
                else:
                    self.con.execute("delete from raw.moneypuck_teams where source_key = ?", [key])
                    uri = self.lake.uri(key)
                    self.con.execute(self._mp_teams_select(uri), {"key": key, "uri": uri})
                rows = self.con.execute(f"select count(*) from raw.{table} where source_key = ?", [key]).fetchone()[0]
                self.con.execute("insert or replace into raw.load_manifest values (?, ?, ?, now())",
                                 [key, fingerprint, rows])
                self.con.execute("commit")
            except Exception:
                self.con.execute("rollback")
                raise
            loaded += 1
        logger.info("Loaded team sources", extra={"loaded": loaded, "skipped": skipped})
        return {"loaded": loaded, "skipped": skipped}

    def split_lists(self, batch_size: int = 500) -> int:
        """Split each game's plays and roster spots into rows (raw.plays, raw.roster_spots) and keep the rest of its
        payload as a small summary (raw.games), for games loaded or
        reloaded since they were last split. Safe to re-run; a warehouse loaded before this existed is backfilled.
        Each batch commits on its own, so memory holds one batch of games, never the whole history."""
        todo = [g for (g,) in self.query("""
            select p.game_id from raw.play_by_play p left join raw.split_games s using (game_id)
            where s.game_id is null or s.loaded_at <> p.loaded_at order by p.game_id""")]
        for i in range(0, len(todo), batch_size):
            self.con.register("split_batch", pd.DataFrame({"game_id": todo[i:i + batch_size]}))
            self.con.execute("begin")
            try:
                self.con.execute(SPLIT_BATCH)
                self.con.execute("commit")
            except Exception:
                self.con.execute("rollback")
                raise
            finally:
                self.con.unregister("split_batch")
        if todo:
            logger.info("Split plays and roster spots", extra={"games": len(todo)})
        return len(todo)


# Tables that cannot be regenerated from the lake: predictions are made before the games, and the metrics
# log records past training runs. `rebuild` carries them over; everything else is recomputed.
KEEP_ON_REBUILD = ("forward_predictions", "ml_metrics")


def rebuild(path: str, lake: Lake) -> Dict:
    """Recreate the warehouse from the lake, keeping KEEP_ON_REBUILD tables.

    The old file is moved aside, not deleted, until the new one is loaded and the kept tables are copied
    into it. If anything fails, the old warehouse is put back unchanged. Run `dbt build` and the score step
    afterwards to recreate the marts."""
    old = path + ".rebuild-old"
    for leftover in (old, path + ".wal"):
        if os.path.exists(leftover):
            os.remove(leftover)
    had_old = os.path.exists(path)
    if had_old:
        os.replace(path, old)
    kept: Dict[str, int] = {}
    try:
        wh = Warehouse(path, lake)
        try:
            wh.setup()
            stats = wh.load_play_by_play()
            if had_old:
                wh.con.execute(f"attach '{old}' as old_wh (read_only)")
                present = {t for (t,) in wh.con.execute(
                    "select table_name from information_schema.tables "
                    "where table_catalog = 'old_wh' and table_schema = 'marts'").fetchall()}
                for table in (t for t in KEEP_ON_REBUILD if t in present):
                    wh.con.execute(f"create table marts.{table} as select * from old_wh.marts.{table}")
                    kept[table] = wh.con.execute(f"select count(*) from marts.{table}").fetchone()[0]
                wh.con.execute("detach old_wh")
        finally:
            wh.close()
    except BaseException:
        if had_old:
            for partial in (path, path + ".wal"):
                if os.path.exists(partial):
                    os.remove(partial)
            os.replace(old, path)
        raise
    if had_old:
        os.remove(old)
    return {**stats, "kept": kept}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Load the DuckDB warehouse from the lake")
    parser.add_argument("command", choices=["load", "rebuild"])
    parser.add_argument("--lake", default=os.getenv("YUNOPUCK_LAKE_URL", "lake"))
    parser.add_argument("--warehouse", default=os.getenv("YUNOPUCK_WAREHOUSE", "warehouse/yunopuck.duckdb"))
    args = parser.parse_args(argv)

    from logging_config import setup_logging
    setup_logging()
    if args.command == "rebuild":
        print(rebuild(args.warehouse, Lake(args.lake)))
        return
    wh = Warehouse(args.warehouse, Lake(args.lake))
    wh.setup()
    print(wh.load_play_by_play())
    wh.close()


if __name__ == "__main__":
    main()
