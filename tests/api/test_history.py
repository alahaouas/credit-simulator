"""Tests for GET/DELETE /api/simulations (history endpoints) and
GET /api/simulations/stats (E4).

Covers:
- 401 when unauthenticated
- 503 when auth header present but no database is configured
- List returns user's simulations
- Get returns a single simulation
- Get returns 404 for unknown / other-user simulation
- Delete removes a simulation
- Delete returns 404 for unknown simulation
- Stats: zeros when empty, aggregates when populated, requires auth
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.main import app
from tests.api.conftest import BEARER, SAMPLE_SIM, SIM_ID, USER_ID

client = TestClient(app)


# ---------------------------------------------------------------------------
# Unauthenticated — all endpoints require auth
# ---------------------------------------------------------------------------

class TestHistoryRequiresAuth:
    def test_list_no_auth_returns_401(self):
        assert client.get("/api/simulations").status_code == 401

    def test_get_no_auth_returns_401(self):
        assert client.get(f"/api/simulations/{SIM_ID}").status_code == 401

    def test_delete_no_auth_returns_401(self):
        assert client.delete(f"/api/simulations/{SIM_ID}").status_code == 401

    def test_auth_header_without_database_returns_503(self):
        # No dependency override → no database is configured
        resp = client.get("/api/simulations", headers={"Authorization": BEARER})
        assert resp.status_code == 503


# ---------------------------------------------------------------------------
# List simulations
# ---------------------------------------------------------------------------

class TestListSimulations:
    def test_empty_history_returns_empty_items(self, repo):
        resp = client.get("/api/simulations", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        body = resp.json()
        assert body["items"] == []
        assert body["next_cursor"] is None

    def test_returns_saved_simulations(self, repo_with_sim):
        resp = client.get("/api/simulations", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["items"]) == 1
        assert body["items"][0]["id"] == SIM_ID

    def test_result_has_expected_fields(self, repo_with_sim):
        body = client.get("/api/simulations", headers={"Authorization": BEARER}).json()
        row = body["items"][0]
        for field in ("id", "created_at", "inputs", "result"):
            assert field in row, f"missing field: {field}"

    def test_response_envelope_has_next_cursor_key(self, repo_with_sim):
        body = client.get("/api/simulations", headers={"Authorization": BEARER}).json()
        assert "next_cursor" in body

    def test_search_param_accepted(self, repo_with_sim):
        resp = client.get(
            "/api/simulations?search=brussels",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200

    def test_cursor_param_accepted(self, repo_with_sim):
        resp = client.get(
            "/api/simulations?cursor=2026-01-01T00:00:00+00:00",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200

    def test_cursor_with_z_suffix_accepted(self, repo_with_sim):
        resp = client.get(
            "/api/simulations?cursor=2026-01-01T00:00:00Z",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200

    def test_invalid_cursor_returns_422(self, repo):
        resp = client.get(
            "/api/simulations?cursor=not-a-timestamp",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 422

    def test_search_text_reaches_the_query(self, repo_with_sim):
        resp = client.get(
            "/api/simulations?search=my_plan",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200
        repo_with_sim.list_simulations.assert_called_once_with(
            USER_ID, search="my_plan", before=None, limit=21
        )

    def test_limit_param_accepted(self, repo_with_sim):
        resp = client.get(
            "/api/simulations?limit=5",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200

    def test_limit_too_large_returns_422(self, repo):
        resp = client.get(
            "/api/simulations?limit=999",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 422

    def test_search_too_long_returns_422(self, repo):
        resp = client.get(
            f"/api/simulations?search={'x' * 101}",
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 422

    @pytest.mark.parametrize(
        ("expires_at", "expected"),
        [
            (None, "tok"),
            ("2999-01-01T00:00:00+00:00", "tok"),
            ("2020-01-01T00:00:00+00:00", None),
        ],
    )
    def test_list_returns_only_active_share_tokens(self, repo, expires_at, expected):
        """The history page needs the token to show and revoke a link after a reload."""
        row = {**SAMPLE_SIM, "share_token": "tok", "share_token_expires_at": expires_at}
        repo.list_simulations.return_value = [row]
        repo.update_simulation_meta.return_value = row
        headers = {"Authorization": BEARER}
        listed = client.get("/api/simulations", headers=headers).json()["items"][0]
        assert listed["share_token"] == expected

        patched = client.patch(f"/api/simulations/{SIM_ID}", json={"name": "x"}, headers=headers)
        assert patched.json()["share_token"] == expected

    def test_next_cursor_set_when_more_pages_exist(self, repo):
        # Return limit+1 rows; backend should set next_cursor and trim to limit
        repo.list_simulations.return_value = [
            {**SAMPLE_SIM, "id": f"id-{i}", "created_at": f"2026-01-{i+1:02d}T00:00:00+00:00"}
            for i in range(6)
        ]
        body = client.get("/api/simulations?limit=5", headers={"Authorization": BEARER}).json()
        assert len(body["items"]) == 5
        assert body["next_cursor"] == "2026-01-05T00:00:00+00:00"

    def test_no_next_cursor_on_last_page(self, repo_with_sim):
        body = client.get(
            "/api/simulations?limit=20",
            headers={"Authorization": BEARER},
        ).json()
        assert body["next_cursor"] is None


# ---------------------------------------------------------------------------
# Get single simulation
# ---------------------------------------------------------------------------

class TestGetSimulation:
    def test_returns_simulation(self, repo_with_sim):
        resp = client.get(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert resp.json()["id"] == SIM_ID

    def test_not_found_returns_404(self, repo):
        resp = client.get(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 404

    def test_404_response_has_detail(self, repo):
        resp = client.get(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        assert "detail" in resp.json()


# ---------------------------------------------------------------------------
# Delete simulation
# ---------------------------------------------------------------------------

class TestDeleteSimulation:
    def test_delete_existing_returns_204(self, repo_with_sim):
        resp = client.delete(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 204

    def test_delete_nonexistent_returns_404(self, repo):
        resp = client.delete(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        assert resp.status_code == 404

    def test_delete_calls_db(self, repo_with_sim):
        client.delete(f"/api/simulations/{SIM_ID}", headers={"Authorization": BEARER})
        repo_with_sim.delete_simulation.assert_called_once_with(USER_ID, SIM_ID)


# ---------------------------------------------------------------------------
# Update simulation metadata — name & tags (A1)
# ---------------------------------------------------------------------------

class TestUpdateSimulationMeta:
    def test_patch_no_auth_returns_401(self):
        resp = client.patch(f"/api/simulations/{SIM_ID}", json={"name": "x"})
        assert resp.status_code == 401

    def test_patch_without_database_returns_503(self):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"name": "x"},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 503

    def test_rename_existing_returns_200(self, repo_with_sim):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"name": "Brussels apartment"},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == SIM_ID

    def test_update_tags(self, repo_with_sim):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"tags": ["primary", "2026"]},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 200

    def test_patch_nonexistent_returns_404(self, repo):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"name": "x"},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 404

    def test_empty_body_returns_400(self, repo_with_sim):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 400

    def test_name_too_long_returns_422(self, repo_with_sim):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"name": "x" * 121},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 422

    def test_too_many_tags_returns_422(self, repo_with_sim):
        resp = client.patch(
            f"/api/simulations/{SIM_ID}", json={"tags": [f"t{i}" for i in range(21)]},
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 422

    def test_patch_updates_only_the_given_field(self, repo_with_sim):
        client.patch(
            f"/api/simulations/{SIM_ID}", json={"name": "x"},
            headers={"Authorization": BEARER},
        )
        repo_with_sim.update_simulation_meta.assert_called_once_with(
            USER_ID, SIM_ID, {"name": "x"}
        )


# ---------------------------------------------------------------------------
# Simulation stats (E4)
# ---------------------------------------------------------------------------

class TestSimulationStats:
    def test_stats_no_auth_returns_401(self):
        assert client.get("/api/simulations/stats").status_code == 401

    def test_stats_without_database_returns_503(self):
        resp = client.get("/api/simulations/stats", headers={"Authorization": BEARER})
        assert resp.status_code == 503

    def test_stats_empty_history(self, repo):
        resp = client.get("/api/simulations/stats", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_count"] == 0
        for field in ("avg_monthly_installment", "avg_loan_duration_months",
                      "total_principal", "avg_down_payment"):
            assert data[field] is None

    def test_stats_with_simulations(self, repo):
        stats = {
            "total_count": 3,
            "avg_monthly_installment": "1420.50",
            "avg_loan_duration_months": 240,
            "total_principal": "750000.00",
            "avg_down_payment": "65000.00",
        }
        repo.simulation_stats.return_value = stats
        resp = client.get("/api/simulations/stats", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert resp.json() == stats
        repo.simulation_stats.assert_called_once_with(USER_ID)
