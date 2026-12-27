"""Tests for api/main.py — CORS origin configuration."""
from __future__ import annotations

import importlib
import sys
from unittest.mock import patch


def _api_modules() -> dict:
    return {name: mod for name, mod in sys.modules.items() if name.split(".")[0] == "api"}


def _reload_app(env: dict[str, str]):
    """Return api.main's CORS origins as computed with a patched environment.

    The original modules are put back afterwards. Other test files hold references to
    them, so patching "api.x" by name would otherwise miss the code those tests run.
    """
    originals = _api_modules()
    for name in originals:
        del sys.modules[name]
    try:
        with patch.dict("os.environ", env, clear=False):
            return importlib.import_module("api.main")._origins
    finally:
        for name in _api_modules():
            del sys.modules[name]
        sys.modules.update(originals)


class TestCorsOrigins:
    def test_default_origins_always_present(self):
        origins = _reload_app({})
        assert "http://localhost:3000" in origins
        assert "http://localhost:5173" in origins

    def test_allowed_origins_env_adds_extra_origin(self):
        origins = _reload_app({"ALLOWED_ORIGINS": "https://myapp.vercel.app"})
        assert any(o == "https://myapp.vercel.app" for o in origins)

    def test_allowed_origins_env_supports_multiple_comma_separated(self):
        origins = _reload_app({"ALLOWED_ORIGINS": "https://a.example.com,https://b.example.com"})
        assert any(o == "https://a.example.com" for o in origins)
        assert any(o == "https://b.example.com" for o in origins)

    def test_allowed_origins_strips_whitespace(self):
        origins = _reload_app({"ALLOWED_ORIGINS": " https://a.example.com , https://b.example.com "})
        assert any(o == "https://a.example.com" for o in origins)
        assert any(o == "https://b.example.com" for o in origins)

    def test_empty_allowed_origins_does_not_add_blank_entry(self):
        origins = _reload_app({"ALLOWED_ORIGINS": ""})
        assert "" not in origins
        assert all(o.startswith("http") for o in origins)

    def test_defaults_not_duplicated_when_env_is_empty(self):
        origins = _reload_app({"ALLOWED_ORIGINS": ""})
        assert origins.count("http://localhost:3000") == 1

    def test_wildcard_allowed_origin_raises_runtime_error(self):
        import pytest

        with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS must not contain"):
            _reload_app({"ALLOWED_ORIGINS": "*"})


class TestSecurityHeaders:
    """Every response path carries the same security headers: success, error and CORS preflight."""

    def _client(self):
        from fastapi.testclient import TestClient  # noqa: PLC0415

        import api.main  # noqa: PLC0415

        return TestClient(api.main.app), api.main.SECURITY_HEADERS

    def _assert_headers(self, response, expected):
        for name, value in expected.items():
            assert response.headers.get(name) == value, name

    def test_success_response(self):
        client, expected = self._client()
        response = client.get("/api/profiles")
        assert response.status_code == 200
        self._assert_headers(response, expected)

    def test_not_found_response(self):
        client, expected = self._client()
        response = client.get("/api/does-not-exist")
        assert response.status_code == 404
        self._assert_headers(response, expected)

    def test_cors_preflight_response(self):
        client, expected = self._client()
        response = client.options(
            "/api/profiles",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
        )
        assert response.status_code == 200
        self._assert_headers(response, expected)
