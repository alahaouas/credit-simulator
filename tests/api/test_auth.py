"""Tests for api/auth.py — Bearer JWT and X-Api-Key authentication."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.auth import AuthRejected
from api.db import get_auth_client
from api.main import app
from tests.api.conftest import BASE, USER_ID, make_auth_client

client = TestClient(app)


class TestBearerAuthRejection:
    def test_auth_rejected_is_real_supabase_auth_api_error(self):
        """Regression guard: AuthRejected must match supabase_auth.errors.AuthApiError."""
        from supabase_auth.errors import AuthApiError

        assert issubclass(AuthApiError, AuthRejected)

    def test_supabase_auth_api_error_treated_as_unauthenticated_not_503(self, repo):
        """An expired/invalid JWT raising AuthApiError must return 401 (never 503)."""
        from supabase_auth.errors import AuthApiError

        rejecting = make_auth_client(error=AuthApiError("invalid JWT", 401, None))
        app.dependency_overrides[get_auth_client] = lambda: rejecting

        resp = client.get("/api/alerts", headers={"Authorization": "Bearer expired.jwt"})
        assert resp.status_code == 401

        sim_resp = client.post(
            "/api/simulate",
            json={**BASE, "include_sweet_spot": False},
            headers={"Authorization": "Bearer expired.jwt"},
        )
        assert sim_resp.status_code == 200
        repo.save_simulation.assert_not_called()

    @pytest.mark.parametrize("status", [429, 500])
    def test_auth_backend_failure_is_503_not_unauthenticated(self, repo, status):
        """GoTrue's own 429/500 also raise AuthApiError but say nothing about the token."""
        from supabase_auth.errors import AuthApiError

        failing = make_auth_client(error=AuthApiError("backend failure", status, None))
        app.dependency_overrides[get_auth_client] = lambda: failing
        resp = client.get("/api/alerts", headers={"Authorization": "Bearer some.jwt"})
        assert resp.status_code == 503


class TestApiKeyValidationAndFailClosed:
    def test_well_formed_fake_keys_are_capped_before_pbkdf2(self, repo):
        """Made-up keys with a valid shape must stop reaching PBKDF2 past the per-address cap."""
        with patch("api.auth.hash_api_key", return_value="hash") as mock_hash:
            statuses = [
                client.get("/api/alerts", headers={"X-Api-Key": f"csim_{i:064x}"}).status_code
                for i in range(62)
            ]
        assert statuses == [401] * 60 + [429] * 2
        assert mock_hash.call_count == 60

    @pytest.mark.parametrize(
        "key",
        [
            "not-a-key",
            "csim_short",
            "csim_" + "g" * 64,  # non-hex
            "csim_" + "a" * 65,  # too long
            "x" * 10_000,        # oversized payload
        ],
    )
    def test_malformed_api_keys_fast_rejected_without_pbkdf2(self, repo, key):
        """Malformed X-Api-Key headers must never invoke hash_api_key (CPU DoS guard)."""
        with patch("api.auth.hash_api_key") as mock_hash:
            assert client.get("/api/alerts", headers={"X-Api-Key": key}).status_code == 401
        mock_hash.assert_not_called()
        repo.use_api_key.assert_not_called()

    def test_api_key_without_database_returns_503(self):
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "a" * 64})
        assert resp.status_code == 503

    def test_api_key_db_error_returns_503(self, repo):
        repo.use_api_key.side_effect = RuntimeError("db down")
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "a" * 64})
        assert resp.status_code == 503

    def test_valid_format_unknown_api_key_returns_401(self, repo):
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "0" * 64})
        assert resp.status_code == 401

    def test_known_api_key_acts_for_its_owner(self, repo):
        repo.use_api_key.return_value = USER_ID
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "0" * 64})
        assert resp.status_code == 200
        repo.list_alerts.assert_called_once_with(USER_ID)
