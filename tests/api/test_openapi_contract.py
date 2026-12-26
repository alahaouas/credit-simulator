"""OpenAPI contract tests ensuring response_model schemas stay declared and consistent."""
from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


class TestOpenApiResponseSchemas:
    def test_openapi_declares_explicit_response_models(self):
        schema = client.get("/api/openapi.json").json()
        components = schema["components"]["schemas"]
        expected_models = {
            "SimulateResponse",
            "SimulateAllResponse",
            "HeatmapResponse",
            "ShareTokenResponse",
            "SharedSimulationResponse",
            "AlertResponse",
            "AlertListResponse",
            "ApiKeySummaryResponse",
            "CreatedApiKeyResponse",
            "CountryProfileResponse",
            "ProfilesListResponse",
            "RefreshRateResponse",
        }
        assert expected_models <= set(components.keys())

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
