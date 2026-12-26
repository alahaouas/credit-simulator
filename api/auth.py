"""FastAPI authentication dependencies.

Supports two auth schemes:
- Bearer <supabase_jwt>  — via Authorization header
- csim_<hex>            — API key via X-Api-Key header (E3)

Failure semantics (per the security-controls rule: a check that cannot resolve
its required context must reject, not silently fall back):
- Invalid / expired token              → return None  (request treated as anonymous)
- Auth backend reachable but rejecting → return None  (anonymous)
- Auth backend errored / unreachable   → HTTP 503     (never silent fallback)
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import re
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from .constants import API_KEY_PREFIX
from .db import get_db
from .limiter import limit_api_key_attempts

logger = logging.getLogger(__name__)

# supabase-py >= 2.x moved AuthApiError from gotrue.errors to supabase_auth.errors.
# Try supabase_auth first, then legacy gotrue, falling back to a sentinel only if
# neither package is installed.
try:
    from supabase_auth.errors import AuthApiError as _AuthRejected  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - legacy supabase-py fallback
    try:
        from gotrue.errors import AuthApiError as _AuthRejected  # type: ignore[import-not-found]
    except ImportError:
        class _AuthRejected(Exception):
            pass

AuthRejected = _AuthRejected

# AuthApiError also covers GoTrue's own 429 and 500 responses. Only these statuses
# say something about the token; the rest are backend failures (503).
_TOKEN_REJECTED_STATUSES = frozenset({400, 401, 403, 404})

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
    db=Depends(get_db),
) -> str | None:
    """Return the authenticated user's UUID, or None for anonymous requests.

    Checks Bearer token first, then X-Api-Key.
    Raises 503 if auth material is provided but Supabase is not configured,
    or if the auth backend errors unexpectedly, and 429 when one address sends
    too many API keys.
    A verified user id is also stored on ``request.state.user_id``, which the
    rate limiter uses as the bucket key (api/limiter.py).
    """
    user_id = _resolve_user(request, authorization, x_api_key, db)
    request.state.user_id = user_id
    return user_id


def _resolve_user(
    request: Request, authorization: str | None, x_api_key: str | None, db
) -> str | None:
    # --- Bearer token (Supabase JWT) ---
    if authorization is not None and authorization.startswith("Bearer "):
        if db is None:
            raise HTTPException(status_code=503, detail="Authentication service not configured")
        token = authorization.removeprefix("Bearer ")
        try:
            resp = db.auth.get_user(token)
        except Exception as exc:
            if (
                isinstance(exc, AuthRejected)
                and getattr(exc, "status", None) in _TOKEN_REJECTED_STATUSES
            ):
                return None
            logger.warning("auth backend error verifying Bearer token: %s", exc)
            raise HTTPException(status_code=503, detail="Authentication service error") from exc
        if resp is None or resp.user is None:
            return None
        return str(resp.user.id)

    # --- API key ---
    if x_api_key is not None:
        if db is None:
            raise HTTPException(status_code=503, detail="Authentication service not configured")
        # Malformed keys never reach PBKDF2 (600k iterations). A made-up key with the
        # right shape does, so attempts are also capped per address before hashing.
        if not _API_KEY_RE.fullmatch(x_api_key):
            return None
        limit_api_key_attempts(request)
        key_hash = hash_api_key(x_api_key)
        try:
            resp = (
                db.table("api_keys")
                .select("user_id,id")
                .eq("key_hash", key_hash)
                .execute()
            )
        except Exception as exc:
            logger.warning("auth backend error verifying API key: %s", exc)
            raise HTTPException(status_code=503, detail="Authentication service error") from exc
        if not resp.data:
            return None
        row = resp.data[0]
        with contextlib.suppress(Exception):
            db.table("api_keys").update(
                {"last_used_at": datetime.now(UTC).isoformat()}
            ).eq("id", row["id"]).execute()
        return str(row["user_id"])

    return None


def require_user(user_id: Annotated[str | None, Depends(optional_user)] = None) -> str:
    """Like optional_user but raises 401 when unauthenticated."""
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id
