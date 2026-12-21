from pathlib import Path
import re


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
ANDROID_GATEWAY = (
    REPOSITORY_ROOT
    / "android"
    / "rootpulse-integration"
    / "src"
    / "main"
    / "java"
    / "com"
    / "rootpulse"
    / "integration"
    / "RootPulseGatewayClient.java"
)
BACKEND_API = REPOSITORY_ROOT / "backend" / "chirps" / "api.py"


def _android_gateway_routes(client_source: str) -> set[str]:
    routes = {
        first or second
        for first, second in re.findall(
            r'(?:post\("([^"]+)"|execute\("GET", "([^"]+)")',
            client_source,
        )
    }
    dynamic_saved_assessment = (
        'post("farms/" + farmId + "/plots/" + plotId' in client_source
        and '"/assessments/evaluate", request)' in client_source
    )
    if dynamic_saved_assessment:
        routes.discard("farms/")
        routes.add("farms/{farm_id}/plots/{plot_id}/assessments/evaluate")
    dynamic_saved_history = re.search(
        r'execute\("GET",\s*"farms/"\s*\+\s*farmId\s*\+\s*'
        r'"/assessments\?plot_id="\s*\+\s*plotId',
        client_source,
    ) is not None
    if dynamic_saved_history:
        routes.discard("farms/")
        routes.add("farms/{farm_id}/assessments")
    return routes


def test_android_gateway_routes_match_real_rootpulse_api_routes():
    client_source = ANDROID_GATEWAY.read_text(encoding="utf-8")
    backend_source = BACKEND_API.read_text(encoding="utf-8")

    client_routes = _android_gateway_routes(client_source)
    backend_routes = set(re.findall(r'"/v1/([^"]+)"', backend_source))

    assert client_routes, "Android gateway must declare at least one API route."
    assert client_routes <= backend_routes, (
        "Android gateway contains paths not implemented by RootPulse API: "
        + ", ".join(sorted(client_routes - backend_routes))
    )


def test_proposed_janwah_bff_openapi_matches_android_gateway_routes():
    client_source = ANDROID_GATEWAY.read_text(encoding="utf-8")
    contract_source = (
        REPOSITORY_ROOT / "docs" / "GENOUA_BFF_OPENAPI.yaml"
    ).read_text(encoding="utf-8")

    client_routes = _android_gateway_routes(client_source)
    contract_routes = set(re.findall(
        r"^  /api/rootpulse/v1/([^:]+):$",
        contract_source,
        flags=re.MULTILINE,
    ))

    assert contract_source.startswith("openapi: 3.1.0")
    assert "NOT an official" in contract_source
    assert "/api/sync/v1/events:" in contract_source
    sync_path_block = contract_source.split("/api/sync/v1/events:", 1)[1].split(
        "\n  /api/rootpulse/v1/", 1
    )[0]
    assert "DO NOT forward this path to RootPulse." in sync_path_block
    assert "Idempotency-Key" in sync_path_block
    assert "SyncEvent" in sync_path_block
    assert client_routes == contract_routes, (
        "BFF OpenAPI routes must match the Android gateway exactly; "
        f"missing={sorted(client_routes - contract_routes)}, "
        f"extra={sorted(contract_routes - client_routes)}"
    )


def test_gateway_supports_stable_idempotency_keys_for_post_retries():
    client_source = ANDROID_GATEWAY.read_text(encoding="utf-8")
    assert "postIdempotent(" in client_source
    assert 'setRequestProperty("Idempotency-Key"' in client_source
    assert "validateIdempotencyKey" in client_source


def test_android_gateway_does_not_embed_rootpulse_service_secret():
    java_sources = list(
        (REPOSITORY_ROOT / "android" / "rootpulse-integration" / "src" / "main" / "java")
        .rglob("*.java")
    )
    for source_path in java_sources:
        source = source_path.read_text(encoding="utf-8")
        assert not re.search(
            r"(?:String|char\s*\[\])\s+ROOTPULSE_API_TOKEN\s*=",
            source,
        ), f"RootPulse service token must not be defined in Android code: {source_path}"
        assert "BuildConfig.ROOTPULSE_API_TOKEN" not in source, (
            f"RootPulse service token must not be read from APK BuildConfig: {source_path}"
        )
