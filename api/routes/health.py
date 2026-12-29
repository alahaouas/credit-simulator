"""GET /api/health, GET /api/health/database: what an uptime monitor calls (docs/monitoring.md)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..db import require_repo
from ..limiter import limiter
from ..models import HealthResponse
from ..repo import Repo

logger = logging.getLogger(__name__)
router = APIRouter()


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/health", response_model=HealthResponse, summary="Check that the API answers")
def health(response: Response) -> dict:
    """Touch neither the database nor Redis, so it can be called every few minutes."""
    _no_store(response)
    return {"status": "ok"}


@router.get("/health/database", response_model=HealthResponse, summary="Check that the database answers")
@limiter.limit("10/minute")
def database_health(request: Request, response: Response, repo: Repo = Depends(require_repo)) -> dict:
    """Read one row. The rate limit also makes this check fail when Redis is down."""
    _no_store(response)
    try:
        repo.check()
    except Exception as exc:
        # Type only: the message can contain the host and the role.
        logger.error("database health check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ok"}
