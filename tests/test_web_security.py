"""Tests for HTTP security headers and API sliding-window rate limiting."""

from __future__ import annotations

from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.authentication import AuthenticationService, PasswordHasher
from app.rag import QuestionRequest, RagEngine, StreamEvent
from app.retrieval import HybridRetriever
from app.server import RagWebApplication
from app.web_security import (
    RateLimitPolicy,
    RateLimitRule,
    SecurityHeadersPolicy,
    SlidingWindowRateLimiter,
)

TEST_GUEST_PASSWORD = "sandi-uji-keamanan"


class FakeClock:
    """Deterministic clock for testing sliding-window expiry without sleeping."""

    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def scripted_stream_answer(engine: RagEngine, request: QuestionRequest) -> Iterator[StreamEvent]:
    yield StreamEvent("sources", {"citations": []})
    yield StreamEvent("token", {"text": "ok"})
    yield StreamEvent("done", {"elapsed_seconds": 0.01})


@pytest.fixture
def security_client(isolated_settings, monkeypatch) -> TestClient:
    """TestClient with tight, deterministic rate limits for HTTP testing."""
    isolated_settings.guest_username = "guest"
    isolated_settings.guest_password_hash = PasswordHasher().hash(TEST_GUEST_PASSWORD)
    isolated_settings.session_secret = "rahasia-keamanan"
    isolated_settings.rate_limit_window_seconds = 60
    isolated_settings.rate_limit_ask_requests = 2
    isolated_settings.rate_limit_search_requests = 3
    isolated_settings.rate_limit_public_requests = 4
    isolated_settings.rate_limit_api_requests = 10
    isolated_settings.rate_limit_trust_proxy = True

    monkeypatch.setattr(RagEngine, "stream_answer", scripted_stream_answer)
    monkeypatch.setattr(HybridRetriever, "retrieve", lambda *args, **kwargs: [])

    application = RagWebApplication(
        isolated_settings, authentication=AuthenticationService(isolated_settings)
    )
    return TestClient(application.api)


@pytest.fixture
def signed_in_security_client(security_client: TestClient) -> TestClient:
    response = security_client.post(
        "/api/auth/login",
        json={"username": "guest", "password": TEST_GUEST_PASSWORD},
    )
    assert response.status_code == 200
    return security_client


class TestSlidingWindowRateLimiter:
    def test_allows_up_to_limit_then_blocks_until_window_expires(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(time_fn=clock)
        rule = RateLimitRule("search", max_requests=3, window_seconds=10)

        for expected_remaining in (2, 1, 0):
            decision = limiter.check(rule, "10.0.0.1")
            assert decision.allowed is True
            assert decision.remaining == expected_remaining

        blocked = limiter.check(rule, "10.0.0.1")
        assert blocked.allowed is False
        assert blocked.remaining == 0
        assert blocked.retry_after_seconds == 10

        # Advancing past the 10-second window opens the quota again.
        clock.advance(10.1)
        reopened = limiter.check(rule, "10.0.0.1")
        assert reopened.allowed is True
        assert reopened.remaining == 2

    def test_isolates_clients_and_rules_independently(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(time_fn=clock)
        search_rule = RateLimitRule("search", max_requests=1, window_seconds=60)
        ask_rule = RateLimitRule("ask", max_requests=1, window_seconds=60)

        assert limiter.check(search_rule, "10.0.0.1").allowed is True
        assert limiter.check(search_rule, "10.0.0.1").allowed is False
        # Another IP and another rule both retain their own quota.
        assert limiter.check(search_rule, "10.0.0.2").allowed is True
        assert limiter.check(ask_rule, "10.0.0.1").allowed is True

    def test_prunes_expired_buckets_to_bound_memory(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(time_fn=clock, max_tracked_buckets=5)
        rule = RateLimitRule("public", max_requests=2, window_seconds=10)

        for idx in range(5):
            assert limiter.check(rule, f"192.0.2.{idx}").allowed is True
        assert limiter.tracked_bucket_count() == 5

        clock.advance(15.0)
        # Next check triggers pruning of the 5 expired buckets.
        assert limiter.check(rule, "192.0.2.99").allowed is True
        assert limiter.tracked_bucket_count() == 1


class TestRateLimitPolicy:
    def test_assigns_expected_rules_and_exempts_static_pages(self):
        policy = RateLimitPolicy(
            enabled=True, window_seconds=60, ask_limit=10, search_limit=20, public_limit=60, api_limit=120
        )
        assert policy.rule_for("POST", "/api/ask").name == "ask"
        assert policy.rule_for("POST", "/api/search").name == "search"
        assert policy.rule_for("GET", "/api/public/overview").name == "public"
        assert policy.rule_for("GET", "/api/auth/me").name == "public"
        assert policy.rule_for("GET", "/api/sessions").name == "api"
        assert policy.rule_for("GET", "/") is None
        assert policy.rule_for("GET", "/app") is None
        assert policy.rule_for("GET", "/static/landing.css") is None


class TestSecurityHeadersHttp:
    @pytest.mark.parametrize("path", ["/", "/static/landing.css", "/api/public/overview"])
    def test_public_routes_include_all_owasp_security_headers(self, security_client: TestClient, path: str):
        response = security_client.get(path)
        assert response.status_code == 200
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert response.headers["cross-origin-opener-policy"] == "same-origin"
        assert response.headers["content-security-policy"] == SecurityHeadersPolicy.APP_CONTENT_SECURITY_POLICY

    def test_unauthenticated_401_and_303_responses_still_carry_security_headers(self, security_client: TestClient):
        api_denied = security_client.get("/api/status")
        assert api_denied.status_code == 401
        assert api_denied.headers["x-frame-options"] == "DENY"
        assert "script-src 'self'" in api_denied.headers["content-security-policy"]

        page_redirect = security_client.get("/app", follow_redirects=False)
        assert page_redirect.status_code == 303
        assert page_redirect.headers["x-frame-options"] == "DENY"

    def test_docs_route_receives_swagger_compatible_csp(self, signed_in_security_client: TestClient):
        docs_response = signed_in_security_client.get("/docs")
        assert docs_response.status_code == 200
        assert docs_response.headers["content-security-policy"] == SecurityHeadersPolicy.DOCS_CONTENT_SECURITY_POLICY
        assert docs_response.headers["x-frame-options"] == "DENY"

    def test_signed_in_app_and_sse_stream_include_security_headers(self, signed_in_security_client: TestClient):
        app_page = signed_in_security_client.get("/app")
        assert app_page.status_code == 200
        assert app_page.headers["content-security-policy"] == SecurityHeadersPolicy.APP_CONTENT_SECURITY_POLICY

        sse_resp = signed_in_security_client.post("/api/ask", json={"question": "apa itu PIB?"})
        assert sse_resp.status_code == 200
        assert sse_resp.headers["x-content-type-options"] == "nosniff"
        assert sse_resp.headers["x-ratelimit-limit"] == "2"
        assert sse_resp.headers["x-ratelimit-remaining"] == "1"


class TestRateLimitingHttp:
    def test_search_burst_is_throttled_with_429_and_retry_after(self, signed_in_security_client: TestClient):
        attacker = {"X-Forwarded-For": "198.51.100.10"}
        for expected_remaining in ("2", "1", "0"):
            ok = signed_in_security_client.post(
                "/api/search", json={"question": "tarif impor"}, headers=attacker
            )
            assert ok.status_code == 200
            assert ok.headers["x-ratelimit-limit"] == "3"
            assert ok.headers["x-ratelimit-remaining"] == expected_remaining

        blocked = signed_in_security_client.post(
            "/api/search", json={"question": "tarif impor"}, headers=attacker
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        assert blocked.headers["x-ratelimit-remaining"] == "0"
        assert blocked.headers["x-frame-options"] == "DENY"
        assert "Terlalu banyak permintaan" in blocked.json()["detail"]

        # Another client IP is unaffected by the attacker's burst.
        other_user = signed_in_security_client.post(
            "/api/search",
            json={"question": "tarif impor"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert other_user.status_code == 200

    def test_ask_burst_is_throttled_before_reaching_engine(self, signed_in_security_client: TestClient):
        attacker = {"X-Forwarded-For": "198.51.100.20"}
        assert signed_in_security_client.post("/api/ask", json={"question": "1"}, headers=attacker).status_code == 200
        assert signed_in_security_client.post("/api/ask", json={"question": "2"}, headers=attacker).status_code == 200
        blocked = signed_in_security_client.post("/api/ask", json={"question": "3"}, headers=attacker)
        assert blocked.status_code == 429

    def test_proxy_headers_ignored_when_trust_proxy_is_disabled(self, isolated_settings, monkeypatch):
        isolated_settings.rate_limit_public_requests = 2
        isolated_settings.rate_limit_trust_proxy = False
        app = RagWebApplication(isolated_settings, authentication=AuthenticationService(isolated_settings))
        client = TestClient(app.api)

        assert client.get("/api/public/overview", headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
        assert client.get("/api/public/overview", headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
        # Even with a spoofed header, testclient shares one real client address and gets throttled.
        spoofed = client.get("/api/public/overview", headers={"X-Forwarded-For": "3.3.3.3"})
        assert spoofed.status_code == 429
