"""
Per-client rate limiting (token bucket) for the public routes that cost something.

Each Rule names a group of paths and its own budget, so analyzing games never
uses up the login budget. Only the routes listed in a rule are limited.

Client identity is ``request.client.host``. Behind a reverse proxy, uvicorn's
proxy-headers support resolves it from ``X-Forwarded-For`` (the rightmost address
not in ``FORWARDED_ALLOW_IPS``, default 127.0.0.1 and ::1), which a client cannot forge
because nginx appends the real peer on the right. A direct client's header is
ignored, so rotating fake addresses can't bypass the limit. If the proxy reaches
the app from another address (e.g. a Docker bridge such as 172.17.0.1), set
FORWARDED_ALLOW_IPS to it, or every user shares one budget.

The bucket table is an LRU capped at ``max_clients``, so many distinct clients
can't exhaust memory.
"""
import logging
import math
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Callable, List, Optional, Sequence, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Rule:
    name: str
    paths: Tuple[str, ...]
    per_minute: float
    burst: int


class TokenBucket:
    def __init__(self, capacity: int, refill_per_second: float, now: float):
        self.capacity, self.rate = capacity, refill_per_second
        self.tokens, self.updated = float(capacity), now

    def take(self, now: float) -> float:
        """Consume one token. Returns 0 if allowed, else seconds until a token is available."""
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 0.0
        return (1 - self.tokens) / self.rate


def rules_from_env() -> List[Rule]:
    """Limits for the app, overridable per deployment."""
    env = os.getenv
    return [
        Rule("analyze", ("/api/analyze",),
             float(env("ANALYZE_RATE_PER_MINUTE", "30")), int(env("ANALYZE_RATE_BURST", "20"))),
        Rule("auth", ("/api/auth/login", "/api/auth/register"),
             float(env("AUTH_RATE_PER_MINUTE", "10")), int(env("AUTH_RATE_BURST", "5"))),
    ]


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, rules: Sequence[Rule], max_clients: int = 10_000,
                 clock: Callable[[], float] = time.monotonic):
        super().__init__(app)
        self.rules = {path: rule for rule in rules for path in rule.paths}
        self.max_clients, self.clock = max_clients, clock
        self.buckets: "OrderedDict[Tuple[str, str], TokenBucket]" = OrderedDict()
        self.lock = Lock()

    @staticmethod
    def client_id(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def _wait(self, rule: Rule, client: str) -> float:
        now = self.clock()
        key = (rule.name, client)
        with self.lock:
            bucket: Optional[TokenBucket] = self.buckets.pop(key, None)
            if bucket is None:
                bucket = TokenBucket(rule.burst, rule.per_minute / 60.0, now)
                while len(self.buckets) >= self.max_clients:
                    self.buckets.popitem(last=False)   # evict the least recently seen client
            self.buckets[key] = bucket
            return bucket.take(now)

    async def dispatch(self, request: Request, call_next):
        rule = self.rules.get(request.url.path)
        if rule is None:
            return await call_next(request)
        client = self.client_id(request)
        wait = self._wait(rule, client)
        if wait > 0:
            retry = max(1, math.ceil(wait))
            logger.warning("Rate limit exceeded", extra={"rule": rule.name, "client": client})
            return JSONResponse(
                status_code=429,
                content={"detail": f"Too many requests. Please wait {retry} s and try again."},
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
