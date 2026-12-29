"""Endpoints called by scheduled workflows, not by users."""
from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException

from .. import mailer
from ..db import require_repo
from ..jobs import rate_alerts
from ..repo import Repo

router = APIRouter(prefix="/internal", include_in_schema=False)


def require_cron_secret(x_cron_secret: Annotated[str, Header()] = "") -> None:
    """Refuse everybody when CRON_SECRET is not set."""
    expected = os.environ.get("CRON_SECRET", "").strip()
    if not expected or not hmac.compare_digest(x_cron_secret.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.post("/rate-alerts/run", dependencies=[Depends(require_cron_secret)])
def run_rate_alerts(repo: Repo = Depends(require_repo)) -> dict:
    if not mailer.is_configured():
        raise HTTPException(status_code=503, detail="Email is not configured")
    return rate_alerts.run(repo)
