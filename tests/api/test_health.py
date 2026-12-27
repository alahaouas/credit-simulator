"""Tests for the uptime checks."""
from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from api.db import get_db
from api.main import app

client = TestClient(app)


def test_health_answers_without_a_database(monkeypatch):
    def fail():
        raise AssertionError("the plain check must not touch the database")

    monkeypatch.setitem(app.dependency_overrides, get_db, fail)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_database_health_ok(mock_db):
    response = client.get("/api/health/database")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    mock_db.table.assert_called_once_with("simulations")


def test_database_health_reports_a_failure_without_its_cause(monkeypatch):
    db = MagicMock()
    db.table.side_effect = RuntimeError("password=secret host=db.internal")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    response = client.get("/api/health/database")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_database_health_without_configuration(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: None)
    assert client.get("/api/health/database").status_code == 503


def test_database_health_is_rate_limited(mock_db):
    codes = [client.get("/api/health/database").status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
