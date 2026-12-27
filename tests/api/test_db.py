"""Tests for api/db.py and for how the API behaves without its database."""
from __future__ import annotations

from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import repo as repo_module
from api.db import get_repo, require_repo
from api.main import app
from tests.api.conftest import BASE, BEARER

client = TestClient(app)


class TestRequireRepo:
    def test_raises_503_when_no_database_is_configured(self):
        with pytest.raises(HTTPException) as exc_info:
            require_repo(repo=None)
        assert exc_info.value.status_code == 503
        assert exc_info.value.detail == "Database unavailable"

    def test_returns_the_repo_when_configured(self):
        fake = MagicMock()
        assert require_repo(repo=fake) is fake


class TestGetRepo:
    def test_yields_none_without_database_url(self, monkeypatch):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        assert list(get_repo()) == [None]


class TestUnreachableDatabase:
    @pytest.fixture(autouse=True)
    def connections(self, monkeypatch):
        """Every connection attempt fails; the list counts them."""
        attempts = []

        def refuse(url, **kwargs):
            attempts.append(url)
            raise psycopg.OperationalError("connection to secret-host failed")

        monkeypatch.setenv("DATABASE_URL", "postgresql://db.invalid/app")
        monkeypatch.setattr(repo_module.psycopg, "connect", refuse)
        return attempts

    def test_anonymous_simulation_does_not_touch_it(self, connections):
        assert client.post("/api/simulate", json=BASE).status_code == 200
        assert connections == []

    def test_signed_in_simulation_still_returns_its_result(self, auth_client, connections):
        resp = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 200
        assert len(connections) == 2  # one retry

    def test_data_routes_answer_503_without_leaking_the_host(self, auth_client):
        resp = client.get("/api/alerts", headers={"Authorization": BEARER})
        assert resp.status_code == 503
        assert resp.json() == {"detail": "Database unavailable"}
        assert resp.headers["X-Content-Type-Options"] == "nosniff"

    def test_api_key_is_rejected_with_503(self):
        resp = client.get("/api/alerts", headers={"X-Api-Key": "csim_" + "a" * 64})
        assert resp.status_code == 503


def test_connect_retries_once(monkeypatch):
    results = [psycopg.OperationalError("waking up"), "connection"]

    def connect(url, **kwargs):
        assert kwargs["prepare_threshold"] is None
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(repo_module.psycopg, "connect", connect)
    assert repo_module.connect("postgresql://db.invalid/app") == "connection"
