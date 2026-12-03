"""An existing app database is upgraded in place: columns added to the models since it was created are added."""
import pytest
from sqlalchemy import create_engine, inspect, text


@pytest.fixture
def old_db(tmp_path):
    """A database created by an older version of the app: no users.is_admin, no confidence stats."""
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as con:
        con.execute(text("""create table users (id integer primary key, email varchar(255), username varchar(100),
                            hashed_password varchar(255), is_active boolean, is_premium boolean,
                            created_at datetime, updated_at datetime)"""))
        con.execute(text("insert into users (id, email, username, hashed_password, is_active, is_premium) "
                         "values (1, 'a@example.test', 'a', 'x', 1, 0)"))
        con.execute(text("""create table accuracy_stats (id integer primary key, user_id integer,
                            total_predictions integer, correct_predictions integer, updated_at datetime)"""))
        con.execute(text("insert into accuracy_stats (id, total_predictions, correct_predictions) values (1, 10, 6)"))
    return engine


def columns(engine, table):
    return {c["name"] for c in inspect(engine).get_columns(table)}


def test_missing_columns_are_added_with_their_defaults(old_db):
    from database import upgrade_schema
    added = upgrade_schema(old_db)

    assert "users.is_admin" in added and "accuracy_stats.high_confidence_total" in added
    assert {"is_admin"} <= columns(old_db, "users")
    assert {"high_confidence_total", "low_confidence_correct", "best_teams"} <= columns(old_db, "accuracy_stats")
    with old_db.connect() as con:
        assert con.execute(text("select is_admin from users where id = 1")).scalar() in (0, False)
        assert con.execute(text("select total_predictions, high_confidence_total from accuracy_stats")).one() == (10, 0)


def test_upgrade_is_idempotent_and_creates_missing_tables(old_db):
    from database import upgrade_schema
    upgrade_schema(old_db)

    assert upgrade_schema(old_db) == []
    assert {"predictions", "model_predictions"} <= set(inspect(old_db).get_table_names())


def test_the_orm_works_on_an_upgraded_database(old_db):
    from sqlalchemy.orm import sessionmaker
    from database import AccuracyStats, User, upgrade_schema
    upgrade_schema(old_db)
    session = sessionmaker(bind=old_db)()

    assert session.query(User).one().is_admin is False
    assert session.query(AccuracyStats).one().high_confidence_total == 0


def test_a_required_column_without_a_default_is_refused(tmp_path):
    from sqlalchemy import Column, Integer, MetaData, Table
    from database import upgrade_schema
    engine = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    with engine.begin() as con:
        con.execute(text("create table t (id integer primary key)"))
    meta = MetaData()
    Table("t", meta, Column("id", Integer, primary_key=True), Column("must", Integer, nullable=False))

    with pytest.raises(RuntimeError, match="t.must"):
        upgrade_schema(engine, metadata=meta)


def test_the_app_upgrades_the_database_on_startup(monkeypatch):
    from fastapi.testclient import TestClient
    import nhl_daily_predictions as app_module
    calls = []

    class Updater:
        def __init__(self, *a):
            pass

        async def start_monitoring(self):
            pass

        async def stop_monitoring(self):
            pass

    monkeypatch.setattr(app_module, "init_db", lambda: calls.append("init_db"))
    monkeypatch.setattr(app_module, "LiveScoreUpdater", Updater)
    monkeypatch.setattr(app_module, "run_scheduler", lambda: None)
    with TestClient(app_module.app):
        pass
    assert calls == ["init_db"]
