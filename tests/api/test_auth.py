"""Tests for api/auth.py — Bearer JWT and X-Api-Key authentication."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.auth import AuthRejected
from api.db import get_db
from api.main import app
from tests.api.conftest import BASE

client = TestClient(app)


class TestBearerAuthRejection:
    def test_auth_rejected_is_real_supabase_auth_api_error(self):
        """Regression guard: AuthRejected must match supabase_auth.errors.AuthApiError."""
        from supabase_auth.errors import AuthApiError

        assert issubclass(AuthApiError, AuthRejected)

    def test_supabase_auth_api_error_treated_as_unauthenticated_not_503(self):
        """An expired/invalid JWT raising AuthApiError must return 401 (never 503)."""
        from supabase_auth.errors import AuthApiError

        db = MagicMock()
        db.auth.get_user.side_effect = AuthApiError("invalid JWT", 401, None)

        app.dependency_overrides[get_db] = lambda: db
        try:
            resp = client.get("/api/alerts", headers={"Authorization": "Bearer expired.jwt"})
            assert resp.status_code == 401

            sim_resp = client.post(
                "/api/simulate",
                json={**BASE, "include_sweet_spot": False},
                headers={"Authorization": "Bearer expired.jwt"},
            )
            assert sim_resp.status_code == 200
            db.table.return_value.insert.assert_not_called()
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.parametrize("status", [429, 500])
    def test_auth_backend_failure_is_503_not_unauthenticated(self, status):
        """GoTrue's own 429/500 also raise AuthApiError but say nothing about the token."""
        from supabase_auth.errors import AuthApiError

        db = MagicMock()
        db.auth.get_user.side_effect = AuthApiError("backend failure", status, None)

        app.dependency_overrides[get_db] = lambda: db
        try:
            resp = client.get("/api/alerts", headers={"Authorization": "Bearer some.jwt"})
            assert resp.status_code == 503
        finally:
            app.dependency_overrides.clear()


class TestApiKeyValidationAndFailClosed:
    def test_well_formed_fake_keys_are_capped_before_pbkdf2(self):
        """Made-up keys with a valid shape must stop reaching PBKDF2 past the per-address cap."""
        db = MagicMock()
        db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []

        app.dependency_overrides[get_db] = lambda: db
        try:
            with patch("api.auth.hash_api_key", return_value="hash") as mock_hash:
                statuses = [
                    client.get(
                        "/api/alerts", headers={"X-Api-Key": f"csim_{i:064x}"}
                    ).status_code
                    for i in range(62)
                ]
            assert statuses == [401] * 60 + [429] * 2
            assert mock_hash.call_count == 60
        finally:
            app.dependency_overrides.clear()

    def test_malformed_api_keys_fast_rejected_without_pbkdf2(self):
        """Malformed X-Api-Key headers must never invoke hash_api_key (CPU DoS guard)."""
        db = MagicMock()
        app.dependency_overrides[get_db] = lambda: db
        try:
            bad_keys = [
                "not-a-key",
                "csim_short",
                "csim_" + "g" * 64,  # non-hex
                "csim_" + "a" * 65,  # too long
                "x" * 10_000,        # oversized payload
            ]
            with patch("api.auth.hash_api_key") as mock_hash:
                for key in bad_keys:
                    resp = client.get("/api/alerts", headers={"X-Api-Key": key})
                    assert resp.status_code == 401
                mock_hash.assert_not_called()
        finally:
            app.dependency_overrides.clear()

    def test_api_key_without_supabase_returns_503(self):
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "a" * 64})
        assert resp.status_code == 503

    def test_api_key_db_error_returns_503(self):
        db = MagicMock()
        (
            db.table.return_value
            .select.return_value
            .eq.return_value
            .execute.side_effect
        ) = RuntimeError("db down")

        app.dependency_overrides[get_db] = lambda: db
        try:
            resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "a" * 64})
            assert resp.status_code == 503
        finally:
            app.dependency_overrides.clear()

    def test_valid_format_unknown_api_key_returns_401(self):
        db = MagicMock()
        not_found = MagicMock()
        not_found.data = []
        (
            db.table.return_value
            .select.return_value
            .eq.return_value
            .execute.return_value
        ) = not_found

        app.dependency_overrides[get_db] = lambda: db
        try:
            resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "0" * 64})
            assert resp.status_code == 401
        finally:
            app.dependency_overrides.clear()
