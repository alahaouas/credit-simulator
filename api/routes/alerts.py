"""GET/POST/DELETE /api/alerts — rate alert management (C5)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator

from credit_simulator.fetcher import has_live_source

from ..auth import require_user
from ..constants import SUPPORTED_COUNTRIES
from ..db import require_repo
from ..limiter import limiter
from ..models import AlertListResponse, AlertResponse
from ..repo import Repo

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
        if not has_live_source(s):
            raise ValueError(f"rate alerts are not available for '{s}' because it has no live rate source")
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
def list_alerts(user_id: str = Depends(require_user), repo: Repo = Depends(require_repo)) -> dict:
    return {"alerts": repo.list_alerts(user_id)}


@router.post("/alerts", status_code=201, response_model=AlertResponse, summary="Create a rate alert")
@limiter.limit("20/minute")
def create_alert(
    request: Request,
    body: RateAlertCreate,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    if repo.count_alerts(user_id) >= MAX_ALERTS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum of {MAX_ALERTS_PER_USER} rate alerts per user reached",
        )
    return repo.create_alert(user_id, country=body.country, target_rate=body.target_rate)


@router.delete("/alerts/{alert_id}", status_code=204, summary="Delete a rate alert")
def delete_alert(
    alert_id: str,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> None:
    if not repo.delete_alert(user_id, alert_id):
        raise HTTPException(status_code=404, detail="Alert not found.")
