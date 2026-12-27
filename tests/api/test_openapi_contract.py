"""OpenAPI contract tests ensuring response_model schemas stay declared and consistent."""
from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


# Every route that returns a body, and the model it publishes.
EXPECTED_MODELS = {
    "GET /api/alerts": "AlertListResponse",
    "POST /api/alerts": "AlertResponse",
    "GET /api/health": "HealthResponse",
    "GET /api/health/database": "HealthResponse",
    "GET /api/keys": "ApiKeySummaryResponse",
    "POST /api/keys": "CreatedApiKeyResponse",
    "GET /api/preferences": "UserPreferencesResponse",
    "PUT /api/preferences": "UserPreferencesResponse",
    "GET /api/profiles": "ProfilesListResponse",
    "GET /api/profiles/{country}": "CountryProfileResponse",
    "POST /api/profiles/{country}/refresh": "RefreshRateResponse",
    "GET /api/share/{token}": "SharedSimulationResponse",
    "POST /api/simulate": "SimulateResponse",
    "POST /api/simulate/all": "SimulateAllResponse",
    "POST /api/simulate/heatmap": "HeatmapResponse",
    "GET /api/simulations": "SimulationListResponse",
    "GET /api/simulations/stats": "SimulationStatsResponse",
    "GET /api/simulations/{sim_id}": "SimulationDetailResponse",
    "PATCH /api/simulations/{sim_id}": "SimulationDetailResponse",
    "POST /api/simulations/{sim_id}/share": "ShareTokenResponse",
}


def _published_models(schema: dict) -> dict[str, str | None]:
    """Map each route with a 2xx JSON body to its model name, or None if undeclared."""
    published = {}
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            for status, response in operation["responses"].items():
                if not status.startswith("2") or "content" not in response:
                    continue
                body = response["content"]["application/json"]["schema"]
                ref = body.get("$ref") or body.get("items", {}).get("$ref")
                published[f"{method.upper()} {path}"] = ref.rsplit("/", 1)[-1] if ref else None
    return published


class TestOpenApiResponseSchemas:
    def test_every_route_publishes_its_response_model(self):
        """Also fails for a new route that has no model, or is missing from the list above."""
        schema = client.get("/api/openapi.json").json()
        assert _published_models(schema) == EXPECTED_MODELS

    def test_shared_simulation_response_exposes_flat_result_contract(self):
        """Regression guard: GET /api/share/{token} returns id, created_at, name, result."""
        schema = client.get("/api/openapi.json").json()
        props = schema["components"]["schemas"]["SharedSimulationResponse"]["properties"]
        assert set(props.keys()) == {"id", "created_at", "name", "result"}
        assert "share_token_expires_at" not in props

    def test_api_key_summary_never_exposes_secret_or_hash(self):
        schema = client.get("/api/openapi.json").json()
        props = schema["components"]["schemas"]["ApiKeySummaryResponse"]["properties"]
        assert "key" not in props
        assert "key_hash" not in props
