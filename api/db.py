"""Database dependencies. The connection string is in ``DATABASE_URL``."""
from __future__ import annotations

import os
from collections.abc import Iterator
from functools import partial

from fastapi import Depends, HTTPException

from .repo import Repo, connect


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
