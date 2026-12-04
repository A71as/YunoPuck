"""
Game-time decisions (D21): at 6 pm ET, an hour before the 7 pm ET games, re-pick today's unstarted games against
tonight's active rosters from the NHL API. A pick is updated only where a projected skater or the projected
starter is off the roster and the pick moves 2+ points or flips. The site shows the update; the forward test keeps
scoring the early-afternoon pick. The NHL API doesn't confirm starting goalies or healthy scratches before
puck drop, so those can't trigger an update.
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
    dag_id="yunopuck_game_time",
    description="Update picks where tonight's NHL roster changes the projected starter or lineup",
    schedule="0 18 * * *",            # 6 pm ET all year, an hour before the 7 pm games
    start_date=pendulum.datetime(2026, 12, 1, tz="America/New_York"),   # cron runs on Eastern wall-clock time
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["yunopuck"],
)
def yunopuck_game_time():
    @task
    def repick() -> str:
        return pipeline.repick()

    @task
    def export_predictions() -> int:
        return pipeline.export_predictions()

    @task
    def backup() -> str:
        return pipeline.backup()   # the new picks leave the machine right away (D24)

    repick() >> export_predictions() >> backup()


yunopuck_game_time()
