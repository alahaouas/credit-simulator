"""Tests for Phase 2 Neon audit follow-ups: logs, cursor format, database errors."""
from __future__ import annotations

import logging

import psycopg
from fastapi.testclient import TestClient

from api.main import app
from tests.api.conftest import BASE, BEARER, USER_ID

client = TestClient(app)


class TestSimulateSaveLogHygiene:
    def test_save_failure_logs_exception_type_without_leaking_host(self, repo, caplog):
        repo.save_simulation.side_effect = psycopg.OperationalError(
            "connection to secret-neon-host.example failed for role credit_api"
        )
        with caplog.at_level(logging.WARNING, logger="api.routes.simulate"):
            resp = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert "OperationalError" in caplog.text
        assert "secret-neon-host" not in caplog.text
        assert "credit_api" not in caplog.text


class TestHistoryCursorCanonicalization:
    def test_iso_week_date_cursor_is_canonicalized_for_postgres(self, repo):
        resp = client.get("/api/simulations?cursor=2026-W01-1", headers={"Authorization": BEARER})
        assert resp.status_code == 200
        repo.list_simulations.assert_called_once_with(
            USER_ID, search=None, before="2025-12-29T00:00:00", limit=21
        )


class TestDatabaseInterfaceError:
    def test_interface_error_returns_503_without_leaking_details(self, repo, caplog):
        repo.list_alerts.side_effect = psycopg.InterfaceError(
            "connection to secret-neon-host.example is closed"
        )
        with caplog.at_level(logging.ERROR, logger="api.main"):
            resp = client.get("/api/alerts", headers={"Authorization": BEARER})
        assert resp.status_code == 503
        assert resp.json() == {"detail": "Database unavailable"}
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert "InterfaceError" in caplog.text
        assert "secret-neon-host" not in caplog.text


class TestValueRefusedByTheDatabase:
    def test_is_the_callers_error_and_shows_no_details(self, repo):
        repo.find_shared_simulation.side_effect = psycopg.DataError("cannot contain NUL: secret")
        resp = client.get("/api/share/a%00b")
        assert resp.status_code == 422
        assert resp.json() == {"detail": "Invalid value"}
