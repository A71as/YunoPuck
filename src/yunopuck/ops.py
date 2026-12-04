"""
Backup and restore (D24): everything that can't be rebuilt from the lake goes to ``backups/<stamp>/`` in the lake
(S3 in production), and a new machine restores it without overwriting anything it already has.

    python -m yunopuck.ops backup                   # also runs at the end of the daily and picks DAGs
    python -m yunopuck.ops restore [--stamp ...]    # on a new machine, after the warehouse is rebuilt from the lake
    python -m yunopuck.ops sync-lake --to s3://bucket/prefix   # one-time copy of the local lake to S3

What is backed up:
- warehouse: the live picks (``marts.forward_predictions``), game-time updates, backtested picks and the model
  metrics history. Everything else in the warehouse is rebuilt from the lake with dbt.
- model artifacts: ``model.pkl`` is git-ignored, so the trained models exist nowhere else.
- app database: picks and grades (``predictions``), served predictions and the model summary. User accounts are
  left out on purpose (password hashes stay on the server); restored picks lose their user link.

Restore only adds: a pick, file or row the machine already has is kept as it is, so it is safe to re-run and it
can never rewrite a pick that was made before the game.
"""
import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import duckdb
import pandas as pd

from yunopuck.lake import Lake

PREFIX = "backups"
# table -> primary key (None: append-only history, restored row by row)
WAREHOUSE_TABLES = {"forward_predictions": "game_id", "pick_updates": "game_id",
                    "backtest_predictions": "game_id", "ml_metrics": None}
APP_TABLES = {"predictions": "id", "model_predictions": "game_id", "model_summary": "id"}


def _to_parquet(df: pd.DataFrame) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.parquet")
        con = duckdb.connect()
        con.register("df", df)
        con.execute(f"copy (select * from df) to '{path}' (format parquet)")
        con.close()
        return Path(path).read_bytes()


def _from_parquet(data: bytes) -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.parquet")
        Path(path).write_bytes(data)
        con = duckdb.connect()
        df = con.execute(f"select * from read_parquet('{path}')").df()
        con.close()
        return df


def _marts_tables(con) -> set:
    return {t for (t,) in con.execute(
        "select table_name from information_schema.tables where table_schema = 'marts'").fetchall()}


def backup(lake: Lake, warehouse: str, artifacts: str, session_factory, stamp: Optional[str] = None) -> dict:
    """Write one backup under backups/<stamp>/ and point backups/LATEST.json at it. Returns the manifest."""
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    base = f"{PREFIX}/{stamp}"
    manifest = {"stamp": stamp, "warehouse": {}, "artifacts": [], "app": {}}

    con = duckdb.connect(warehouse, read_only=True)
    try:
        present = _marts_tables(con)
        for table in WAREHOUSE_TABLES:
            if table in present:
                df = con.execute(f"select * from marts.{table}").df()
                lake.put_bytes(f"{base}/warehouse/{table}.parquet", _to_parquet(df))
                manifest["warehouse"][table] = len(df)
    finally:
        con.close()

    root = Path(artifacts)
    for f in sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []:
        rel = f.relative_to(root).as_posix()
        lake.put_bytes(f"{base}/artifacts/{rel}", f.read_bytes())
        manifest["artifacts"].append(rel)

    session = session_factory()
    try:
        engine = session.get_bind()
        from sqlalchemy import inspect
        existing = set(inspect(engine).get_table_names())
        for table in APP_TABLES:
            if table in existing:
                df = pd.read_sql_table(table, engine)
                lake.put_bytes(f"{base}/app/{table}.parquet", _to_parquet(df))
                manifest["app"][table] = len(df)
    finally:
        session.close()

    lake.put_json(f"{base}/manifest.json", manifest)
    lake.put_json(f"{PREFIX}/LATEST.json", {"stamp": stamp})
    return manifest


def latest_stamp(lake: Lake) -> str:
    return lake.get_json(f"{PREFIX}/LATEST.json")["stamp"]


def _restore_warehouse(lake: Lake, base: str, manifest: dict, warehouse: str) -> dict:
    added = {}
    Path(warehouse).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(warehouse)
    try:
        con.execute("create schema if not exists marts")
        for table in manifest["warehouse"]:
            src = _from_parquet(lake.fs.cat_file(lake._path(f"{base}/warehouse/{table}.parquet")))
            con.register("src", src)
            if table not in _marts_tables(con):
                con.execute(f"create table marts.{table} as select * from src limit 0")
            before = con.execute(f"select count(*) from marts.{table}").fetchall()[0][0]
            key = WAREHOUSE_TABLES.get(table)
            cols = ", ".join(f'"{c}"' for c in src.columns)
            if key:
                con.execute(f"insert into marts.{table} by name select * from src "
                            f"where {key} not in (select {key} from marts.{table})")
            else:
                con.execute(f"insert into marts.{table} by name "
                            f"(select {cols} from src except select {cols} from marts.{table})")
            added[table] = con.execute(f"select count(*) from marts.{table}").fetchall()[0][0] - before
            con.unregister("src")
    finally:
        con.close()
    return added


def _restore_artifacts(lake: Lake, base: str, manifest: dict, artifacts: str) -> tuple:
    written, conflicts = [], []
    for rel in manifest["artifacts"]:
        data = lake.fs.cat_file(lake._path(f"{base}/artifacts/{rel}"))
        target = Path(artifacts) / rel
        if target.exists():
            if target.read_bytes() != data:
                conflicts.append(rel)      # the machine has its own version: keep it
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(rel)
    return written, conflicts


def _app_value(column: str, value):
    """A backed-up value as the app database takes it. game_date is varchar(10) in Postgres (SQLite never checked),
    and old rows hold '2025-10-31 00:00:00'."""
    if pd.isna(value):
        return None
    if column == "game_date":
        return str(value)[:10]
    return value.to_pydatetime() if isinstance(value, pd.Timestamp) else value


def _restore_app(lake: Lake, base: str, manifest: dict, session_factory) -> dict:
    import database
    added = {}
    session = session_factory()
    try:
        engine = session.get_bind()
        database.Base.metadata.create_all(bind=engine)
        for table_name in manifest["app"]:
            table, key = database.Base.metadata.tables[table_name], APP_TABLES[table_name]
            df = _from_parquet(lake.fs.cat_file(lake._path(f"{base}/app/{table_name}.parquet")))
            if "user_id" in df.columns:
                df["user_id"] = None           # accounts aren't backed up
            have = {k for (k,) in session.execute(table.select().with_only_columns(table.c[key]))}
            rows = [{c: _app_value(c, v) for c, v in r.items() if c in table.c}
                    for r in df.to_dict("records") if r[key] not in have]
            if rows:
                session.execute(table.insert(), rows)
            added[table_name] = len(rows)
        session.commit()
        if engine.dialect.name == "postgresql":    # explicit ids were inserted: move the id sequences past them
            from sqlalchemy import text
            for table_name, key in APP_TABLES.items():
                if key == "id":
                    session.execute(text(f"select setval(pg_get_serial_sequence('{table_name}', 'id'), "
                                         f"coalesce((select max(id) from {table_name}), 1))"))
            session.commit()
    finally:
        session.close()
    return added


def restore(lake: Lake, warehouse: str, artifacts: str, session_factory, stamp: Optional[str] = None) -> dict:
    """Add what the backup has and this machine doesn't. Never overwrites a row or a file."""
    stamp = stamp or latest_stamp(lake)
    base = f"{PREFIX}/{stamp}"
    manifest = lake.get_json(f"{base}/manifest.json")
    written, conflicts = _restore_artifacts(lake, base, manifest, artifacts)
    return {"stamp": stamp,
            "warehouse": _restore_warehouse(lake, base, manifest, warehouse),
            "artifacts": written, "conflicts": conflicts,
            "app": _restore_app(lake, base, manifest, session_factory)}


def sync_lake(src: Lake, dst: Lake, prefix: str = "") -> dict:
    """Copy every file under ``prefix`` that ``dst`` lacks or holds with a different size (one-time move of the
    local lake to S3, D24). Safe to re-run after an interruption."""
    copied = skipped = nbytes = 0
    for key in src.list(prefix):
        size = src.fs.size(src._path(key))
        if dst.exists(key) and dst.fs.size(dst._path(key)) == size:
            skipped += 1
            continue
        dst.put_bytes(key, src.fs.cat_file(src._path(key)))
        copied, nbytes = copied + 1, nbytes + size
    return {"copied": copied, "skipped": skipped, "bytes": nbytes}


def main(argv: Optional[list] = None) -> None:
    import sys
    from yunopuck.pipeline import REPO, artifacts_dir, lake_url, warehouse_path
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))
    import database
    parser = argparse.ArgumentParser(description="Back up or restore what the lake can't rebuild (D24)")
    parser.add_argument("action", choices=["backup", "restore", "sync-lake"])
    parser.add_argument("--stamp", help="restore this backup instead of the latest")
    parser.add_argument("--to", help="sync-lake: destination lake URL, e.g. s3://bucket/prefix")
    args = parser.parse_args(argv)
    lake, wh, art = Lake(lake_url()), warehouse_path(), artifacts_dir()
    if args.action == "sync-lake":
        if not args.to:
            parser.error("sync-lake needs --to")
        print(json.dumps(sync_lake(lake, Lake(args.to)), indent=2))
        return
    result = (backup(lake, wh, art, database.SessionLocal) if args.action == "backup"
              else restore(lake, wh, art, database.SessionLocal, stamp=args.stamp))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
