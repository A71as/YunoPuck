"""
Pipeline steps, as plain functions the Airflow DAGs call (and tests call directly).

    land -> load -> dbt_build -> quality

Paths come from environment variables so the same code runs on Windows, in
WSL under Airflow, and later on a server:

    PUCKIQ_LAKE_URL      lake root (default: <repo>/lake; s3://... later)
    PUCKIQ_WAREHOUSE     DuckDB file (default: <repo>/warehouse/puckiq.duckdb)
    PUCKIQ_DBT           dbt executable (default: dbt)
    DISCORD_WEBHOOK_URL  where failures are posted (optional)
"""
import logging
import os
import subprocess
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Optional

import duckdb
import requests

from puckiq.ingest import backfill_season
from puckiq.lake import Lake
from puckiq.nhl import NHLClient
from puckiq import quality as dq
from puckiq.warehouse import Warehouse

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]


class DataQualityFailed(Exception):
    """At least one data-quality check failed."""


def lake_url() -> str:
    return os.getenv("PUCKIQ_LAKE_URL", str(REPO / "lake"))


def warehouse_path() -> str:
    return os.getenv("PUCKIQ_WAREHOUSE", str(REPO / "warehouse" / "puckiq.duckdb"))


def current_season(today: Optional[date] = None) -> str:
    """'20262027' from September 2026 through August 2027 (the offseason keeps the season that ended)."""
    today = today or date.today()
    start = today.year if today.month >= 9 else today.year - 1
    return f"{start}{start + 1}"


def land(season: Optional[str] = None, client: Optional[NHLClient] = None, lake: Optional[Lake] = None,
         today: Optional[date] = None) -> Dict[str, int]:
    """Land every finished game of the season not yet in the lake (resumable)."""
    season = season or current_season(today)
    return backfill_season(client or NHLClient(), lake or Lake(lake_url()), season)


def load(warehouse: Optional[str] = None, lake: Optional[Lake] = None) -> Dict[str, int]:
    wh = Warehouse(warehouse or warehouse_path(), lake or Lake(lake_url()))
    try:
        wh.setup()
        return wh.load_play_by_play()
    finally:
        wh.close()


def dbt_build(run: Callable = subprocess.run, dbt: Optional[str] = None, project_dir: Optional[str] = None,
              warehouse: Optional[str] = None) -> None:
    """`dbt build` (models + tests) against the warehouse; raises if any model or test fails."""
    project_dir = project_dir or str(REPO / "dbt" / "puckiq")
    env = dict(os.environ, PUCKIQ_WAREHOUSE=warehouse or warehouse_path())
    run([dbt or os.getenv("PUCKIQ_DBT", "dbt"), "build", "--project-dir", project_dir, "--profiles-dir", project_dir],
        env=env, check=True, cwd=project_dir)


def quality(warehouse: Optional[str] = None, webhook: Optional[str] = None, post: Callable = requests.post) -> list:
    """Run data-quality checks, record them, alert on failure, and fail the task if any check failed."""
    con = duckdb.connect(warehouse or warehouse_path())
    try:
        results = dq.run_checks(con)
        dq.write_results(con, os.getenv("AIRFLOW_CTX_DAG_RUN_ID", "manual"), results)
    finally:
        con.close()
    dq.alert(results, webhook if webhook is not None else os.getenv("DISCORD_WEBHOOK_URL"), post=post)
    failed = [r.name for r in results if r.status == "fail"]
    if failed:
        raise DataQualityFailed(", ".join(failed))
    return results


def notify_failure(context: dict, webhook: Optional[str] = None, post: Callable = requests.post) -> bool:
    """Airflow on_failure_callback: post which DAG/task failed, and why, to Discord."""
    webhook = webhook if webhook is not None else os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook:
        logger.warning("Task failed but DISCORD_WEBHOOK_URL is not set; no alert sent")
        return False
    ti = context.get("task_instance")
    lines = [
        f"**PuckIQ pipeline failure**: `{context['dag'].dag_id}` / `{getattr(ti, 'task_id', '?')}`",
        f"run: {context.get('logical_date', '?')}, try {getattr(ti, 'try_number', '?')}",
        f"error: {context.get('exception', 'unknown')}",
    ]
    if getattr(ti, "log_url", None):
        lines.append(f"log: {ti.log_url}")
    post(webhook, json={"content": "\n".join(lines)[:1900]}, timeout=10)
    return True
