"""Shared fixtures for API tests: real signed tokens and a stubbed data layer."""
from __future__ import annotations

import time
from unittest.mock import MagicMock, create_autospec

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

from api.db import get_repo
from api.limiter import limiter
from api.main import app
from api.rate_cache import clear_memory
from api.repo import Repo
from api.tokens import AUDIENCE, ISSUER, clear_keys


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Clear slowapi's in-memory rate-limit counters and cached live rates before every test.

    Without this, tests sharing the same TestClient "IP" accumulate
    request counts across the whole test session and start tripping
    429s well before a minute of wall-clock time has passed.
    """
    limiter.reset()
    clear_memory()
    clear_keys()
    yield


USER_ID = "11111111-1111-1111-1111-111111111111"
SIM_ID = "22222222-2222-2222-2222-222222222222"
KEY_ID = "33333333-3333-3333-3333-333333333333"
ALERT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

_SIGNING_KEY = Ed25519PrivateKey.generate()
# As Better Auth stores it: the public key is a JWK in a text column.
SIGNING_KEY_ROW = {
    "id": "44444444-4444-4444-4444-444444444444",
    "publicKey": OKPAlgorithm.to_jwk(_SIGNING_KEY.public_key()),
}


def make_token(
    *, key=_SIGNING_KEY, kid: str | None = SIGNING_KEY_ROW["id"], **claims: object
) -> str:
    """A sign-in token like Better Auth's. A claim set to None is left out."""
    now = int(time.time())
    payload = {
        "sub": USER_ID,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + 900,
        **claims,
    }
    return jwt.encode(
        {name: value for name, value in payload.items() if value is not None},
        key,
        algorithm="EdDSA",
        headers={"kid": kid} if kid else None,
    )


BEARER = f"Bearer {make_token(exp=int(time.time()) + 86400)}"

BASE = {
    "property_price": "300000",
    "monthly_net_income": "4000",
    "available_savings": "80000",
}

SHARE_TOKEN = "test-share-token-abc123"

SAMPLE_SIM = {
    "id": SIM_ID,
    "user_id": USER_ID,
    "created_at": "2026-05-11T10:00:00+00:00",
    "inputs": {"property_price": "300000", "monthly_net_income": "4000", "available_savings": "80000"},
    "result": {"down_payment": "60000.00", "loan_principal": "268800.00"},
    "schedule": None,
    "name": "Brussels apartment",
    "tags": ["primary", "2026"],
    "share_token": None,
    "share_token_expires_at": None,
}

SAMPLE_SIM_WITH_TOKEN = {
    **SAMPLE_SIM,
    "share_token": SHARE_TOKEN,
}


SAMPLE_KEY_ROW = {
    "id": KEY_ID,
    "name": "my-script",
    "key_prefix": "csim_ab12cd",
    "created_at": "2026-05-14T10:00:00+00:00",
    "last_used_at": None,
}

EMPTY_STATS = {
    "total_count": 0,
    "avg_monthly_installment": None,
    "avg_loan_duration_months": None,
    "total_principal": None,
    "avg_down_payment": None,
}


def make_repo(**returns) -> MagicMock:
    """Stub of a Repo holding no data; ``returns`` sets the result of some methods.

    It rejects unknown methods and wrong arguments. The SQL itself is tested in tests/db.
    """
    repo = create_autospec(Repo, instance=True, spec_set=True)
    defaults = {
        "list_signing_keys": [SIGNING_KEY_ROW],
        "list_simulations": [],
        "get_simulation": None,
        "update_simulation_meta": None,
        "delete_simulation": False,
        "simulation_stats": EMPTY_STATS,
        "set_share_token": False,
        "find_shared_simulation": None,
        "get_preferences": None,
        "use_api_key": None,
        "list_api_keys": [],
        "count_api_keys": 0,
        "delete_api_key": False,
        "list_alerts": [],
        "count_alerts": 0,
        "delete_alert": False,
    }
    for name, value in {**defaults, **returns}.items():
        getattr(repo, name).return_value = value
    repo.create_api_key.side_effect = lambda user_id, *, name, key_hash, key_prefix: {
        "id": KEY_ID,
        "name": name,
        "key_prefix": key_prefix,
        "created_at": "2026-05-14T10:00:00+00:00",
    }
    repo.create_alert.side_effect = lambda user_id, *, country, target_rate: {
        "id": ALERT_ID,
        "country": country,
        "target_rate": target_rate,
        "active": True,
        "created_at": "2026-05-17T09:00:00+00:00",
        "last_notified_at": None,
    }
    return repo


@pytest.fixture
def repo():
    """A database where USER_ID can sign in but has no data. Tests set what they need."""
    stub = make_repo()
    app.dependency_overrides[get_repo] = lambda: stub
    yield stub
    app.dependency_overrides.clear()


def _with_simulation(repo, row: dict):
    repo.list_simulations.return_value = [row]
    repo.get_simulation.return_value = row
    repo.update_simulation_meta.return_value = row
    repo.delete_simulation.return_value = True
    repo.set_share_token.return_value = True
    repo.find_shared_simulation.side_effect = lambda token: {
        key: row[key] for key in ("id", "created_at", "name", "result", "share_token_expires_at")
    }
    return repo


@pytest.fixture
def repo_with_sim(repo):
    return _with_simulation(repo, dict(SAMPLE_SIM))


@pytest.fixture
def repo_with_token_sim(repo):
    """Simulation that already has a share_token set."""
    return _with_simulation(repo, dict(SAMPLE_SIM_WITH_TOKEN))
