"""Contract tests keeping web/lib/api.ts TypeScript interfaces aligned with FastAPI OpenAPI.

Compares field names, nullability, and the basic types (string, number, boolean).
Nested objects and lists are compared through their own entry in the map.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app
from credit_simulator import fetcher

REPO_ROOT = Path(__file__).resolve().parents[2]
API_TS_PATH = REPO_ROOT / "web" / "lib" / "api.ts"
FIXTURES_TS_PATH = REPO_ROOT / "web" / "e2e" / "fixtures.ts"
CONSTANTS_TS_PATH = REPO_ROOT / "web" / "lib" / "constants.ts"
RATE_ALERTS_TS_PATH = REPO_ROOT / "supabase" / "functions" / "rate-alerts" / "index.ts"

client = TestClient(app)

# Mapping from OpenAPI component schema name -> TypeScript interface name in web/lib/api.ts
SCHEMA_TO_TS_INTERFACE = {
    "LoanPlanResponse": "LoanPlan",
    "OptimizedResultResponse": "OptimizedResult",
    "AmortizationRowResponse": "AmortizationRow",
    "SimulateResponse": "SimulateResponse",
    "SweetSpotAnalysisResponse": "SweetSpotAnalysis",
    "SweetSpotMilestoneResponse": "SweetSpotMilestone",
    "TierEconomicsResponse": "TierEconomics",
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
    "SimulationSummaryResponse": "SavedSimulation",
}

# Response models with no TypeScript interface of their own, and why.
UNMAPPED_SCHEMAS = {
    "SimulationDetailResponse": "inline type of getSimulation, checked separately below",
    "SharedSimulationResponse": "inline type of getSharedSimulation, checked separately below",
    "ShareTokenResponse": "generateShareToken only reads share_token",
    "RefreshRateResponse": "inline type of refreshRate",
    "HealthResponse": "for uptime monitors, not called by the website",
    "AlertListResponse": "inline type of listAlerts, a list of the mapped RateAlert",
}

TS_BASIC_TYPES = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean"}


def _parse_ts_interface_fields(source: str, name: str) -> dict[str, tuple[bool, str]]:
    """Extract {property: (is_optional, type)} from `export interface <name> [extends ...] { ... }`."""
    pattern = re.compile(
        rf"export\s+interface\s+{re.escape(name)}(?:\s+extends\s+([A-Za-z0-9_,\s]+))?\s*\{{(.*?)\n\}}",
        re.DOTALL,
    )
    match = pattern.search(source)
    assert match is not None, f"TypeScript interface {name!r} not found in web/lib/api.ts"

    fields: dict[str, tuple[bool, str]] = {}
    extends_clause = match.group(1)
    if extends_clause:
        for parent in (p.strip() for p in extends_clause.split(",") if p.strip()):
            fields |= _parse_ts_interface_fields(source, parent)

    body = match.group(2)
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        prop = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(\??)\s*:\s*(.+?);?\s*(?://.*)?$", stripped)
        if prop:
            fields[prop.group(1)] = (bool(prop.group(2)), prop.group(3))
    return fields


def _type_mismatch(api_prop: dict, ts_optional: bool, ts_type: str) -> str | None:
    """Describe how a TypeScript property disagrees with its OpenAPI one, or return None."""
    variants = api_prop.get("anyOf", [api_prop])
    api_nullable = any(v.get("type") == "null" for v in variants)
    ts_nullable = ts_optional or re.search(r"\|\s*null$", ts_type) is not None
    if api_nullable != ts_nullable:
        return f"nullable in API={api_nullable}, in TS={ts_nullable}"

    api_type = next((v.get("type") for v in variants if v.get("type") != "null"), None)
    expected = TS_BASIC_TYPES.get(api_type)
    if expected is None:
        return None
    ts_base = re.sub(r"\s*\|\s*null$", "", ts_type)
    is_string_union = expected == "string" and ts_base.startswith("'")
    if ts_base != expected and not is_string_union:
        return f"type in API={api_type}, in TS={ts_base}"
    return None


class TestTypeScriptOpenApiContract:
    def test_every_mapped_ts_interface_matches_openapi_schema_fields(self):
        schema = client.get("/api/openapi.json").json()
        components = schema["components"]["schemas"]
        ts_source = API_TS_PATH.read_text(encoding="utf-8")

        for schema_name, ts_name in SCHEMA_TO_TS_INTERFACE.items():
            assert schema_name in components, f"OpenAPI schema {schema_name!r} missing"
            api_fields = set(components[schema_name]["properties"].keys())
            ts_props = _parse_ts_interface_fields(ts_source, ts_name)
            ts_fields = set(ts_props)
            assert ts_fields == api_fields, (
                f"Drift between OpenAPI {schema_name} and web/lib/api.ts {ts_name}: "
                f"missing in TS={api_fields - ts_fields}, extra in TS={ts_fields - api_fields}"
            )
            for field, (optional, ts_type) in ts_props.items():
                api_prop = components[schema_name]["properties"][field]
                mismatch = _type_mismatch(api_prop, optional, ts_type)
                assert mismatch is None, f"{ts_name}.{field}: {mismatch}"

    def test_every_response_model_is_mapped_or_excluded(self):
        """A new response model must be compared with TypeScript, or excluded with a reason."""
        components = client.get("/api/openapi.json").json()["components"]["schemas"]
        response_models = {name for name in components if name.endswith("Response")}
        assert response_models == set(SCHEMA_TO_TS_INTERFACE) | set(UNMAPPED_SCHEMAS)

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

    def test_live_rate_sources_match_python(self):
        """The web app and the alerts function keep their own copy of the live sources."""
        web = re.search(
            r"LIVE_RATE_COUNTRIES[^=]*= \[(.*?)\]", CONSTANTS_TS_PATH.read_text(encoding="utf-8")
        )
        assert set(re.findall(r"'([A-Z]{2})'", web.group(1))) == fetcher.LIVE_RATE_COUNTRIES

        edge = RATE_ALERTS_TS_PATH.read_text(encoding="utf-8")
        ecb = re.search(r"ECB_COUNTRIES = new Set\(\[(.*?)\]\)", edge)
        assert set(re.findall(r"'([A-Z]{2})'", ecb.group(1))) == fetcher._ECB_COUNTRIES
        assert fetcher._ECB_URL.split("M.{cc}")[0] in edge
