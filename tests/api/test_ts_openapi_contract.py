"""Contract tests keeping web/lib/api.ts TypeScript interfaces aligned with FastAPI OpenAPI."""
from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
API_TS_PATH = REPO_ROOT / "web" / "lib" / "api.ts"
FIXTURES_TS_PATH = REPO_ROOT / "web" / "e2e" / "fixtures.ts"

client = TestClient(app)

# Mapping from OpenAPI component schema name -> TypeScript interface name in web/lib/api.ts
SCHEMA_TO_TS_INTERFACE = {
    "LoanPlanResponse": "LoanPlan",
    "OptimizedResultResponse": "OptimizedResult",
    "AmortizationRowResponse": "AmortizationRow",
    "SimulateResponse": "SimulateResponse",
    "SimulateAllResponse": "SimulateAllResponse",
    "HeatmapCellResponse": "HeatmapCell",
    "HeatmapResponse": "HeatmapResponse",
    "SimulationStatsResponse": "SimulationStats",
    "UserPreferencesResponse": "UserPreferences",
    "LtvRateTierResponse": "LtvRateTier",
    "CountryProfileResponse": "CountryProfile",
    "ProfilesListResponse": "ProfilesResponse",
    "AlertResponse": "RateAlert",
    "ApiKeySummaryResponse": "ApiKey",
    "CreatedApiKeyResponse": "CreatedApiKey",
    "SimulationListResponse": "SimulationsPage",
}


def _parse_ts_interface_fields(source: str, name: str) -> set[str]:
    """Extract top-level property names from `export interface <name> [extends ...] { ... }`."""
    pattern = re.compile(
        rf"export\s+interface\s+{re.escape(name)}(?:\s+extends\s+([A-Za-z0-9_,\s]+))?\s*\{{(.*?)\n\}}",
        re.DOTALL,
    )
    match = pattern.search(source)
    assert match is not None, f"TypeScript interface {name!r} not found in web/lib/api.ts"

    fields: set[str] = set()
    extends_clause = match.group(1)
    if extends_clause:
        for parent in (p.strip() for p in extends_clause.split(",") if p.strip()):
            fields |= _parse_ts_interface_fields(source, parent)

    body = match.group(2)
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        prop = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\??\s*:", stripped)
        if prop:
            fields.add(prop.group(1))
    return fields


class TestTypeScriptOpenApiContract:
    def test_every_mapped_ts_interface_matches_openapi_schema_fields(self):
        schema = client.get("/api/openapi.json").json()
        components = schema["components"]["schemas"]
        ts_source = API_TS_PATH.read_text(encoding="utf-8")

        for schema_name, ts_name in SCHEMA_TO_TS_INTERFACE.items():
            assert schema_name in components, f"OpenAPI schema {schema_name!r} missing"
            api_fields = set(components[schema_name]["properties"].keys())
            ts_fields = _parse_ts_interface_fields(ts_source, ts_name)
            assert ts_fields == api_fields, (
                f"Drift between OpenAPI {schema_name} and web/lib/api.ts {ts_name}: "
                f"missing in TS={api_fields - ts_fields}, extra in TS={ts_fields - api_fields}"
            )

    def test_get_simulation_and_shared_simulation_expect_flat_optimized_result(self):
        """Regression guard against the /share and /history crash (result: OptimizedResult)."""
        ts_source = API_TS_PATH.read_text(encoding="utf-8")
        for fn_name in ("getSimulation", "getSharedSimulation"):
            fn_match = re.search(
                rf"export\s+function\s+{fn_name}\b.*?\)\s*:\s*Promise<\{{(.*?)\}}>",
                ts_source,
                re.DOTALL,
            )
            assert fn_match is not None, f"Inline return type not found for {fn_name}"
            ret_body = fn_match.group(1)
            assert re.search(r"\bresult\s*:\s*OptimizedResult\b", ret_body), (
                f"{fn_name} must type result as OptimizedResult (not SimulateResponse)"
            )

    def test_e2e_mock_shared_response_keeps_flat_result_contract(self):
        fixtures = FIXTURES_TS_PATH.read_text(encoding="utf-8")
        m = re.search(
            r"export\s+const\s+MOCK_SHARED_RESPONSE\s*=\s*\{(.*?)\n\}",
            fixtures,
            re.DOTALL,
        )
        assert m is not None, "MOCK_SHARED_RESPONSE not found in web/e2e/fixtures.ts"
        assert re.search(r"\bresult\s*:\s*MOCK_RESULT\b", m.group(1)), (
            "MOCK_SHARED_RESPONSE must assign `result: MOCK_RESULT` directly"
        )
