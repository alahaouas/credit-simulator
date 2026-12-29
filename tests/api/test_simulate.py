"""Tests for POST /api/simulate.

Covers:
- Happy-path response structure and field types
- Schedule and sweet-spot inclusion flags
- Financial consistency of the returned plan
- Input validation errors (missing fields, bad decimals, bad preference)
- Domain errors (infeasible inputs, unknown country)
- Optional parameter handling (country, profile_quality, fixed_duration)
- Auth: anonymous simulate works; authenticated simulate persists to DB
"""
from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient

from api.main import app
from tests.api.conftest import BASE, BEARER, USER_ID

client = TestClient(app)

# What the API adds to a request that leaves these fields out, as saved in the history.
_REQUEST_DEFAULTS = {
    "optimization_preference": "balanced",
    "include_sweet_spot": True,
    "include_schedule": False,
}

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

INFEASIBLE_PAYLOAD = {
    "property_price": "500000",
    "monthly_net_income": "1000",
    "available_savings": "1000",
}


class TestPlanAgreesWithSweetSpot:
    """The results page shows both parts of this response, one above the other."""

    def test_rich_buyer_is_not_told_to_spend_everything(self):
        data = client.post("/api/simulate", json={
            "property_price": "500000",
            "monthly_net_income": "6000",
            "available_savings": "2000000",
            "country": "BE",
            "profile_quality": "best",
            "optimization_preference": "balanced",
            "include_sweet_spot": True,
        }).json()
        sweet = [m for m in data["sweet_spot"]["milestones"] if m["is_sweet_spot"]]
        assert len(sweet) == 1
        assert Decimal(data["result"]["down_payment"]) == Decimal(sweet[0]["down_payment"])
        assert Decimal(data["result"]["loan_principal"]) > Decimal("100000")

    def test_pinned_down_payment_is_used_exactly(self):
        data = client.post(
            "/api/simulate",
            json={**BASE, "available_savings": "300000", "preferred_down_payment": "150000"},
        ).json()
        assert Decimal(data["result"]["down_payment"]) == Decimal("150000")
        chosen = [m for m in data["sweet_spot"]["milestones"] if m["is_user_choice"]]
        assert [Decimal(m["down_payment"]) for m in chosen] == [Decimal("150000")]


# ---------------------------------------------------------------------------
# Happy path — structure
# ---------------------------------------------------------------------------

class TestSimulateHappyPath:
    def test_returns_200(self):
        resp = client.post("/api/simulate", json=BASE)
        assert resp.status_code == 200

    def test_response_has_required_top_level_keys(self):
        data = client.post("/api/simulate", json=BASE).json()
        assert set(data.keys()) >= {"result", "sweet_spot", "schedule"}

    def test_result_has_required_fields(self):
        result = client.post("/api/simulate", json=BASE).json()["result"]
        for field in (
            "down_payment", "loan_principal", "loan_duration_months",
            "plan", "ltv_ratio", "country", "currency",
        ):
            assert field in result, f"missing field: {field}"

    def test_plan_has_required_fields(self):
        plan = client.post("/api/simulate", json=BASE).json()["result"]["plan"]
        for field in (
            "monthly_emi", "monthly_insurance", "monthly_installment",
            "total_interest_paid", "total_cost_of_credit", "effective_annual_rate",
        ):
            assert field in plan, f"missing plan field: {field}"

    def test_decimal_fields_serialised_as_strings(self):
        """No float leakage — every Decimal must arrive as a JSON string."""
        result = client.post("/api/simulate", json=BASE).json()["result"]
        for field in ("down_payment", "loan_principal", "ltv_ratio"):
            assert isinstance(result[field], str), f"{field!r} is not a string"
        plan = result["plan"]
        for field in ("monthly_emi", "monthly_insurance", "monthly_installment"):
            assert isinstance(plan[field], str), f"plan.{field!r} is not a string"

    def test_country_defaults_to_be(self):
        result = client.post("/api/simulate", json=BASE).json()["result"]
        assert result["country"] == "BE"
        assert result["currency"] == "EUR"


# ---------------------------------------------------------------------------
# Schedule option
# ---------------------------------------------------------------------------

class TestScheduleOption:
    def test_schedule_excluded_by_default(self):
        assert client.post("/api/simulate", json=BASE).json()["schedule"] is None

    def test_schedule_included_when_requested(self):
        data = client.post("/api/simulate", json={**BASE, "include_schedule": True}).json()
        assert data["schedule"] is not None
        assert isinstance(data["schedule"], list)
        assert len(data["schedule"]) > 0

    def test_schedule_row_structure(self):
        data = client.post("/api/simulate", json={**BASE, "include_schedule": True}).json()
        row = data["schedule"][0]
        for field in (
            "period", "opening_balance", "monthly_installment",
            "principal_component", "interest_component",
            "insurance_component", "closing_balance",
        ):
            assert field in row, f"missing schedule field: {field}"

    def test_schedule_first_period_is_1(self):
        data = client.post("/api/simulate", json={**BASE, "include_schedule": True}).json()
        assert data["schedule"][0]["period"] == 1

    def test_schedule_row_decimals_are_strings(self):
        data = client.post("/api/simulate", json={**BASE, "include_schedule": True}).json()
        row = data["schedule"][0]
        for field in ("opening_balance", "monthly_installment", "closing_balance"):
            assert isinstance(row[field], str), f"schedule row {field!r} is not a string"

    def test_schedule_length_matches_duration(self):
        payload = {**BASE, "fixed_loan_duration_months": 276, "include_schedule": True}
        data = client.post("/api/simulate", json=payload).json()
        assert len(data["schedule"]) == 276


# ---------------------------------------------------------------------------
# Sweet-spot option
# ---------------------------------------------------------------------------

class TestSweetSpotOption:
    def test_sweet_spot_included_by_default(self):
        data = client.post("/api/simulate", json=BASE).json()
        assert data["sweet_spot"] is not None

    def test_sweet_spot_excluded_when_not_requested(self):
        data = client.post("/api/simulate", json={**BASE, "include_sweet_spot": False}).json()
        assert data["sweet_spot"] is None

    def test_sweet_spot_has_milestones(self):
        sweet = client.post("/api/simulate", json=BASE).json()["sweet_spot"]
        assert "milestones" in sweet
        assert len(sweet["milestones"]) > 0


# ---------------------------------------------------------------------------
# Financial consistency
# ---------------------------------------------------------------------------

class TestFinancialConsistency:
    def test_monthly_installment_equals_emi_plus_insurance(self):
        plan = client.post("/api/simulate", json=BASE).json()["result"]["plan"]
        emi = Decimal(plan["monthly_emi"])
        ins = Decimal(plan["monthly_insurance"])
        installment = Decimal(plan["monthly_installment"])
        assert abs(installment - (emi + ins)) <= Decimal("0.01")

    def test_loan_principal_plus_down_payment_equals_acquisition_cost(self):
        result = client.post("/api/simulate", json=BASE).json()["result"]
        dp = Decimal(result["down_payment"])
        principal = Decimal(result["loan_principal"])
        acq = Decimal(result["total_acquisition_cost"])
        assert abs(dp + principal - acq) <= Decimal("0.01")

    def test_ltv_ratio_is_principal_over_property_price(self):
        result = client.post("/api/simulate", json=BASE).json()["result"]
        principal = Decimal(result["loan_principal"])
        price = Decimal(result["property_price"])
        ltv = Decimal(result["ltv_ratio"])
        expected = (principal / price).quantize(Decimal("0.0001"))
        assert ltv == expected

    def test_sweet_spot_duration_matches_optimized_result(self):
        resp = client.post(
            "/api/simulate",
            json={**BASE, "optimization_preference": "minimize_monthly_payment", "include_sweet_spot": True},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["sweet_spot"]["duration_months"] == body["result"]["loan_duration_months"]

    def test_sweet_spot_milestones_match_typed_schema(self):
        resp = client.post("/api/simulate", json={**BASE, "include_sweet_spot": True})
        assert resp.status_code == 200
        sweet_spot = resp.json()["sweet_spot"]
        assert sweet_spot is not None
        assert len(sweet_spot["milestones"]) >= 1
        m = sweet_spot["milestones"][0]
        assert "plan" in m
        assert Decimal(m["plan"]["monthly_installment"]) > 0
        assert Decimal(m["plan"]["total_cost_of_credit"]) >= 0
        assert Decimal(m["effective_rate"]) >= 0
        assert isinstance(m["is_sweet_spot"], bool)
        assert isinstance(sweet_spot["tier_economics"], list)


# ---------------------------------------------------------------------------
# Optional parameters
# ---------------------------------------------------------------------------

class TestOptionalParameters:
    def test_best_profile_quality_yields_lower_or_equal_rate(self):
        rate_avg = Decimal(
            client.post("/api/simulate", json=BASE).json()["result"]["plan"]["annual_interest_rate"]
        )
        rate_best = Decimal(
            client.post("/api/simulate", json={**BASE, "profile_quality": "best"})
            .json()["result"]["plan"]["annual_interest_rate"]
        )
        assert rate_best <= rate_avg

    def test_fixed_duration_is_honoured(self):
        result = client.post(
            "/api/simulate", json={**BASE, "fixed_loan_duration_months": 276}
        ).json()["result"]
        assert result["loan_duration_months"] == 276

    def test_country_gb_is_supported(self):
        resp = client.post("/api/simulate", json={**BASE, "country": "GB"})
        assert resp.status_code == 200
        assert resp.json()["result"]["country"] == "GB"

    def test_minimize_monthly_payment_preference(self):
        resp = client.post(
            "/api/simulate",
            json={**BASE, "optimization_preference": "minimize_monthly_payment"},
        )
        assert resp.status_code == 200

    def test_preferred_down_payment_is_used(self):
        result = client.post(
            "/api/simulate", json={**BASE, "preferred_down_payment": "70000"}
        ).json()["result"]
        assert Decimal(result["down_payment"]) == Decimal("70000")


# ---------------------------------------------------------------------------
# Input validation errors
# ---------------------------------------------------------------------------

class TestValidationErrors:
    def test_missing_mandatory_field_returns_422(self):
        payload = {"property_price": "300000", "monthly_net_income": "4000"}
        assert client.post("/api/simulate", json=payload).status_code == 422

    def test_zero_property_price_returns_422(self):
        assert client.post("/api/simulate", json={**BASE, "property_price": "0"}).status_code == 422

    def test_negative_savings_returns_422(self):
        assert client.post("/api/simulate", json={**BASE, "available_savings": "-1000"}).status_code == 422

    def test_non_numeric_price_returns_422(self):
        assert client.post("/api/simulate", json={**BASE, "property_price": "abc"}).status_code == 422

    def test_invalid_profile_quality_returns_422(self):
        assert (
            client.post("/api/simulate", json={**BASE, "profile_quality": "premium"}).status_code
            == 422
        )

    def test_invalid_optimization_preference_returns_422(self):
        assert (
            client.post("/api/simulate", json={**BASE, "optimization_preference": "bogus"}).status_code
            == 422
        )


# ---------------------------------------------------------------------------
# Domain errors
# ---------------------------------------------------------------------------

class TestDomainErrors:
    def test_unknown_country_returns_422(self):
        assert client.post("/api/simulate", json={**BASE, "country": "XX"}).status_code == 422

    def test_infeasible_savings_returns_422(self):
        assert client.post("/api/simulate", json=INFEASIBLE_PAYLOAD).status_code == 422

    def test_infeasible_response_contains_detail(self):
        assert "detail" in client.post("/api/simulate", json=INFEASIBLE_PAYLOAD).json()


# ---------------------------------------------------------------------------
# Auth integration — simulate + persistence
# ---------------------------------------------------------------------------

class TestSimulateWithAuth:
    def test_anonymous_simulate_still_returns_200(self):
        resp = client.post("/api/simulate", json=BASE)
        assert resp.status_code == 200

    def test_authenticated_simulate_returns_200(self, repo):
        resp = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 200

    def test_authenticated_simulate_saves_to_db(self, repo):
        body = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER}).json()
        repo.save_simulation.assert_called_once_with(
            USER_ID, inputs={**BASE, **_REQUEST_DEFAULTS}, result=body["result"], schedule=None
        )

    def test_failed_save_does_not_lose_the_result(self, repo):
        repo.save_simulation.side_effect = RuntimeError("db down")
        resp = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 200

    def test_invalid_token_treated_as_anonymous(self, repo):
        resp = client.post("/api/simulate", json=BASE, headers={"Authorization": "Bearer bad"})
        assert resp.status_code == 200
        repo.save_simulation.assert_not_called()

    def test_auth_backend_error_returns_503(self, repo):
        """Per security-controls rule: auth check that can't resolve must reject."""
        repo.list_signing_keys.side_effect = Exception("database unreachable")
        resp = client.post("/api/simulate", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 503

    def test_auth_header_without_database_returns_503(self):
        # No override → no database is configured → 503
        resp = client.post(
            "/api/simulate", json=BASE,
            headers={"Authorization": "Bearer some-token"},
        )
        assert resp.status_code == 503


# ---------------------------------------------------------------------------
# POST /api/simulate/all (B1)
# ---------------------------------------------------------------------------

ALL_PREFS = {
    "balanced",
    "minimize_total_cost",
    "minimize_monthly_payment",
    "minimize_duration",
    "minimize_down_payment",
}


class TestSimulateAll:
    def test_returns_200(self):
        resp = client.post("/api/simulate/all", json=BASE)
        assert resp.status_code == 200

    def test_response_has_results_key(self):
        data = client.post("/api/simulate/all", json=BASE).json()
        assert "results" in data

    def test_results_contains_all_five_preferences(self):
        results = client.post("/api/simulate/all", json=BASE).json()["results"]
        assert set(results.keys()) == ALL_PREFS

    def test_each_result_is_dict_or_null(self):
        results = client.post("/api/simulate/all", json=BASE).json()["results"]
        for pref, val in results.items():
            assert val is None or isinstance(val, dict), f"{pref}: expected dict or null, got {type(val)}"

    def test_feasible_results_have_required_fields(self):
        results = client.post("/api/simulate/all", json=BASE).json()["results"]
        for pref, val in results.items():
            if val is None:
                continue
            for field in ("down_payment", "loan_principal", "loan_duration_months", "plan"):
                assert field in val, f"{pref}: missing field {field!r}"

    def test_decimal_fields_are_strings(self):
        results = client.post("/api/simulate/all", json=BASE).json()["results"]
        for pref, val in results.items():
            if val is None:
                continue
            assert isinstance(val["down_payment"], str), f"{pref}: down_payment not a string"
            assert isinstance(val["plan"]["monthly_installment"], str), (
                f"{pref}: plan.monthly_installment not a string"
            )

    def test_optimization_preference_field_ignored(self):
        """Passing optimization_preference does not limit results to that preference."""
        results = client.post(
            "/api/simulate/all", json={**BASE, "optimization_preference": "balanced"}
        ).json()["results"]
        assert set(results.keys()) == ALL_PREFS

    def test_each_result_carries_correct_preference_label(self):
        results = client.post("/api/simulate/all", json=BASE).json()["results"]
        for pref, val in results.items():
            if val is None:
                continue
            assert val["optimization_preference"] == pref

    def test_missing_mandatory_field_returns_422(self):
        payload = {"property_price": "300000", "monthly_net_income": "4000"}
        assert client.post("/api/simulate/all", json=payload).status_code == 422

    def test_infeasible_base_inputs_return_422(self):
        assert client.post("/api/simulate/all", json=INFEASIBLE_PAYLOAD).status_code == 422

    def test_country_propagated_to_all_results(self):
        results = client.post("/api/simulate/all", json={**BASE, "country": "FR"}).json()["results"]
        for pref, val in results.items():
            if val is None:
                continue
            assert val["country"] == "FR", f"{pref}: expected country FR"

    def test_partial_infeasibility_returns_null_for_failing_preference(self):
        """If optimize raises for one preference, that slot is null; others succeed."""
        from starlette.requests import Request as StarletteRequest

        from api.models import SimulateRequest
        from api.routes.simulate import run_simulate_all

        req = SimulateRequest(**BASE)
        fake_request = StarletteRequest({
            "type": "http", "method": "POST", "path": "/api/simulate/all",
            "headers": [], "client": ("testclient", 12345),
        })

        # The @limiter.limit decorator wraps run_simulate_all in a slowapi
        # function whose own __globals__ point at slowapi's module, not this
        # route module's. functools.wraps preserves __wrapped__, so unwrap
        # one level to reach the real function's globals dict.
        fn_globals = run_simulate_all.__wrapped__.__globals__
        original = fn_globals["optimize"]
        called_with: list[str] = []

        def mock_optimize(params):
            called_with.append(params.optimization_preference)
            if params.optimization_preference == "minimize_down_payment":
                raise ValueError("mocked: forced infeasibility")
            return original(params)

        fn_globals["optimize"] = mock_optimize
        try:
            # Call the function directly (same thread) to avoid Python 3.11's
            # LOAD_GLOBAL_MODULE bytecode cache, which ignores __globals__ mutations
            # when the route executes in FastAPI's thread-pool executor.
            response = run_simulate_all(request=fake_request, req=req, user_id=None)
        finally:
            fn_globals["optimize"] = original

        assert called_with, "mock was never invoked — route not using expected globals"
        assert response["results"]["minimize_down_payment"] is None
        for pref in ALL_PREFS - {"minimize_down_payment"}:
            assert isinstance(response["results"][pref], dict), f"{pref}: expected non-null result"


# ---------------------------------------------------------------------------
# POST /api/simulate/heatmap
# ---------------------------------------------------------------------------

class TestSimulateHeatmap:
    def test_returns_200_with_cells(self):
        resp = client.post("/api/simulate/heatmap", json=BASE)
        assert resp.status_code == 200
        body = resp.json()
        assert "cells" in body
        assert isinstance(body["cells"], list)
        assert len(body["cells"]) > 0
        cell = body["cells"][0]
        assert {"down_payment", "duration_months", "total_cost", "monthly_installment"} <= set(cell)

    def test_infeasible_inputs_return_422(self):
        assert client.post("/api/simulate/heatmap", json=INFEASIBLE_PAYLOAD).status_code == 422

    def test_resolves_optional_user_for_rate_limit_bucket(self, repo):
        """Authenticated callers go through optional_user so limiter keys on user:<id>."""
        resp = client.post("/api/simulate/heatmap", json=BASE, headers={"Authorization": BEARER})
        assert resp.status_code == 200
        repo.list_signing_keys.assert_called_once()

    def test_auth_backend_error_returns_503(self, repo):
        repo.list_signing_keys.side_effect = Exception("database unreachable")
        resp = client.post(
            "/api/simulate/heatmap",
            json=BASE,
            headers={"Authorization": BEARER},
        )
        assert resp.status_code == 503
