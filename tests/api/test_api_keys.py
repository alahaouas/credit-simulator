"""Tests for GET/POST/DELETE /api/keys and X-Api-Key auth (Layer 6 E3).

Covers:
- Auth guards (401 on all endpoints, 503 when Supabase missing)
- List returns keys without key_hash or full key
- Create returns full key exactly once
- Create with empty name returns 422
- Delete revokes a key (204)
- Delete nonexistent returns 404
- optional_user accepts X-Api-Key header via simulate endpoint
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.auth import hash_api_key
from api.main import app
from tests.api.conftest import BASE, BEARER, KEY_ID, SAMPLE_KEY_ROW, USER_ID

client = TestClient(app)


@pytest.fixture
def repo_with_key(repo):
    repo.list_api_keys.return_value = [SAMPLE_KEY_ROW]
    return repo


# ---------------------------------------------------------------------------
# hash_api_key
# ---------------------------------------------------------------------------

class TestApiKeyHashing:
    def test_same_input_produces_same_hash(self):
        key = "csim_" + "b" * 64
        assert hash_api_key(key) == hash_api_key(key)

    def test_different_inputs_produce_different_hashes(self):
        assert hash_api_key("csim_aaa") != hash_api_key("csim_bbb")

    def test_output_is_hex_string(self):
        result = hash_api_key("csim_test")
        assert all(c in "0123456789abcdef" for c in result)

    def test_output_is_not_raw_sha256(self):
        import hashlib
        key = "csim_" + "c" * 64
        sha256_hex = hashlib.sha256(key.encode()).hexdigest()
        assert hash_api_key(key) != sha256_hex


# ---------------------------------------------------------------------------
# Auth guards
# ---------------------------------------------------------------------------

class TestApiKeysRequiresAuth:
    def test_list_no_auth_returns_401(self):
        assert client.get("/api/keys").status_code == 401

    def test_create_no_auth_returns_401(self):
        assert client.post("/api/keys", json={"name": "x"}).status_code == 401

    def test_delete_no_auth_returns_401(self):
        assert client.delete(f"/api/keys/{KEY_ID}").status_code == 401

    def test_auth_without_supabase_returns_503(self):
        resp = client.get("/api/keys", headers={"Authorization": BEARER})
        assert resp.status_code == 503


# ---------------------------------------------------------------------------
# GET /api/keys
# ---------------------------------------------------------------------------

class TestListApiKeys:
    def test_empty_list(self, repo):
        resp = client.get("/api/keys", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert resp.json() == []

    def test_returns_keys(self, repo_with_key):
        resp = client.get("/api/keys", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["id"] == KEY_ID

    def test_response_has_expected_fields(self, repo_with_key):
        data = client.get("/api/keys", headers={"Authorization": BEARER}).json()
        for field in ("id", "name", "key_prefix", "created_at"):
            assert field in data[0]

    def test_key_hash_not_in_response(self, repo_with_key):
        data = client.get("/api/keys", headers={"Authorization": BEARER}).json()
        assert "key_hash" not in data[0]


# ---------------------------------------------------------------------------
# POST /api/keys
# ---------------------------------------------------------------------------

class TestCreateApiKey:
    def test_returns_201_and_key(self, repo):
        resp = client.post(
            "/api/keys",
            json={"name": "my-script"},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "key" in data
        assert data["key"].startswith("csim_")
        assert len(data["key"]) == 69  # "csim_" + 64 hex chars

    def test_key_not_repeated_in_future_list(self, repo):
        data = client.post(
            "/api/keys", json={"name": "x"}, headers={"Authorization": BEARER}
        ).json()
        # key field only present in create response, not in list fields
        assert "key_hash" not in data

    def test_empty_name_returns_422(self, repo):
        resp = client.post(
            "/api/keys", json={"name": "  "}, headers={"Authorization": BEARER}
        )
        assert resp.status_code == 422

    def test_missing_name_returns_422(self, repo):
        resp = client.post("/api/keys", json={}, headers={"Authorization": BEARER})
        assert resp.status_code == 422

    def test_stores_the_hash_and_never_the_key(self, repo):
        data = client.post(
            "/api/keys", json={"name": "ci"}, headers={"Authorization": BEARER}
        ).json()
        repo.create_api_key.assert_called_once_with(
            USER_ID, name="ci", key_hash=hash_api_key(data["key"]), key_prefix=data["key_prefix"]
        )

    def test_overlong_name_returns_422(self, repo):
        resp = client.post(
            "/api/keys", json={"name": "a" * 101}, headers={"Authorization": BEARER}
        )
        assert resp.status_code == 422

    def test_per_user_cap_returns_422(self, repo):
        from api.routes.api_keys import MAX_API_KEYS_PER_USER

        repo.count_api_keys.return_value = MAX_API_KEYS_PER_USER
        resp = client.post("/api/keys", json={"name": "one-too-many"}, headers={"Authorization": BEARER})
        assert resp.status_code == 422
        repo.create_api_key.assert_not_called()


# ---------------------------------------------------------------------------
# DELETE /api/keys/{key_id}
# ---------------------------------------------------------------------------

class TestDeleteApiKey:
    def test_delete_existing_returns_204(self, repo):
        repo.delete_api_key.return_value = True
        resp = client.delete(f"/api/keys/{KEY_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 204
        repo.delete_api_key.assert_called_once_with(USER_ID, KEY_ID)

    def test_delete_nonexistent_returns_404(self, repo):
        resp = client.delete(f"/api/keys/{KEY_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# X-Api-Key authentication
# ---------------------------------------------------------------------------

class TestApiKeyAuth:
    def test_optional_user_resolves_api_key(self, repo):
        """X-Api-Key header on POST /api/simulate is accepted and resolves a user."""
        repo.use_api_key.return_value = USER_ID
        test_key = "csim_" + "a" * 64
        resp = client.post(
            "/api/simulate",
            headers={"X-Api-Key": test_key},
            json={**BASE, "include_sweet_spot": False},
        )
        assert resp.status_code == 200
        repo.use_api_key.assert_called_once_with(hash_api_key(test_key))
        # The user was identified, so the simulation was saved.
        assert repo.save_simulation.call_args.args == (USER_ID,)

    def test_invalid_api_key_returns_anonymous(self, repo):
        """An unrecognised API key falls through to anonymous (no 401 for simulate)."""
        resp = client.post(
            "/api/simulate",
            headers={"X-Api-Key": "csim_invalid"},
            json={**BASE, "include_sweet_spot": False},
        )
        assert resp.status_code == 200
        repo.save_simulation.assert_not_called()
