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

    def test_hmac_hit_skips_legacy_pbkdf2_completely(self):
        """A key matched by HMAC-SHA256 must never invoke legacy 600k PBKDF2."""
        from tests.api.conftest import KEY_ID, USER_ID

        db = MagicMock()
        found = MagicMock()
        found.data = [{"user_id": USER_ID, "id": KEY_ID}]
        (
            db.table.return_value
            .select.return_value
            .eq.return_value
            .execute.return_value
        ) = found
        db.table.return_value.order.return_value.execute.return_value = MagicMock(data=[])

        app.dependency_overrides[get_db] = lambda: db
        try:
            with patch("api.auth.hash_api_key_legacy") as mock_legacy:
                resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "b" * 64})
                assert resp.status_code == 200
                mock_legacy.assert_not_called()
        finally:
            app.dependency_overrides.clear()

    def test_legacy_pbkdf2_key_migrates_to_hmac_in_place(self):
        """When HMAC lookup misses and legacy PBKDF2 hits, key_hash is upgraded in DB."""
        from api.auth import hash_api_key
        from tests.api.conftest import KEY_ID, USER_ID

        key = "csim_" + "c" * 64
        expected_v2 = hash_api_key(key)
        db = MagicMock()
        miss = MagicMock(data=[])
        hit = MagicMock(data=[{"user_id": USER_ID, "id": KEY_ID}])
        (
            db.table.return_value
            .select.return_value
            .eq.return_value
            .execute.side_effect
        ) = [miss, hit]
        db.table.return_value.order.return_value.execute.return_value = MagicMock(data=[])

        app.dependency_overrides[get_db] = lambda: db
        try:
            with patch("api.auth.hash_api_key_legacy", return_value="legacy_hex") as mock_legacy:
                resp = client.get("/api/alerts", headers={"X-Api-Key": key})
                assert resp.status_code == 200
                mock_legacy.assert_called_once_with(key)
            update_payload = db.table.return_value.update.call_args[0][0]
            assert update_payload["key_hash"] == expected_v2
            assert "last_used_at" in update_payload
        finally:
            app.dependency_overrides.clear()

    def test_legacy_pbkdf2_can_be_disabled_via_env(self):
        db = MagicMock()
        miss = MagicMock(data=[])
        (
            db.table.return_value
            .select.return_value
            .eq.return_value
            .execute.return_value
        ) = miss

        app.dependency_overrides[get_db] = lambda: db
        try:
            with (
                patch.dict("os.environ", {"API_KEY_ALLOW_LEGACY_PBKDF2": "false"}),
                patch("api.auth.hash_api_key_legacy") as mock_legacy,
            ):
                resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "d" * 64})
                assert resp.status_code == 401
                mock_legacy.assert_not_called()
        finally:
            app.dependency_overrides.clear()

    def test_pepper_env_changes_hmac_digest(self):
        from api.auth import hash_api_key

        key = "csim_" + "e" * 64
        default_digest = hash_api_key(key)
        with patch.dict("os.environ", {"API_KEY_HASH_PEPPER": "custom-server-pepper"}):
            peppered_digest = hash_api_key(key)
        assert peppered_digest != default_digest
        assert len(peppered_digest) == 64
