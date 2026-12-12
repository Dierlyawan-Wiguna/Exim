"""HTTP security headers and in-memory API rate limiting for the web layer.

This module protects :mod:`app.server` without external dependencies such as
Redis:

* :class:`SecurityHeadersPolicy` attaches OWASP-recommended response headers
  (``Content-Security-Policy``, ``X-Frame-Options``, ``X-Content-Type-Options``,
  ``Referrer-Policy``, ``Permissions-Policy``, and ``Cross-Origin-Opener-Policy``)
  to every HTTP response.
* :class:`SlidingWindowRateLimiter` enforces per-client request quotas across
  configurable endpoint tiers (expensive RAG/search routes vs. public/general
  API routes), returning HTTP ``429 Too Many Requests`` with standard
  ``Retry-After`` and ``X-RateLimit-*`` headers when a client exceeds its quota.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

from fastapi import Request
from starlette.responses import Response


@dataclass(frozen=True)
class RateLimitRule:
    """Quota definition for a category of HTTP endpoints."""

    name: str
    max_requests: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of checking a single request against a :class:`RateLimitRule`."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int
    retry_after_seconds: int
    rule_name: str

    def as_headers(self) -> dict[str, str]:
        """Standard rate-limit metadata headers for HTTP responses."""
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(self.reset_after_seconds),
        }
        if not self.allowed:
            headers["Retry-After"] = str(self.retry_after_seconds)
        return headers


class SlidingWindowRateLimiter:
    """Thread-safe, in-memory sliding-window rate limiter.

    Uses ``time.monotonic()`` by default so quota windows are immune to wall-clock
    adjustments, and periodically prunes idle client buckets to keep memory
    bounded even under high-cardinality traffic.
    """

    def __init__(
        self,
        time_fn: Callable[[], float] = time.monotonic,
        max_tracked_buckets: int = 10_000,
    ) -> None:
        """Initialise an empty limiter with an optional injectable clock."""
        self._time_fn = time_fn
        self._max_tracked_buckets = max_tracked_buckets
        self._buckets: dict[tuple[str, str], tuple[int, deque[float]]] = {}
        self._lock = threading.Lock()
        self._checks_since_prune = 0

    def check(self, rule: RateLimitRule, client_key: str) -> RateLimitDecision:
        """Record an attempt for ``client_key`` under ``rule`` if within quota."""
        if rule.max_requests <= 0 or rule.window_seconds <= 0:
            return RateLimitDecision(
                allowed=True,
                limit=0,
                remaining=0,
                reset_after_seconds=0,
                retry_after_seconds=0,
                rule_name=rule.name,
            )

        now = self._time_fn()
        cutoff = now - rule.window_seconds
        bucket_key = (rule.name, client_key)

        with self._lock:
            self._checks_since_prune += 1
            if (
                self._checks_since_prune >= 256
                or len(self._buckets) >= self._max_tracked_buckets
            ):
                self._prune_expired(now)
                self._checks_since_prune = 0

            entry = self._buckets.get(bucket_key)
            if entry is None:
                timestamps: deque[float] = deque()
                self._buckets[bucket_key] = (rule.window_seconds, timestamps)
            else:
                _, timestamps = entry

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= rule.max_requests:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil(oldest + rule.window_seconds - now))
                return RateLimitDecision(
                    allowed=False,
                    limit=rule.max_requests,
                    remaining=0,
                    reset_after_seconds=retry_after,
                    retry_after_seconds=retry_after,
                    rule_name=rule.name,
                )

            timestamps.append(now)
            oldest = timestamps[0]
            reset_after = max(1, math.ceil(oldest + rule.window_seconds - now))
            remaining = max(0, rule.max_requests - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                limit=rule.max_requests,
                remaining=remaining,
                reset_after_seconds=reset_after,
                retry_after_seconds=0,
                rule_name=rule.name,
            )

    def reset(self) -> None:
        """Clear all tracked client windows (primarily for testing)."""
        with self._lock:
            self._buckets.clear()
            self._checks_since_prune = 0

    def tracked_bucket_count(self) -> int:
        """Number of currently tracked ``(rule, client)`` windows."""
        with self._lock:
            return len(self._buckets)

    def _prune_expired(self, now: float) -> None:
        """Drop buckets whose newest timestamp has already aged out."""
        stale_keys = [
            key
            for key, (window_seconds, timestamps) in self._buckets.items()
            if not timestamps or timestamps[-1] <= now - window_seconds
        ]
        for key in stale_keys:
            del self._buckets[key]


class RateLimitPolicy:
    """Maps incoming HTTP requests to their configured :class:`RateLimitRule`."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        window_seconds: int = 60,
        ask_limit: int = 10,
        search_limit: int = 20,
        public_limit: int = 60,
        api_limit: int = 120,
    ) -> None:
        """Store per-tier quotas sharing a common sliding window duration."""
        self.enabled = enabled
        self.ask_rule = RateLimitRule("ask", ask_limit, window_seconds)
        self.search_rule = RateLimitRule("search", search_limit, window_seconds)
        self.public_rule = RateLimitRule("public", public_limit, window_seconds)
        self.api_rule = RateLimitRule("api", api_limit, window_seconds)

    def rule_for(self, method: str, path: str) -> RateLimitRule | None:
        """Return the rule governing ``(method, path)``, or ``None`` if exempt."""
        if not self.enabled or not path.startswith("/api/"):
            return None

        upper_method = method.upper()
        if upper_method == "POST" and path == "/api/ask":
            return self.ask_rule
        if upper_method == "POST" and path == "/api/search":
            return self.search_rule
        if path.startswith("/api/public/") or path == "/api/auth/me":
            return self.public_rule
        return self.api_rule


def resolve_client_address(request: Request, *, trust_proxy_headers: bool = False) -> str:
    """Identify the caller IP address, optionally honouring proxy headers.

    Proxy headers (``CF-Connecting-IP``, ``X-Forwarded-For``) are ignored unless
    ``trust_proxy_headers`` is enabled so direct callers cannot spoof their IP
    to evade rate limits.
    """
    if trust_proxy_headers:
        cf_ip = request.headers.get("cf-connecting-ip", "").strip()
        if cf_ip:
            return cf_ip
        forwarded_for = request.headers.get("x-forwarded-for", "").strip()
        if forwarded_for:
            first_hop = forwarded_for.split(",", 1)[0].strip()
            if first_hop:
                return first_hop
    return request.client.host if request.client else "unknown"


class SecurityHeadersPolicy:
    """Builds and applies defensive HTTP response headers."""

    #: Strict CSP for the application pages, static scripts, and API responses.
    #: Scripts run exclusively from ``'self'`` (zero inline scripts); styles allow
    #: ``'unsafe-inline'`` for minor dynamic style attributes in ``app.js``;
    #: ``data:`` is allowed on images/fonts for the inline SVG favicon.
    APP_CONTENT_SECURITY_POLICY = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "object-src 'none'"
    )

    #: FastAPI's interactive Swagger/ReDoc UI loads assets from jsDelivr.
    DOCS_CONTENT_SECURITY_POLICY = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data: https://fastapi.tiangolo.com; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "object-src 'none'"
    )

    BASE_HEADERS: dict[str, str] = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }

    def __init__(self, *, enabled: bool = True) -> None:
        """Configure whether security headers are attached to responses."""
        self.enabled = enabled

    def apply(self, response: Response, path: str) -> None:
        """Attach security headers to ``response`` in place."""
        if not self.enabled:
            return
        for header_name, header_value in self.BASE_HEADERS.items():
            response.headers.setdefault(header_name, header_value)

        csp = (
            self.DOCS_CONTENT_SECURITY_POLICY
            if path in {"/docs", "/redoc"} or path.startswith("/docs/")
            else self.APP_CONTENT_SECURITY_POLICY
        )
        response.headers.setdefault("Content-Security-Policy", csp)
