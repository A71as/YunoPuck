"""
Daily YunoPuck pipeline: land new final games -> load DuckDB -> dbt build -> data-quality checks
-> score shots with the xG model (out-of-fold) -> early picks for the next week's games (provisional, never
graded) -> export predictions to the app database (grades last night's picks). Today's picks are made later, in ``yunopuck_picks`` (noon ET) and ``yunopuck_game_time`` (D21). In parallel, ``land_snapshots`` lands today's
standings and every team's roster and schedule, and ``land_moneypuck`` re-lands the current season's
MoneyPuck files, shots, teams, skaters, goalies and lines (separate branches, so neither ever blocks the games).
``load_warehouse`` also loads whatever roster and MoneyPuck player files the lake holds, ``dbt_build`` seeds the
hand-kept ``data/contracts.csv`` and ``data/cap_ceiling.csv``, and ``export_model_summary`` also fills the
Trade Block page's tables.

Every step is a function in ``yunopuck.pipeline`` (tested without Airflow). Any
task failure posts to Discord through ``on_failure_callback``; a failed data-
quality check fails the last task (and posts its own summary).
"""
import sys
from datetime import datetime, timedelta, timezone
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
    dag_id="yunopuck_daily",
    description="Land new final NHL games, load DuckDB, dbt build, data-quality checks",
    schedule="0 10 * * *",            # 10:00 UTC, after the last West Coast games are final
    start_date=datetime(2026, 12, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,                # DuckDB has one writer
    default_args=DEFAULT_ARGS,
    tags=["yunopuck"],
)
def yunopuck_daily():
    @task
    def land() -> dict:
        return pipeline.land()

    @task
    def load_warehouse() -> dict:
        return pipeline.load()

    @task
    def dbt_build() -> None:
        pipeline.dbt_build()

    @task
    def data_quality() -> None:
        pipeline.quality()

    @task
    def score_shots() -> str:
        return pipeline.score()      # skipped until an xG model is trained

    @task
    def forecast_ahead() -> str:
        return pipeline.forecast_ahead()   # early picks, replaced each morning; the noon forecast stays the official pick

    @task
    def export_predictions() -> int:
        return pipeline.export_predictions()   # into the app DB, where /api/analyze serves them

    @task
    def land_snapshots() -> dict:
        # standings + rosters + schedules; own branch, never blocks the games. The NHL's team season totals (the
        # Tonight page's team view) land in the same branch, and a failure of either still lets the other run.
        try:
            return pipeline.land_snapshots()
        finally:
            pipeline.land_team_stats()

    @task
    def land_moneypuck() -> dict:
        return pipeline.land_moneypuck_all()   # current season's MoneyPuck shots, teams, skaters, goalies, lines; own branch

    @task
    def export_model_summary() -> str:
        path = pipeline.export_model_summary()   # numbers for the site's "Our Model" page
        pipeline.export_trade_block()            # and the Trade Block page's tables, into the same app database
        pipeline.export_team_stats()             # and the Tonight page's team stats (team_season_stats)
        return path

    @task
    def backup() -> str:
        return pipeline.backup()   # D24: live picks, models and app picks to the lake (S3 in production)

    land_snapshots()
    land_moneypuck()
    (land() >> load_warehouse() >> dbt_build() >> data_quality() >> score_shots() >> forecast_ahead()
     >> export_predictions() >> export_model_summary() >> backup())


yunopuck_daily()
