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
from concurrent.futures import ThreadPoolExecutor
from typing import Dict

import duckdb
import pandas as pd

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

# One batch of files: DuckDB reads them in parallel (read_text over a list); batch_files maps uri -> key.
LOAD_PBP_BATCH = """
insert into raw.play_by_play
select cast(j->>'$.id' as bigint), cast(j->>'$.season' as integer), cast(j->>'$.gameType' as integer),
       cast(j->>'$.gameDate' as date), j->>'$.homeTeam.abbrev', j->>'$.awayTeam.abbrev', j->>'$.gameState',
       b.source_key, j, now()
from (select filename, cast(content as json) as j from read_text($uris)) r
join batch_files b on b.uri = r.filename
"""


def tune(con: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    """Bound memory for season-scale JSON work (unnesting every play can need tens of GB otherwise)."""
    con.execute(f"set memory_limit = '{os.getenv('PUCKIQ_DUCKDB_MEMORY', '20GB')}'")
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
