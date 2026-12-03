"""
T0.2d: write and admin endpoints require an admin; request bodies are validated;
JWTs are never signed with a public placeholder secret.

Runs the FastAPI app with TestClient against a throwaway SQLite database
(dependency override on database.get_db). No network.
"""
import pytest
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database

DATE = "2026-12-01"
RESULT = {"home_prob": 62, "away_prob": 38, "confidence": 7, "analysis": "test"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    import auth
    import nhl_daily_predictions as app

    engine = create_engine(f"sqlite:///{tmp_path / 'sec.db'}", connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, "SessionLocal", Session)

    def get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.app.dependency_overrides[database.get_db] = get_db
    db = Session()
    auth.create_user(db, "fan", "fan@example.test", "fan-password-1")
    admin = auth.create_user(db, "boss", "boss@example.test", "boss-password-1")
    auth.set_admin(db, admin.username, True)
    app.store_prediction(db, "New Jersey Devils", "San Jose Sharks", DATE, RESULT)

    def headers(username):
        return {"Authorization": f"Bearer {auth.create_access_token({'sub': username})}"}

    yield TestClient(app.app), headers, db
    app.app.dependency_overrides.clear()
    db.close()
    engine.dispose()


RESULT_BODY = {"home_team": "Devils", "away_team": "Sharks", "game_date": DATE, "winner": "home"}
LOCK_BODY = {"home_team": "Devils", "away_team": "Sharks", "game_date": DATE}

WRITE_CALLS = [
    ("post", "/api/update-result", RESULT_BODY),
    ("post", "/api/predictions/lock", LOCK_BODY),
    ("post", "/api/admin/scrape-results", None),
    ("get", "/api/admin/unresolved-predictions", None),
    ("post", "/api/live-scores/refresh", None),
]


@pytest.mark.parametrize("method, path, body", WRITE_CALLS)
def test_anonymous_callers_get_401(env, method, path, body):
    client, _, _ = env
    resp = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
    assert resp.status_code == 401


@pytest.mark.parametrize("method, path, body", WRITE_CALLS)
def test_non_admin_users_get_403(env, method, path, body):
    client, headers, _ = env
    kw = {"headers": headers("fan")}
    resp = getattr(client, method)(path, json=body, **kw) if body else getattr(client, method)(path, **kw)
    assert resp.status_code == 403


def test_admin_can_record_a_result(env):
    client, headers, db = env
    resp = client.post("/api/update-result", json=RESULT_BODY, headers=headers("boss"))

    assert resp.status_code == 200, resp.text
    pred = db.query(database.Prediction).one()
    db.refresh(pred)
    assert pred.actual_winner == "home" and pred.is_correct is True


def test_admin_can_lock_a_prediction(env):
    client, headers, db = env
    resp = client.post("/api/predictions/lock", json=LOCK_BODY, headers=headers("boss"))

    assert resp.status_code == 200, resp.text
    pred = db.query(database.Prediction).one()
    db.refresh(pred)
    assert pred.is_locked is True


@pytest.mark.parametrize("bad", [
    {"winner": "tie"},
    {"game_date": "12/01/2026"},
    {"home_team": ""},
    {"winner": None},
])
def test_result_body_is_validated(env, bad):
    client, headers, _ = env
    resp = client.post("/api/update-result", json={**RESULT_BODY, **bad}, headers=headers("boss"))
    assert resp.status_code == 422


def test_scrape_days_back_is_bounded(env):
    client, headers, _ = env
    resp = client.post("/api/admin/scrape-results?days_back=500", headers=headers("boss"))
    assert resp.status_code == 422


# ---------- JWT secret ----------

def test_production_refuses_placeholder_or_missing_secret():
    import auth
    for env_vars in ({"ENVIRONMENT": "production"},
                     {"ENVIRONMENT": "production", "SECRET_KEY": "your-secret-key-change-this-in-production"},
                     {"ENVIRONMENT": "production", "JWT_SECRET_KEY": "your-jwt-secret-key-here"}):
        with pytest.raises(RuntimeError):
            auth.resolve_secret_key(env_vars)


def test_secret_comes_from_jwt_secret_key_first():
    import auth
    key = auth.resolve_secret_key({"ENVIRONMENT": "production", "JWT_SECRET_KEY": "k" * 40, "SECRET_KEY": "s" * 40})
    assert key == "k" * 40


def test_development_without_secret_gets_a_random_one():
    import auth
    a, b = auth.resolve_secret_key({}), auth.resolve_secret_key({})
    assert a != b and len(a) >= 32
    assert a not in auth.PLACEHOLDER_SECRETS


def test_tokens_signed_with_the_public_placeholder_are_rejected():
    import auth
    forged = jwt.encode({"sub": "boss"}, "your-secret-key-change-this-in-production", algorithm=auth.ALGORITHM)
    assert auth.decode_access_token(forged) is None
