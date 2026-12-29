"""Tests for share-token endpoints (Layer 6 A5).

Covers:
- POST /api/simulations/{id}/share   — generate token (auth required)
- DELETE /api/simulations/{id}/share — revoke token (auth required)
- GET /api/share/{token}             — public fetch by token (no auth)
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from api.main import app
from tests.api.conftest import BEARER, SHARE_TOKEN, SIM_ID, USER_ID

client = TestClient(app)


# ---------------------------------------------------------------------------
# Generate share token  POST /api/simulations/{id}/share
# ---------------------------------------------------------------------------

class TestGenerateShareToken:
    def test_no_auth_returns_401(self):
        assert client.post(f"/api/simulations/{SIM_ID}/share").status_code == 401

    def test_without_database_returns_503(self):
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 503

    def test_generates_token_for_existing_sim(self, repo_with_sim):
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        data = resp.json()
        assert "share_token" in data
        assert isinstance(data["share_token"], str)
        assert len(data["share_token"]) > 0

    def test_not_found_returns_404(self, repo):
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 404

    def test_not_found_response_has_detail(self, repo):
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert "detail" in resp.json()

    def test_idempotent_returns_existing_token(self, repo_with_token_sim):
        """Calling generate on a sim that already has a token returns the same token."""
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert resp.json()["share_token"] == SHARE_TOKEN


# ---------------------------------------------------------------------------
# Revoke share token  DELETE /api/simulations/{id}/share
# ---------------------------------------------------------------------------

class TestRevokeShareToken:
    def test_no_auth_returns_401(self):
        assert client.delete(f"/api/simulations/{SIM_ID}/share").status_code == 401

    def test_without_database_returns_503(self):
        resp = client.delete(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 503

    def test_revoke_existing_returns_204(self, repo_with_sim):
        resp = client.delete(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 204

    def test_revoke_not_found_returns_404(self, repo):
        resp = client.delete(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 404

    def test_revoke_clears_the_token_and_its_expiry(self, repo_with_sim):
        client.delete(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        repo_with_sim.set_share_token.assert_called_once_with(USER_ID, SIM_ID, None, None)


# ---------------------------------------------------------------------------
# Public fetch by token  GET /api/share/{token}
# ---------------------------------------------------------------------------

class TestGetSharedSimulation:
    def test_without_database_returns_503(self):
        # No dependency override — no database is configured
        resp = client.get(f"/api/share/{SHARE_TOKEN}")
        assert resp.status_code == 503

    def test_returns_simulation_without_auth(self, repo_with_sim):
        """No Authorization header required."""
        resp = client.get(f"/api/share/{SHARE_TOKEN}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == SIM_ID

    def test_not_found_returns_404(self, repo):
        resp = client.get(f"/api/share/{SHARE_TOKEN}")
        assert resp.status_code == 404

    def test_not_found_has_detail(self, repo):
        resp = client.get(f"/api/share/{SHARE_TOKEN}")
        assert "detail" in resp.json()

    def test_response_has_expected_fields(self, repo_with_sim):
        data = client.get(f"/api/share/{SHARE_TOKEN}").json()
        for field in ("id", "created_at", "result"):
            assert field in data, f"missing field: {field}"

    def test_expired_token_returns_404(self, repo_with_token_sim):
        self._expire(repo_with_token_sim, timedelta(days=-1))
        assert client.get(f"/api/share/{SHARE_TOKEN}").status_code == 404

    def test_future_expiry_token_returns_200(self, repo_with_token_sim):
        self._expire(repo_with_token_sim, timedelta(days=7))
        resp = client.get(f"/api/share/{SHARE_TOKEN}")
        assert resp.status_code == 200
        assert "share_token_expires_at" not in resp.json()

    def test_generate_rotates_expired_token(self, repo_with_token_sim):
        self._expire(repo_with_token_sim, timedelta(hours=-1))
        resp = client.post(f"/api/simulations/{SIM_ID}/share", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert resp.json()["share_token"] != SHARE_TOKEN

    @staticmethod
    def _expire(repo, delay: timedelta) -> None:
        row = repo.get_simulation.return_value
        row["share_token_expires_at"] = (datetime.now(UTC) + delay).isoformat()
