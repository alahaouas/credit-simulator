"""GET/POST/DELETE /api/keys — API key management (E3)."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..auth import hash_api_key, require_user
from ..constants import API_KEY_DISPLAY_PREFIX_LEN, API_KEY_PREFIX
from ..db import require_repo
from ..limiter import limiter
from ..models import ApiKeySummaryResponse, CreatedApiKeyResponse
from ..repo import Repo

router = APIRouter()

MAX_API_KEYS_PER_USER = 20
MAX_KEY_NAME_LENGTH = 100


def _generate_key() -> tuple[str, str, str]:
    """Return (full_key, pbkdf2_hash, display_prefix)."""
    raw = secrets.token_hex(32)
    full_key = f"{API_KEY_PREFIX}{raw}"
    key_hash = hash_api_key(full_key)
    key_prefix = full_key[:API_KEY_DISPLAY_PREFIX_LEN]
    return full_key, key_hash, key_prefix


class CreateKeyRequest(BaseModel):
    name: str


@router.get("/keys", response_model=list[ApiKeySummaryResponse], summary="List API keys")
def list_keys(
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> list[dict]:
    return repo.list_api_keys(user_id)


@router.post("/keys", status_code=201, response_model=CreatedApiKeyResponse, summary="Create an API key")
@limiter.limit("20/minute")
def create_key(
    request: Request,
    body: CreateKeyRequest,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Key name cannot be empty")
    if len(name) > MAX_KEY_NAME_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Key name must be {MAX_KEY_NAME_LENGTH} characters or fewer",
        )
    if repo.count_api_keys(user_id) >= MAX_API_KEYS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum of {MAX_API_KEYS_PER_USER} API keys per user reached",
        )
    full_key, key_hash, key_prefix = _generate_key()
    row = repo.create_api_key(user_id, name=name, key_hash=key_hash, key_prefix=key_prefix)
    return {**row, "key": full_key}


@router.delete("/keys/{key_id}", status_code=204, summary="Revoke an API key")
def delete_key(
    key_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> None:
    if not repo.delete_api_key(user_id, key_id):
        raise HTTPException(status_code=404, detail="API key not found")
