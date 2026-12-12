from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.config.settings import settings
from app.utils.http import fail


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def clear(self) -> None:
        self._buckets.clear()

    def check(self, client_ip: str, bucket: str, limit: int, window_s: int = 60) -> int:
        now = time.monotonic()
        cutoff = now - window_s
        key = (client_ip, bucket)
        q = self._buckets[key]
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            fail(429, "Too many requests. Try again in a minute.")
        q.append(now)
        return max(0, limit - len(q))


rate_limiter = SlidingWindowRateLimiter()


def rate_limit(limit: int, bucket: str) -> Callable:
    async def _dependency(request: Request) -> None:
        ip = request.client.host if request.client else "127.0.0.1"
        remaining = rate_limiter.check(ip, bucket, limit)
        request.state.rate_limit_headers = {
            "RateLimit-Policy": f"{limit};w=60",
            "RateLimit": f"limit={limit}, remaining={remaining}, reset=60",
        }

    return _dependency


class ApiSecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        started = time.perf_counter()
        path = request.url.path
        is_api = path.startswith("/api")
        origin = request.headers.get("origin")

        if is_api:
            if origin and not settings.is_allowed_origin(origin):
                resp = JSONResponse(
                    status_code=403,
                    content={"error": "Origin not allowed by CORS."},
                )
                resp.headers["Cache-Control"] = "no-store"
                self._log_request(request, resp.status_code, started)
                return resp

            if request.method == "OPTIONS":
                resp = Response(status_code=204)
                self._apply_cors_headers(resp, origin)
                resp.headers["Cache-Control"] = "no-store"
                self._log_request(request, 204, started)
                return resp

            if request.method not in ("GET", "HEAD", "OPTIONS"):
                allowed_origin = bool(origin and settings.is_allowed_origin(origin))
                sec_fetch_site = request.headers.get("sec-fetch-site")
                content_type = (request.headers.get("content-type") or "").lower()
                if (
                    (sec_fetch_site == "cross-site" and not allowed_origin)
                    or not content_type.startswith("application/json")
                ):
                    resp = JSONResponse(
                        status_code=403,
                        content={"error": "Same-site JSON request required."},
                    )
                    self._apply_cors_headers(resp, origin)
                    resp.headers["Cache-Control"] = "no-store"
                    self._log_request(request, 403, started)
                    return resp

                max_bytes = settings.import_limits.request_limit_bytes
                cl_header = request.headers.get("content-length")
                if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={
                            "error": "Upload payload exceeds the server JSON request limit. Reduce source size or excluded overhead."
                        },
                    )
                    self._apply_cors_headers(resp, origin)
                    resp.headers["Cache-Control"] = "no-store"
                    self._log_request(request, 413, started)
                    return resp

                body_bytes = await request.body()
                if len(body_bytes) > max_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={
                            "error": "Upload payload exceeds the server JSON request limit. Reduce source size or excluded overhead."
                        },
                    )
                    self._apply_cors_headers(resp, origin)
                    resp.headers["Cache-Control"] = "no-store"
                    self._log_request(request, 413, started)
                    return resp

        response = await call_next(request)
        if is_api:
            response.headers["Cache-Control"] = "no-store"
            self._apply_cors_headers(response, origin)
            rl_headers = getattr(request.state, "rate_limit_headers", None)
            if isinstance(rl_headers, dict):
                for k, v in rl_headers.items():
                    response.headers[k] = v
            self._log_request(request, response.status_code, started)
        return response

    @staticmethod
    def _apply_cors_headers(response: Response, origin: str | None) -> None:
        if origin and settings.is_allowed_origin(origin):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Authorization"
            )

    @staticmethod
    def _log_request(request: Request, status_code: int, started: float) -> None:
        if settings.node_env == "test":
            return
        ms = round((time.perf_counter() - started) * 1000)
        print(f"[HTTP] {request.method} {request.url.path} {status_code} {ms}ms")
