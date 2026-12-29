"""GET/PUT /api/preferences — user preferences (E1)."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..auth import require_user
from ..constants import DEFAULT_USER_PREFERENCES
from ..db import require_repo
from ..models import UserPreferencesModel, UserPreferencesResponse
from ..repo import Repo

router = APIRouter()


@router.get("/preferences", response_model=UserPreferencesResponse, summary="Get user preferences")
def get_preferences(
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    return repo.get_preferences(user_id) or dict(DEFAULT_USER_PREFERENCES)


@router.put("/preferences", response_model=UserPreferencesResponse, summary="Update user preferences")
def update_preferences(
    body: UserPreferencesModel,
    user_id: str = Depends(require_user),
    repo: Repo = Depends(require_repo),
) -> dict:
    preferences = {
        "default_country": body.default_country,
        "default_optimization_preference": body.default_optimization_preference,
        "currency_display": body.currency_display,
    }
    repo.save_preferences(user_id, **preferences)
    return preferences
