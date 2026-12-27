"""Verification of the sign-in tokens issued by Better Auth (web/lib/auth-server.ts).

Tokens are short-lived JWTs signed with Ed25519. The public keys are read from the
``jwks`` table: an HTTP call to the site's own key endpoint would be refused on
password-protected Vercel previews, and would let a made-up token trigger a request.
"""
from __future__ import annotations

import json
import logging
import time
from uuid import UUID

import jwt

from .repo import Repo

logger = logging.getLogger(__name__)

# Same values in web/lib/auth-server.ts.
ISSUER = "credit-simulator"
AUDIENCE = "credit-simulator-api"
_ALGORITHM = "EdDSA"
_CLOCK_SKEW_SECONDS = 10

_KEYS_TTL_SECONDS = 3600.0
# An unknown key id reloads the keys at most this often: anyone can make one up.
_MIN_RELOAD_SECONDS = 10.0

_keys: dict[str, jwt.PyJWK] = {}
_loaded_at: float | None = None


def clear_keys() -> None:
    """Forget the cached public keys (used in tests)."""
    global _keys, _loaded_at
    _keys, _loaded_at = {}, None


def _load_keys(repo: Repo) -> None:
    global _keys, _loaded_at
    keys = {}
    for row in repo.list_signing_keys():
        try:
            keys[row["id"]] = jwt.PyJWK(json.loads(row["publicKey"]), algorithm=_ALGORITHM)
        except (ValueError, jwt.PyJWTError):
            logger.error("signing key %s is unusable", row["id"])
    _keys, _loaded_at = keys, time.monotonic()


def _find_key(kid: object, repo: Repo) -> jwt.PyJWK | None:
    if not isinstance(kid, str):
        return None
    age = None if _loaded_at is None else time.monotonic() - _loaded_at
    if age is None or age > _KEYS_TTL_SECONDS or (kid not in _keys and age > _MIN_RELOAD_SECONDS):
        _load_keys(repo)
    return _keys.get(kid)


def verify_token(token: str, repo: Repo) -> str | None:
    """Return the user id of a valid token, or None. Database errors are raised."""
    try:
        key = _find_key(jwt.get_unverified_header(token).get("kid"), repo)
        if key is None:
            return None
        claims = jwt.decode(
            token,
            key,
            algorithms=[_ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            leeway=_CLOCK_SKEW_SECONDS,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
        return str(UUID(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError):
        return None
