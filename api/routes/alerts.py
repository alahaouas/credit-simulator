"""GET/POST/DELETE /api/alerts — rate alert management (C5)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator

from ..auth import require_user
from ..constants import SUPPORTED_COUNTRIES
from ..db import get_db
from ..limiter import limiter
from ..models import AlertListResponse, AlertResponse

router = APIRouter()

MAX_ALERTS_PER_USER = 20


class RateAlertCreate(BaseModel):
    country: str
    target_rate: str  # decimal fraction e.g. "0.030" for 3.0%

    @field_validator("country", mode="before")
    @classmethod
    def validate_country(cls, v: object) -> str:
        s = str(v).upper()
        if s not in SUPPORTED_COUNTRIES:
            raise ValueError(f"unsupported country '{v}'; must be one of {sorted(SUPPORTED_COUNTRIES)}")
        return s

    @field_validator("target_rate", mode="before")
    @classmethod
    def validate_rate(cls, v: object) -> str:
        try:
            d = Decimal(str(v))
        except InvalidOperation as err:
            raise ValueError(f"cannot parse {v!r} as a decimal") from err
        if not (Decimal("0") < d < Decimal("1")):
            raise ValueError(
                "target_rate must be a decimal fraction between 0 and 1 (e.g. 0.035 for 3.5%)"
            )
        # Fixed-point formatting avoids scientific notation (e.g. "1E-7") so
        # downstream string parsers like the rate-alerts Edge Function always
        # receive plain decimal digits.
        return format(d, "f")


@router.get("/alerts", response_model=AlertListResponse, summary="List the user's rate alerts")
def list_alerts(user_id: str = Depends(require_user), db=Depends(get_db)) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    res = (
        db.table("rate_alerts")
        .select("id, country, target_rate, active, created_at, last_notified_at")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return {"alerts": res.data or []}


@router.post("/alerts", status_code=201, response_model=AlertResponse, summary="Create a rate alert")
@limiter.limit("20/minute")
def create_alert(
    request: Request,
    body: RateAlertCreate,
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    existing = db.table("rate_alerts").select("id").eq("user_id", user_id).execute()
    if len(existing.data or []) >= MAX_ALERTS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum of {MAX_ALERTS_PER_USER} rate alerts per user reached",
        )
    payload = {"user_id": user_id, "country": body.country, "target_rate": body.target_rate}
    res = db.table("rate_alerts").insert(payload).execute()
    row = res.data[0] if isinstance(getattr(res, "data", None), list) and res.data else {}
    return {
        "id": row.get("id", "") if isinstance(row, dict) else "",
        "country": body.country,
        "target_rate": body.target_rate,
        "active": True,
        "created_at": row.get("created_at", "") if isinstance(row, dict) else "",
        "last_notified_at": None,
    }


@router.delete("/alerts/{alert_id}", status_code=204, summary="Delete a rate alert")
def delete_alert(
    alert_id: str,
    user_id: str = Depends(require_user),
    db=Depends(get_db),
) -> None:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    res = (
        db.table("rate_alerts")
        .delete()
        .eq("id", alert_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Alert not found.")
