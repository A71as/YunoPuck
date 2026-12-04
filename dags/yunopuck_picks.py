"""
Early-afternoon picks (D21): at noon ET, before the first puck drop, predict today's games with the
live win model and keep the first prediction per game (the forward test), then put them in the app database.
The lineup-aware model assumes each team's last starting goalie and dressed skaters repeat (projected lineup);
``yunopuck_game_time`` updates a pick if tonight's roster says otherwise.
"""
import sys

import pendulum
from datetime import timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "src"), str(REPO)]

try:  # Airflow 3
    from airflow.sdk import dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task

from yunopuck import pipeline  # noqa: E402

DEFAULT_ARGS = {
    "owner": "yunopuck",
    "retries": 1,
    "retry_delay": timedelta(minutes=10),
    "on_failure_callback": pipeline.notify_failure,
}


@dag(
    dag_id="yunopuck_picks",
    description="Early-afternoon picks from the projected starter and lineup (forward test)",
    schedule="0 12 * * *",            # noon ET all year (17:00 UTC in winter, 16:00 in summer)
    start_date=pendulum.datetime(2026, 12, 1, tz="America/New_York"),   # cron runs on Eastern wall-clock time
    catchup=False,
    max_active_runs=1,                # DuckDB has one writer
    default_args=DEFAULT_ARGS,
    tags=["yunopuck"],
)
def yunopuck_picks():
    @task
    def forecast() -> str:
        return pipeline.forecast()   # first prediction per upcoming game is kept

    @task
    def export_predictions() -> int:
        return pipeline.export_predictions()

    @task
    def backup() -> str:
        return pipeline.backup()   # the new picks leave the machine right away (D24)

    forecast() >> export_predictions() >> backup()


yunopuck_picks()
