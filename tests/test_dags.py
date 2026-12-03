"""T4.1/T4.4: DAG files import cleanly and have the intended shape. Needs Airflow (runs in WSL; skipped elsewhere)."""
from pathlib import Path

import pytest

pytest.importorskip("airflow")

DAGS = Path(__file__).resolve().parent.parent / "dags"


@pytest.fixture(scope="module")
def dagbag():
    try:
        from airflow.dag_processing.dagbag import DagBag  # Airflow 3.x (examples are off by default)
        return DagBag(dag_folder=str(DAGS))
    except ImportError:
        from airflow.models import DagBag  # Airflow 2.x
        return DagBag(dag_folder=str(DAGS), include_examples=False)


def test_no_import_errors(dagbag):
    assert dagbag.import_errors == {}


def chain(dag, start=None):
    order = []
    task = dag.get_task(start) if start else next(t for t in dag.tasks if not t.upstream_list)
    while task:
        order.append(task.task_id)
        task = task.downstream_list[0] if task.downstream_list else None
    return order


def test_daily_dag_runs_the_steps_in_order(dagbag):
    dag = dagbag.dags["puckiq_daily"]
    assert chain(dag, "land") == ["land", "load_warehouse", "dbt_build", "data_quality", "score_shots", "forecast",
                                  "export_predictions", "export_model_summary"]
    assert dag.max_active_runs == 1 and dag.catchup is False


def test_daily_snapshots_are_a_separate_branch(dagbag):
    """A failed roster or schedule snapshot alerts, but never blocks the game pipeline."""
    snap = dagbag.dags["puckiq_daily"].get_task("land_snapshots")
    assert snap.upstream_list == [] and snap.downstream_list == []
    roots = sorted(t.task_id for t in dagbag.dags["puckiq_daily"].tasks if not t.upstream_list)
    assert roots == ["land", "land_moneypuck", "land_snapshots"]


def test_daily_moneypuck_is_a_separate_branch(dagbag):
    """MoneyPuck being down or changing its files must not block our own NHL pipeline."""
    mp = dagbag.dags["puckiq_daily"].get_task("land_moneypuck")
    assert mp.upstream_list == [] and mp.downstream_list == []


def test_backfill_dag_takes_a_validated_season(dagbag):
    dag = dagbag.dags["puckiq_backfill"]
    assert chain(dag) == ["land_season", "load_warehouse", "dbt_build", "data_quality"]
    assert dag.params["season"] == "20252026"


@pytest.mark.parametrize("dag_id", ["puckiq_daily", "puckiq_backfill"])
def test_every_task_alerts_on_failure(dagbag, dag_id):
    from puckiq.pipeline import notify_failure
    for t in dagbag.dags[dag_id].tasks:
        callbacks = t.on_failure_callback if isinstance(t.on_failure_callback, list) else [t.on_failure_callback]
        assert notify_failure in callbacks, t.task_id


@pytest.mark.parametrize("module", ["xgboost", "sklearn", "joblib", "duckdb", "fsspec"])
def test_model_step_dependencies_import_in_the_airflow_env(module):
    """score_shots/forecast load pickled sklearn/XGBoost pipelines; a missing package fails the task at run time."""
    import importlib
    importlib.import_module(module)
