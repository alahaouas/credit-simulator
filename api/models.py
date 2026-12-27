"""Pydantic request/response models for the Credit Simulator API.

Monetary and rate fields are typed as str so that JSON numbers (IEEE-754
floats) never silently truncate financial precision.  Validators confirm
that each value parses as a valid Decimal before it reaches the domain layer.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, field_validator

from credit_simulator.config import MIN_LOAN_DURATION_MONTHS, VALID_PREFERENCES

from .constants import CURRENCY_DISPLAY_OPTIONS, SUPPORTED_COUNTRIES

MAX_LOAN_DURATION_MONTHS = 600  # 50 years — matches the CLI's own sanity cap


class UserPreferencesModel(BaseModel):
    """Body model for PUT /api/preferences (E1)."""

    default_country: str = "BE"
    default_optimization_preference: str = "balanced"
    currency_display: str = "symbol"

    @field_validator("default_country", mode="before")
    @classmethod
    def validate_country(cls, v: object) -> str:
        s = str(v).upper()
        if s not in SUPPORTED_COUNTRIES:
            raise ValueError(f"unsupported country '{v}'; must be one of {sorted(SUPPORTED_COUNTRIES)}")
        return s

    @field_validator("default_optimization_preference", mode="before")
    @classmethod
    def validate_pref(cls, v: object) -> str:
        if v not in VALID_PREFERENCES:
            raise ValueError(
                f"optimization_preference must be one of {sorted(VALID_PREFERENCES)}, got {v!r}"
            )
        return str(v)

    @field_validator("currency_display", mode="before")
    @classmethod
    def validate_currency_display(cls, v: object) -> str:
        if v not in CURRENCY_DISPLAY_OPTIONS:
            raise ValueError(f"currency_display must be 'symbol' or 'code', got {v!r}")
        return str(v)


class SimulationMetaUpdate(BaseModel):
    """Body model for PATCH /api/simulations/{id} (A1 — naming & tagging).

    Both fields are optional; only fields present in the request are applied.
    Sending ``name: null`` (or an empty/whitespace string) clears the name.
    """

    name: str | None = None
    tags: list[str] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, v: object) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        if len(s) > 120:
            raise ValueError("name must be 120 characters or fewer")
        return s or None

    @field_validator("tags", mode="before")
    @classmethod
    def validate_tags(cls, v: object) -> list[str] | None:
        if v is None:
            return None
        if not isinstance(v, list):
            raise ValueError("tags must be a list of strings")
        cleaned: list[str] = []
        for tag in v:
            s = str(tag).strip()
            if not s:
                continue
            if len(s) > 40:
                raise ValueError("each tag must be 40 characters or fewer")
            if s not in cleaned:
                cleaned.append(s)
        if len(cleaned) > 20:
            raise ValueError("a simulation can have at most 20 tags")
        return cleaned


class SimulateRequest(BaseModel):
    # --- Mandatory ---
    property_price: str
    monthly_net_income: str
    available_savings: str

    # --- Optional property ---
    country: str | None = None
    profile_quality: str | None = None

    # --- Optional overrides (all monetary / rate fields as str) ---
    purchase_taxes: str | None = None
    annual_interest_rate: str | None = None
    insurance_rate: str | None = None
    min_down_payment_ratio: str | None = None
    max_loan_duration_months: int | None = None
    fixed_loan_duration_months: int | None = None

    # --- Optional buyer constraints ---
    max_debt_ratio: str | None = None
    max_monthly_payment: str | None = None
    preferred_down_payment: str | None = None

    # --- Optimization ---
    optimization_preference: str = "balanced"
    opportunity_cost_rate: str | None = None

    # --- Response shaping ---
    include_schedule: bool = False
    include_sweet_spot: bool = True

    # --- Validators ---

    @field_validator("property_price", "monthly_net_income", "available_savings", mode="before")
    @classmethod
    def validate_positive_decimal(cls, v: object) -> str:
        if v is None:
            raise ValueError("field is required")
        try:
            d = Decimal(str(v))
        except InvalidOperation as err:
            raise ValueError(f"cannot parse {v!r} as a decimal number") from err
        if d <= 0:
            raise ValueError(f"must be > 0, got {v!r}")
        return str(v)

    @field_validator(
        "purchase_taxes",
        "annual_interest_rate",
        "insurance_rate",
        "min_down_payment_ratio",
        "max_debt_ratio",
        "max_monthly_payment",
        "preferred_down_payment",
        "opportunity_cost_rate",
        mode="before",
    )
    @classmethod
    def validate_optional_decimal(cls, v: object) -> str | None:
        if v is None:
            return None
        try:
            d = Decimal(str(v))
        except InvalidOperation as err:
            raise ValueError(f"cannot parse {v!r} as a decimal number") from err
        if d < 0:
            raise ValueError(f"must be >= 0, got {v!r}")
        return str(v)

    @field_validator("max_loan_duration_months", "fixed_loan_duration_months", mode="before")
    @classmethod
    def validate_loan_duration_months(cls, v: object) -> int | None:
        if v is None:
            return None
        try:
            i = int(v)
        except (TypeError, ValueError) as err:
            raise ValueError(f"cannot parse {v!r} as an integer") from err
        if not (MIN_LOAN_DURATION_MONTHS <= i <= MAX_LOAN_DURATION_MONTHS):
            raise ValueError(
                f"must be between {MIN_LOAN_DURATION_MONTHS} and {MAX_LOAN_DURATION_MONTHS}, got {i}"
            )
        return i

    @field_validator("profile_quality", mode="before")
    @classmethod
    def validate_profile_quality(cls, v: object) -> str | None:
        if v is None:
            return None
        if v not in ("average", "best"):
            raise ValueError(f"profile_quality must be 'average' or 'best', got {v!r}")
        return str(v)

    @field_validator("optimization_preference", mode="before")
    @classmethod
    def validate_optimization_preference(cls, v: object) -> str:
        if v not in VALID_PREFERENCES:
            raise ValueError(
                f"optimization_preference must be one of "
                f"{sorted(VALID_PREFERENCES)}, got {v!r}"
            )
        return str(v)


# ---------------------------------------------------------------------------
# Response models (OpenAPI contract schemas)
# ---------------------------------------------------------------------------


class LoanPlanResponse(BaseModel):
    loan_principal: str
    annual_interest_rate: str
    annual_insurance_rate: str
    loan_duration_months: int
    monthly_emi: str
    monthly_insurance: str
    monthly_installment: str
    monthly_interest_first: str
    total_interest_paid: str
    total_insurance_paid: str
    total_cost_of_credit: str
    total_repaid: str
    effective_annual_rate: str


class OptimizedResultResponse(BaseModel):
    down_payment: str
    loan_principal: str
    loan_duration_months: int
    ltv_ratio: str
    country: str
    profile_quality: str
    currency: str
    monthly_net_income: str
    property_price: str
    purchase_taxes: str
    total_acquisition_cost: str
    optimization_preference: str
    parameters_source: dict[str, str]
    plan: LoanPlanResponse


class AmortizationRowResponse(BaseModel):
    period: int
    opening_balance: str
    monthly_installment: str
    principal_component: str
    interest_component: str
    insurance_component: str
    closing_balance: str


class SweetSpotMilestoneResponse(BaseModel):
    label: str
    down_payment: str
    loan_principal: str
    plan: LoanPlanResponse
    ltv_ratio: str
    dti_ratio: str
    savings_remaining: str
    is_sweet_spot: bool
    effective_rate: str
    is_rate_floor: bool
    is_user_choice: bool


class TierEconomicsResponse(BaseModel):
    ltv_range: str
    effective_rate: str
    rate_delta_label: str
    saving_per_1k: str
    annual_yield: str
    is_best_tier: bool


class SweetSpotAnalysisResponse(BaseModel):
    milestones: list[SweetSpotMilestoneResponse]
    sweet_spot_reason: str
    reserve_warning: str
    duration_months: int
    marginal_saving_per_1k: str
    effective_annual_yield: str
    opportunity_cost_rate: str
    down_payment_is_efficient: bool
    rate_floor_down_payment: str | None = None
    tier_economics: list[TierEconomicsResponse]
    crossover_note: str


class SimulateResponse(BaseModel):
    result: OptimizedResultResponse
    sweet_spot: SweetSpotAnalysisResponse | None = None
    schedule: list[AmortizationRowResponse] | None = None


class SimulateAllResponse(BaseModel):
    results: dict[str, OptimizedResultResponse | None]


class HeatmapCellResponse(BaseModel):
    down_payment: str
    duration_months: int
    total_cost: str | None = None
    monthly_installment: str | None = None


class HeatmapResponse(BaseModel):
    cells: list[HeatmapCellResponse]


class ShareTokenResponse(BaseModel):
    share_token: str
    expires_at: str | None = None


class SharedSimulationResponse(BaseModel):
    """Public read-only payload returned by GET /api/share/{token}.

    ``result`` holds the flat ``OptimizedResult`` dict stored by POST /api/simulate
    (never nested under a second ``result`` key).
    """

    id: str
    created_at: str
    name: str | None = None
    result: dict


class AlertResponse(BaseModel):
    id: str
    country: str
    target_rate: str
    active: bool
    created_at: str
    last_notified_at: str | None = None


class AlertListResponse(BaseModel):
    alerts: list[AlertResponse]


class ApiKeySummaryResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    created_at: str
    last_used_at: str | None = None


class CreatedApiKeyResponse(ApiKeySummaryResponse):
    key: str


class LtvRateTierResponse(BaseModel):
    ltv_max: str
    rate_delta: str


class CountryProfileResponse(BaseModel):
    code: str
    currency: str
    annual_rate_average: str
    annual_rate_best: str
    insurance_rate_average: str
    insurance_rate_best: str
    purchase_tax_rate: str
    taxes_financeable: bool
    min_down_payment_ratio: str
    max_debt_ratio: str
    max_loan_duration_months: int
    last_updated_date: str
    has_live_source: bool
    ltv_rate_tiers: list[LtvRateTierResponse]


class ProfilesListResponse(BaseModel):
    profiles: dict[str, CountryProfileResponse]


class HealthResponse(BaseModel):
    status: str


class RefreshRateResponse(BaseModel):
    country: str
    annual_rate_average: str


class SimulationSummaryResponse(BaseModel):
    """One row of GET /api/simulations.

    ``inputs`` and ``result`` are returned as stored: older rows may not match the
    current request and result schemas, and must stay readable.
    """

    id: str
    created_at: str
    inputs: dict
    result: dict
    name: str | None = None
    tags: list[str] | None = None
    share_token: str | None = None


class SimulationListResponse(BaseModel):
    items: list[SimulationSummaryResponse]
    next_cursor: str | None = None


class SimulationDetailResponse(SimulationSummaryResponse):
    """A full simulation row, returned only to its owner."""

    user_id: str
    schedule: list[dict] | None = None
    share_token_expires_at: str | None = None


class SimulationStatsResponse(BaseModel):
    total_count: int
    avg_monthly_installment: str | None = None
    avg_loan_duration_months: int | None = None
    total_principal: str | None = None
    avg_down_payment: str | None = None


class UserPreferencesResponse(BaseModel):
    default_country: str
    default_optimization_preference: str
    currency_display: str
