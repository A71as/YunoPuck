"""The app's Postgres URLs (`postgresql://...`) must resolve to an installed driver.

SQLAlchemy 2.1 maps a bare `postgresql://` to psycopg 3, where 2.0 mapped it to psycopg2; with only
psycopg2 installed the app crashed at import (found by the first `docker compose up`, 2026-12-03).
"""
import pytest
import sqlalchemy as sa


@pytest.mark.parametrize("url", [
    "postgresql://user:pw@localhost:5432/yunopuck",           # docker-compose files, .env.example
    "postgresql+psycopg2://user:pw@localhost:5432/yunopuck",  # explicit psycopg2 still works
])
def test_postgres_url_has_an_installed_driver(url):
    engine = sa.create_engine(url)  # imports the DBAPI module; does not connect
    assert engine.dialect.dbapi is not None
