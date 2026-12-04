"""
Backfill one NHL season: land every finished game -> load DuckDB -> dbt build -> data quality.

Trigger by hand with the season parameter, e.g. {"season": "20232024"}. Safe to
re-run: landed games are skipped, unchanged files aren't reloaded, and dbt
replaces reloaded games whole.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "src"), str(REPO)]

try:  # Airflow 3
    from airflow.sdk import Param, dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task
    from airflow.models.param import Param

from yunopuck import pipeline  # noqa: E402


@dag(
    dag_id="yunopuck_backfill",
    description="Backfill one season of NHL play-by-play through the whole pipeline",
    schedule=None,
    start_date=datetime(2026, 12, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "yunopuck", "retries": 1, "retry_delay": timedelta(minutes=10),
                  "on_failure_callback": pipeline.notify_failure},
    params={"season": Param("20252026", type="string", pattern=r"^\d{8}$",
                            description="Season as eight digits, e.g. 20232024")},
    tags=["yunopuck"],
)
def yunopuck_backfill():
    @task
    def land_season(params: dict = None) -> dict:
        return pipeline.land(season=params["season"])

    @task
    def load_warehouse() -> dict:
        return pipeline.load()

    @task
    def dbt_build() -> None:
        pipeline.dbt_build()

    @task
    def data_quality() -> None:
        pipeline.quality()

    land_season() >> load_warehouse() >> dbt_build() >> data_quality()


yunopuck_backfill()
