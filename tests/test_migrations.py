"""T4.5: Alembic owns the app database schema. `upgrade head` on an empty database must build exactly
what the SQLAlchemy models describe, so a model change without a migration fails here."""
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

REPO = Path(__file__).resolve().parents[1]


def _config(url):
    cfg = Config(str(REPO / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_head_matches_the_models(tmp_path):
    import database

    url = f"sqlite:///{tmp_path / 'app.db'}"
    command.upgrade(_config(url), "head")
    engine = create_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), database.Base.metadata)
    assert diffs == []


def test_downgrade_to_base_and_back(tmp_path):
    url = f"sqlite:///{tmp_path / 'app.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_model_predictions_gain_a_nullable_context_column(tmp_path):
    """0003: the per-game facts behind "Why this pick"; rows written before it keep working (NULL)."""
    from sqlalchemy import inspect
    url = f"sqlite:///{tmp_path / 'app.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "0002")
    assert "context" not in {c["name"] for c in inspect(create_engine(url)).get_columns("model_predictions")}
    command.upgrade(cfg, "head")
    col = next(c for c in inspect(create_engine(url)).get_columns("model_predictions") if c["name"] == "context")
    assert col["nullable"]
