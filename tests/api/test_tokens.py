"""Tests for api/tokens.py, with real Ed25519 signatures."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api import tokens
from api.tokens import verify_token
from tests.api.conftest import SIGNING_KEY_ROW, USER_ID, make_repo, make_token


def test_valid_token_gives_the_user_id():
    assert verify_token(make_token(), make_repo()) == USER_ID


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 60},
        {"iss": "someone-else"},
        {"aud": "another-api"},
        {"sub": "not-a-uuid"},
        {"exp": None},
        {"sub": None},
        {"aud": None},
        {"iss": None},
    ],
)
def test_wrong_or_missing_claim_is_refused(claims):
    assert verify_token(make_token(**claims), make_repo()) is None


def test_signature_of_another_key_is_refused():
    forged = make_token(key=Ed25519PrivateKey.generate())
    assert verify_token(forged, make_repo()) is None


@pytest.mark.parametrize("algorithm", ["none", "HS256"])
def test_other_algorithms_are_refused(algorithm):
    """The public key must not be usable as an HMAC secret, nor the signature left out."""

    def encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    # By hand: PyJWT refuses to sign with a public key.
    header = encode(json.dumps({"alg": algorithm, "kid": SIGNING_KEY_ROW["id"]}).encode())
    signed = f"{header}.{make_token().split('.')[1]}"
    secret = SIGNING_KEY_ROW["publicKey"].encode()
    signature = b"" if algorithm == "none" else hmac.digest(secret, signed.encode(), hashlib.sha256)
    assert verify_token(f"{signed}.{encode(signature)}", make_repo()) is None


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "é.é.é", make_token(kid=None)])
def test_garbage_is_refused(token):
    assert verify_token(token, make_repo()) is None


def test_keys_are_loaded_once_and_again_after_an_hour(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(tokens.time, "monotonic", lambda: now[0])
    repo = make_repo()
    for _ in range(3):
        verify_token(make_token(), repo)
    assert repo.list_signing_keys.call_count == 1
    now[0] += 3601
    verify_token(make_token(), repo)
    assert repo.list_signing_keys.call_count == 2


def test_unknown_keys_reload_at_most_every_ten_seconds(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(tokens.time, "monotonic", lambda: now[0])
    repo = make_repo(list_signing_keys=[])
    for i in range(20):
        assert verify_token(make_token(kid=f"made-up-{i}"), repo) is None
    assert repo.list_signing_keys.call_count == 1

    # A key created since is found once the delay has passed.
    repo.list_signing_keys.return_value = [SIGNING_KEY_ROW]
    now[0] += 11
    assert verify_token(make_token(), repo) == USER_ID


def test_unusable_key_does_not_block_the_others():
    broken = {"id": "broken", "publicKey": "{}"}
    repo = make_repo(list_signing_keys=[broken, SIGNING_KEY_ROW])
    assert verify_token(make_token(), repo) == USER_ID


def test_database_error_is_raised():
    repo = make_repo()
    repo.list_signing_keys.side_effect = RuntimeError("db down")
    with pytest.raises(RuntimeError):
        verify_token(make_token(), repo)
