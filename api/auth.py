"""FastAPI authentication dependencies.

Supports two auth schemes:
- Bearer <jwt>  — sign-in token of the web app, via Authorization header (api/tokens.py)
- csim_<hex>    — API key via X-Api-Key header (E3)

Failure semantics (per the security-controls rule: a check that cannot resolve
its required context must reject, not silently fall back):
- Invalid / expired token or key → return None  (request treated as anonymous)
- Database not configured or down → HTTP 503    (never silent fallback)
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from .constants import API_KEY_PREFIX
from .db import get_repo
from .limiter import limit_api_key_attempts
from .repo import Repo
from .tokens import verify_token

logger = logging.getLogger(__name__)

_API_KEY_SALT = b"credit-simulator/api-key/v1"
# Keys are 256 random bits, so a fast keyed hash would be as safe. PBKDF2 stays because
# CodeQL (py/weak-sensitive-data-hashing) flags anything faster; its CPU cost is bounded
# by limit_api_key_attempts.
_API_KEY_ITERATIONS = 600_000
# Generated keys are API_KEY_PREFIX ("csim_") + 64 lowercase hex chars (32 random bytes).
_API_KEY_RE = re.compile(rf"^{re.escape(API_KEY_PREFIX)}[0-9a-f]{{64}}$")


def hash_api_key(key: str) -> str:
    """Deterministic PBKDF2-HMAC-SHA256 hash used for both storage and lookup."""
    digest = hashlib.pbkdf2_hmac(
        "sha256", key.encode(), _API_KEY_SALT, _API_KEY_ITERATIONS
    )
    return digest.hex()


def optional_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
    repo: Repo | None = Depends(get_repo),
) -> str | None:
    """Return the authenticated user's UUID, or None for anonymous requests.

    Checks Bearer token first, then X-Api-Key.
    Raises 503 if auth material is provided but the database is not configured
    or fails, and 429 when one address sends too many API keys.
    A verified user id is also stored on ``request.state.user_id``, which the
    rate limiter uses as the bucket key (api/limiter.py).
    """
    user_id = _resolve_user(request, authorization, x_api_key, repo)
    request.state.user_id = user_id
    return user_id


def _resolve_user(
    request: Request,
    authorization: str | None,
    x_api_key: str | None,
    repo: Repo | None,
) -> str | None:
    # --- Bearer token ---
    if authorization is not None and authorization.startswith("Bearer "):
        if repo is None:
            raise HTTPException(status_code=503, detail="Authentication service not configured")
        try:
            return verify_token(authorization.removeprefix("Bearer "), repo)
        except Exception as exc:
            logger.warning("database error verifying Bearer token: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Authentication service error") from exc

    # --- API key ---
    if x_api_key is not None:
        if repo is None:
            raise HTTPException(status_code=503, detail="Authentication service not configured")
        # Malformed keys never reach PBKDF2 (600k iterations). A made-up key with the
        # right shape does, so attempts are also capped per address before hashing.
        if not _API_KEY_RE.fullmatch(x_api_key):
            return None
        limit_api_key_attempts(request)
        key_hash = hash_api_key(x_api_key)
        try:
            return repo.use_api_key(key_hash)
        except Exception as exc:
            logger.warning("database error verifying API key: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Authentication service error") from exc

    return None


def require_user(user_id: Annotated[str | None, Depends(optional_user)] = None) -> str:
    """Like optional_user but raises 401 when unauthenticated."""
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id
