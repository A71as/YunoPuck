"""T0.2i: per-client rate limiting on the public routes that cost something (/api/analyze, login, register)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware import RateLimitMiddleware, Rule


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_app(clock, max_clients=10_000, behind_proxy=False):
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, clock=clock, max_clients=max_clients,
                       rules=[Rule("analyze", ("/api/analyze",), per_minute=6, burst=3),
                              Rule("auth", ("/api/auth/login", "/api/auth/register"), per_minute=2, burst=2)])

    @app.post("/api/analyze")
    def analyze():
        return {"ok": True}

    @app.post("/api/auth/login")
    def login():
        return {"ok": True}

    @app.get("/api/games/{day}")
    def games(day: str):
        return {"ok": True}

    if behind_proxy:   # what uvicorn does in production: TestClient's peer "testclient" plays nginx
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
        wrapped = ProxyHeadersMiddleware(app, trusted_hosts=["testclient"])
        wrapped.fastapi_app = app
        return wrapped
    return app


def limiter_of(app):
    layer = getattr(app, "fastapi_app", app).middleware_stack
    while not isinstance(layer, RateLimitMiddleware):
        layer = layer.app
    return layer


@pytest.fixture
def clock():
    return Clock()


def test_a_burst_is_allowed_then_429_with_retry_after(clock):
    client = TestClient(make_app(clock))
    assert [client.post("/api/analyze").status_code for _ in range(3)] == [200, 200, 200]

    r = client.post("/api/analyze")
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "10"           # 6/min = one token every 10 s
    assert "Too many requests" in r.json()["detail"]   # the front end shows `detail`


def test_tokens_refill_over_time(clock):
    client = TestClient(make_app(clock))
    for _ in range(3):
        client.post("/api/analyze")
    assert client.post("/api/analyze").status_code == 429

    clock.now += 10
    assert client.post("/api/analyze").status_code == 200
    assert client.post("/api/analyze").status_code == 429


def test_routes_have_separate_budgets_and_other_routes_are_not_limited(clock):
    client = TestClient(make_app(clock))
    for _ in range(3):
        client.post("/api/analyze")
    assert client.post("/api/auth/login").status_code == 200
    assert all(client.get("/api/games/2026-12-04").status_code == 200 for _ in range(20))


def test_spoofed_forwarded_for_does_not_bypass_the_limit(clock):
    client = TestClient(make_app(clock))   # a direct client: its header is ignored
    codes = [client.post("/api/analyze", headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code
             for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_behind_a_trusted_proxy_each_real_client_has_its_own_budget(clock):
    # TestClient's peer address is "testclient"; nginx appends the real client on the right
    client = TestClient(make_app(clock, behind_proxy=True))
    for _ in range(3):
        client.post("/api/analyze", headers={"X-Forwarded-For": "198.51.100.7"})
    assert client.post("/api/analyze", headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 429
    assert client.post("/api/analyze", headers={"X-Forwarded-For": "198.51.100.8"}).status_code == 200
    # a client-supplied value on the left can't escape: the rightmost untrusted address is used
    assert client.post("/api/analyze", headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.7"}).status_code == 429


def test_the_client_table_is_bounded(clock):
    app = make_app(clock, max_clients=50, behind_proxy=True)
    client = TestClient(app)
    for i in range(500):
        client.post("/api/analyze", headers={"X-Forwarded-For": f"10.0.{i // 250}.{i % 250}"})
    assert len(limiter_of(app).buckets) <= 50


def test_the_app_limits_analyze(monkeypatch):
    """Wired into the real app with limits from the environment."""
    import importlib
    monkeypatch.setenv("ANALYZE_RATE_PER_MINUTE", "60")
    monkeypatch.setenv("ANALYZE_RATE_BURST", "2")
    import nhl_daily_predictions
    app_module = importlib.reload(nhl_daily_predictions)
    try:
        client = TestClient(app_module.app)
        codes = [client.post("/api/analyze", json={"game_id": 1}).status_code for _ in range(3)]
        assert codes[2] == 429 and 429 not in codes[:2]
        assert client.get("/health").status_code == 200
    finally:
        monkeypatch.undo()
        importlib.reload(nhl_daily_predictions)   # later tests get the app with the default limits
