"""Fixtures for tests that need a real Postgres.

TEST_DATABASE_URL points at a server where databases can be created. Without it these
tests are skipped locally, but fail in CI, where the service container must be there.
"""
from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from scripts.migrate import migrate


@pytest.fixture(scope="session")
def server_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("TEST_DATABASE_URL must be set in CI")
        pytest.skip("TEST_DATABASE_URL is not set")
    return url


@pytest.fixture
def empty_db(server_url):
    """Connection string of a new empty database, dropped after the test."""
    name = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(server_url, autocommit=True) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        yield make_conninfo(server_url, dbname=name)
        admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def db(empty_db):
    """Connection to a migrated database, as the owner."""
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as conn:
        yield conn
