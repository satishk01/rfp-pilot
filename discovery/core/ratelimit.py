"""Rate limiting — per-API-key token bucket, production hygiene.

Commercial multi-team deployments need abuse/fairness controls so one team's
batch job can't starve everyone else. This is an in-memory fixed-window limiter:
`RATE_LIMIT_RPM` requests per minute per API key (and per tenant via the same
key). For multi-replica deployments swap `_Bucket` storage for Redis; the
middleware contract stays identical.
"""
from __future__ import annotations

import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window per-key limiter. Skips /health and /docs."""

    EXEMPT_PREFIXES = ("/health", "/docs", "/openapi.json", "/redoc")

    def __init__(self, app, requests_per_minute: int = 0):
        super().__init__(app)
        self.rpm = requests_per_minute
        self._window: dict[str, tuple[int, float]] = {}  # key -> (count, window_start)

    async def dispatch(self, request: Request, call_next):
        if self.rpm <= 0 or request.url.path.startswith(self.EXEMPT_PREFIXES):
            return await call_next(request)

        key = request.headers.get("x-api-key") or request.client.host or "anon"
        now = time.time()
        count, start = self._window.get(key, (0, now))
        if now - start >= 60.0:
            count, start = 0, now
        if count >= self.rpm:
            return JSONResponse(
                {"detail": f"Rate limit exceeded ({self.rpm} req/min). Retry shortly."},
                status_code=429,
                headers={"Retry-After": str(int(60 - (now - start)) or 1)})
        self._window[key] = (count + 1, start)
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.rpm)
        response.headers["X-RateLimit-Remaining"] = str(max(0, self.rpm - count - 1))
        return response
