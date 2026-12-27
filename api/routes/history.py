"""GET/DELETE /api/simulations — simulation history for authenticated users."""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth import require_user
from ..db import require_repo
from ..models import (
    SimulationDetailResponse,
    SimulationListResponse,
    SimulationMetaUpdate,
    SimulationStatsResponse,
)
from ..repo import Repo
from .share import active_share_token

router = APIRouter()


@router.get("/simulations/stats", response_model=SimulationStatsResponse, summary="Aggregate stats for the authenticated user's simulations")
def simulation_stats(
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    return repo.simulation_stats(user_id)


@router.get("/simulations", response_model=SimulationListResponse, summary="List saved simulations")
def list_simulations(
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
    search: str | None = Query(None, max_length=100),
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    before_cursor: str | None = None
    if cursor is not None:
        # Unencoded `+` in URL query strings decodes to a space before the TZ offset.
        normalized_cursor = re.sub(r" (\d{2}:\d{2})$", r"+\1", cursor.strip())
        try:
            parsed_cursor = datetime.fromisoformat(normalized_cursor.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="cursor must be a valid ISO-8601 timestamp"
            ) from exc
        # Re-emit canonical ISO-8601 so Python-accepted forms like week dates ("2026-W01-1")
        # never reach Postgres raw and trigger InvalidDatetimeFormat.
        before_cursor = parsed_cursor.isoformat()

    safe = re.sub(r"[^\w\s-]", "", search.strip()) if search else None
    # One row more than asked: it tells whether there is a next page.
    rows = repo.list_simulations(user_id, search=safe, before=before_cursor, limit=limit + 1)
    if len(rows) > limit:
        next_cursor = rows[limit - 1]["created_at"]
        rows = rows[:limit]
    else:
        next_cursor = None
    items = [{**row, "share_token": active_share_token(row)} for row in rows]
    return {"items": items, "next_cursor": next_cursor}


@router.get("/simulations/{sim_id}", response_model=SimulationDetailResponse, summary="Get a saved simulation")
def get_simulation(
    sim_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    row = repo.get_simulation(user_id, sim_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return row


@router.patch("/simulations/{sim_id}", response_model=SimulationDetailResponse, summary="Rename or re-tag a saved simulation")
def update_simulation_meta(
    sim_id: str,
    meta: SimulationMetaUpdate,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    patch: dict = {}
    if "name" in meta.model_fields_set:
        patch["name"] = meta.name
    if "tags" in meta.model_fields_set:
        patch["tags"] = meta.tags or []
    if not patch:
        raise HTTPException(status_code=400, detail="No fields to update")

    row = repo.update_simulation_meta(user_id, sim_id, patch)
    if row is None:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return {**row, "share_token": active_share_token(row)}


@router.delete("/simulations/{sim_id}", status_code=204, summary="Delete a saved simulation")
def delete_simulation(
    sim_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> None:
    if not repo.delete_simulation(user_id, sim_id):
        raise HTTPException(status_code=404, detail="Simulation not found")
