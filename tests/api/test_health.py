"""Tests for the uptime checks."""
from __future__ import annotations

import psycopg
from fastapi.testclient import TestClient

from api.db import get_repo
from api.main import app

client = TestClient(app)


def test_health_answers_without_a_database(monkeypatch):
    def fail():
        raise AssertionError("the plain check must not touch the database")

    monkeypatch.setitem(app.dependency_overrides, get_repo, fail)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_database_health_ok(repo):
    response = client.get("/api/health/database")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    repo.check.assert_called_once_with()


def test_database_health_reports_a_failure_without_its_cause(repo):
    repo.check.side_effect = psycopg.OperationalError("password=secret host=db.internal")
    response = client.get("/api/health/database")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_database_health_without_configuration(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_repo, lambda: None)
    assert client.get("/api/health/database").status_code == 503


def test_database_health_is_rate_limited(repo):
    codes = [client.get("/api/health/database").status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
