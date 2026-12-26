"""GET/DELETE /api/simulations — simulation history for authenticated users."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth import require_user
from ..db import get_db
from ..models import (
    SimulationDetailResponse,
    SimulationListResponse,
    SimulationMetaUpdate,
    SimulationStatsResponse,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _to_decimal(value: object) -> Decimal:
    if value is None:
        return Decimal(0)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        logger.warning("simulation_stats: could not parse %r as Decimal, treating as 0", value)
        return Decimal(0)


def _to_int(value: object) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        logger.warning("simulation_stats: could not parse %r as int, treating as 0", value)
        return 0


def _try_stats_rpc(db, user_id: str) -> dict | None:
    """Aggregate stats in Postgres via RPC when available, else return None to fall back."""
    try:
        rpc_resp = db.rpc("get_user_simulation_stats", {"p_user_id": user_id}).execute()
    except Exception as exc:
        logger.warning("simulation_stats: RPC unavailable, falling back to Python scan: %s", exc)
        return None
    data = getattr(rpc_resp, "data", None)
    row = data[0] if isinstance(data, list) and data else None
    if not isinstance(row, dict) or "total_count" not in row:
        logger.warning("simulation_stats: unexpected RPC response, falling back to Python scan")
        return None
    count = int(row["total_count"] or 0)
    if count == 0:
        return {
            "total_count": 0,
            "avg_monthly_installment": None,
            "avg_loan_duration_months": None,
            "total_principal": None,
            "avg_down_payment": None,
        }
    return {
        "total_count": count,
        "avg_monthly_installment": str(row["avg_monthly_installment"]),
        "avg_loan_duration_months": int(row["avg_loan_duration_months"]),
        "total_principal": str(row["total_principal"]),
        "avg_down_payment": str(row["avg_down_payment"]),
    }


@router.get("/simulations/stats", response_model=SimulationStatsResponse, summary="Aggregate stats for the authenticated user's simulations")
def simulation_stats(
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    rpc_result = _try_stats_rpc(db, user_id)
    if rpc_result is not None:
        return rpc_result
    resp = (
        db.table("simulations")
        .select("result")
        .eq("user_id", user_id)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return {
            "total_count": 0,
            "avg_monthly_installment": None,
            "avg_loan_duration_months": None,
            "total_principal": None,
            "avg_down_payment": None,
        }

    count = len(rows)
    total_installment = Decimal(0)
    total_duration = 0
    total_principal = Decimal(0)
    total_down_payment = Decimal(0)

    for row in rows:
        r = row.get("result") or {}
        plan = r.get("plan") or {}
        total_installment += _to_decimal(plan.get("monthly_installment"))
        total_duration += _to_int(r.get("loan_duration_months"))
        total_principal += _to_decimal(r.get("loan_principal"))
        total_down_payment += _to_decimal(r.get("down_payment"))

    return {
        "total_count": count,
        "avg_monthly_installment": str(total_installment / count),
        "avg_loan_duration_months": total_duration // count,
        "total_principal": str(total_principal),
        "avg_down_payment": str(total_down_payment / count),
    }


@router.get("/simulations", response_model=SimulationListResponse, summary="List saved simulations")
def list_simulations(
    user_id: str = Depends(require_user),
    db=Depends(get_db),
    search: str | None = Query(None, max_length=100),
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    if cursor is not None:
        # Unencoded `+` in URL query strings decodes to a space before the TZ offset.
        normalized_cursor = re.sub(r" (\d{2}:\d{2})$", r"+\1", cursor.strip())
        try:
            datetime.fromisoformat(normalized_cursor.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="cursor must be a valid ISO-8601 timestamp"
            ) from exc
        cursor = normalized_cursor

    safe = re.sub(r"[^\w\s-]", "", search.strip()) if search else None
    query = (
        db.table("simulations")
        .select("id,created_at,inputs,result,name,tags")
        .eq("user_id", user_id)
    )
    if safe:
        # Escape SQL ILIKE single-character wildcard `_` (matched by `\w`).
        safe_like = safe.replace("_", r"\_")
        query = query.or_(f"name.ilike.%{safe_like}%,tags.cs.{{{safe}}}")
    if cursor:
        query = query.lt("created_at", cursor)
    resp = query.order("created_at", desc=True).limit(limit + 1).execute()
    rows = list(resp.data or [])
    if len(rows) > limit:
        next_cursor = rows[limit - 1]["created_at"]
        rows = rows[:limit]
    else:
        next_cursor = None
    return {"items": rows, "next_cursor": next_cursor}


@router.get("/simulations/{sim_id}", response_model=SimulationDetailResponse, summary="Get a saved simulation")
def get_simulation(
    sim_id: str,
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    resp = (
        db.table("simulations")
        .select("*")
        .eq("id", sim_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return resp.data[0]


@router.patch("/simulations/{sim_id}", response_model=SimulationDetailResponse, summary="Rename or re-tag a saved simulation")
def update_simulation_meta(
    sim_id: str,
    meta: SimulationMetaUpdate,
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    patch: dict = {}
    if "name" in meta.model_fields_set:
        patch["name"] = meta.name
    if "tags" in meta.model_fields_set:
        patch["tags"] = meta.tags or []
    if not patch:
        raise HTTPException(status_code=400, detail="No fields to update")

    resp = (
        db.table("simulations")
        .update(patch)
        .eq("id", sim_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return resp.data[0]


@router.delete("/simulations/{sim_id}", status_code=204, summary="Delete a saved simulation")
def delete_simulation(
    sim_id: str,
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> None:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    resp = (
        db.table("simulations")
        .delete()
        .eq("id", sim_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Simulation not found")
