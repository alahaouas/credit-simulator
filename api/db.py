"""Database and sign-in dependencies.

Data lives in Postgres (``DATABASE_URL``). Bearer tokens are still verified by Supabase
until phase 3 of docs/neon-migration-plan.md.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from functools import lru_cache, partial

from fastapi import Depends, HTTPException

from supabase import Client, create_client

from .repo import Repo, connect


@lru_cache(maxsize=1)
def _build_auth_client() -> Client | None:
    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        return None
    return create_client(url, key)


def get_auth_client() -> Client | None:
    return _build_auth_client()


def get_repo() -> Iterator[Repo | None]:
    """Yield the request's database access, or None when no database is configured."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        yield None
        return
    repo = Repo(partial(connect, url))
    try:
        yield repo
    finally:
        repo.close()


def require_repo(repo: Repo | None = Depends(get_repo)) -> Repo:
    """Like get_repo, but raise HTTP 503 when no database is configured."""
    if repo is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return repo
