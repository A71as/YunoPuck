"""
DuckDB warehouse, loaded straight from the lake.

    python -m puckiq.warehouse load      # load new or changed raw files
    python -m puckiq.warehouse rebuild   # delete the warehouse file and reload everything

DuckDB reads each raw file itself (``read_text``). ``raw.load_manifest``
records every file's fingerprint (S3 ETag or MD5), so unchanged files are
skipped and a changed file replaces its rows in one transaction.
"""
import argparse
import logging
import os
from typing import Dict

import duckdb

from puckiq.lake import Lake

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
"""

LOAD_PBP = """
insert into raw.play_by_play
select cast(j->>'$.id' as bigint), cast(j->>'$.season' as integer), cast(j->>'$.gameType' as integer),
       cast(j->>'$.gameDate' as date), j->>'$.homeTeam.abbrev', j->>'$.awayTeam.abbrev', j->>'$.gameState',
       ?, j, now()
from (select cast(content as json) as j from read_text(?))
"""


def tune(con: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    """Bound memory for season-scale JSON work (unnesting every play can need tens of GB otherwise)."""
    con.execute(f"set memory_limit = '{os.getenv('PUCKIQ_DUCKDB_MEMORY', '8GB')}'")
    con.execute("set preserve_insertion_order = false")
    con.execute("set TimeZone = 'UTC'")  # now() and loaded_at in UTC, like the checks' clock
    return con


class Warehouse:
    def __init__(self, path: str, lake: Lake):
        self.path, self.lake = path, lake
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.con = tune(duckdb.connect(path))

    def setup(self) -> None:
        self.con.execute(DDL)

    def query(self, sql: str, params=None):
        return self.con.execute(sql, params or []).fetchall()

    def close(self) -> None:
        self.con.close()

    def load_play_by_play(self) -> Dict[str, int]:
        """Load new or changed play-by-play files. Safe to re-run."""
        manifest = dict(self.query("select source_key, fingerprint from raw.load_manifest"))
        loaded = skipped = 0
        for key in self.lake.list("nhl/play_by_play/"):
            fingerprint = self.lake.fingerprint(key)
            if manifest.get(key) == fingerprint:
                skipped += 1
                continue
            self.con.execute("begin")
            try:
                self.con.execute("delete from raw.play_by_play where source_key = ?", [key])
                self.con.execute(LOAD_PBP, [key, self.lake.uri(key)])
                self.con.execute("insert or replace into raw.load_manifest values (?, ?, 1, now())", [key, fingerprint])
                self.con.execute("commit")
            except Exception:
                self.con.execute("rollback")
                raise
            loaded += 1
        logger.info("Loaded play-by-play", extra={"loaded": loaded, "skipped": skipped})
        return {"loaded": loaded, "skipped": skipped}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Load the DuckDB warehouse from the lake")
    parser.add_argument("command", choices=["load", "rebuild"])
    parser.add_argument("--lake", default=os.getenv("PUCKIQ_LAKE_URL", "lake"))
    parser.add_argument("--warehouse", default=os.getenv("PUCKIQ_WAREHOUSE", "warehouse/puckiq.duckdb"))
    args = parser.parse_args(argv)

    from logging_config import setup_logging
    setup_logging()
    if args.command == "rebuild" and os.path.exists(args.warehouse):
        os.remove(args.warehouse)
    wh = Warehouse(args.warehouse, Lake(args.lake))
    wh.setup()
    print(wh.load_play_by_play())
    wh.close()


if __name__ == "__main__":
    main()
