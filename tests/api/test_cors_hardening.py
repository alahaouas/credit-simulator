"""Tests for explicit CORS method/header allowlists in api/main.py."""
from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import ALLOWED_CORS_HEADERS, ALLOWED_CORS_METHODS, app

client = TestClient(app)


class TestCorsAllowlists:
    def test_methods_and_headers_are_explicit_not_wildcard(self):
        assert "*" not in ALLOWED_CORS_METHODS
        assert "*" not in ALLOWED_CORS_HEADERS
        assert {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"} <= set(ALLOWED_CORS_METHODS)
        assert {"Authorization", "Content-Type", "X-Api-Key"} <= set(ALLOWED_CORS_HEADERS)

    def test_preflight_allows_explicit_auth_and_api_key_headers(self):
        resp = client.options(
            "/api/profiles",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type, X-Api-Key",
            },
        )
        assert resp.status_code == 200
        allowed = resp.headers.get("access-control-allow-headers", "")
        assert "*" not in allowed
        for header in ("Authorization", "Content-Type", "X-Api-Key"):
            assert header.lower() in allowed.lower()
