"""Tests for api/db.py — require_db dependency."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from api.db import require_db


class TestRequireDb:
    def test_raises_503_when_db_is_none(self):
        with pytest.raises(HTTPException) as exc_info:
            require_db(db=None)
        assert exc_info.value.status_code == 503
        assert exc_info.value.detail == "Database unavailable"

    def test_returns_client_when_configured(self):
        fake_client = MagicMock()
        assert require_db(db=fake_client) is fake_client
