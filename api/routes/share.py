"""Share-token endpoints (Layer 6 A5).

POST   /api/simulations/{id}/share   – generate a share token (auth required)
DELETE /api/simulations/{id}/share   – revoke the share token (auth required)
GET    /api/share/{token}            – fetch a simulation by token (no auth)
"""
from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import require_user
from ..db import require_repo
from ..limiter import limiter
from ..models import SharedSimulationResponse, ShareTokenResponse
from ..repo import Repo

router = APIRouter()

SHARE_TOKEN_TTL = timedelta(days=30)


@router.post("/simulations/{sim_id}/share", response_model=ShareTokenResponse, summary="Generate a public share token")
def generate_share_token(
    sim_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    row = repo.get_simulation(user_id, sim_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Simulation not found")

    existing = active_share_token(row)
    if existing:
        return {"share_token": existing, "expires_at": row.get("share_token_expires_at")}

    token = secrets.token_urlsafe(32)
    new_expiry = (datetime.now(UTC) + SHARE_TOKEN_TTL).isoformat()
    if not repo.set_share_token(user_id, sim_id, token, new_expiry):
        raise HTTPException(status_code=500, detail="Failed to save share token")
    return {"share_token": token, "expires_at": new_expiry}


def _parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def active_share_token(row: dict) -> str | None:
    """Return the row's share token, or None when it has none or it has expired."""
    token = row.get("share_token")
    expires_at = row.get("share_token_expires_at")
    if token and (expires_at is None or _parse_iso(expires_at) > datetime.now(UTC)):
        return token
    return None


@router.delete("/simulations/{sim_id}/share", status_code=204, summary="Revoke a share token")
def revoke_share_token(
    sim_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> None:
    if not repo.set_share_token(user_id, sim_id, None, None):
        raise HTTPException(status_code=404, detail="Simulation not found")


@router.get("/share/{token}", response_model=SharedSimulationResponse, summary="Fetch a shared simulation (no auth required)")
@limiter.limit("30/minute")
def get_shared_simulation(
    request: Request,
    token: str,
    repo: Repo = Depends(require_repo),
) -> dict:
    row = repo.find_shared_simulation(token)
    if row is None:
        raise HTTPException(status_code=404, detail="Shared simulation not found")

    expires_at = row.pop("share_token_expires_at", None)
    if expires_at is not None and _parse_iso(expires_at) <= datetime.now(UTC):
        raise HTTPException(status_code=404, detail="Shared simulation not found")
    return row
