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


def test_android_gateway_routes_match_real_rootpulse_api_routes():
    client_source = ANDROID_GATEWAY.read_text(encoding="utf-8")
    backend_source = BACKEND_API.read_text(encoding="utf-8")

    client_routes = {
        first or second
        for first, second in re.findall(
            r'(?:post\("([^"]+)"|execute\("GET", "([^"]+)")',
            client_source,
        )
    }
    backend_routes = set(re.findall(r'"/v1/([^"]+)"', backend_source))

    assert client_routes, "Android gateway must declare at least one API route."
    assert client_routes <= backend_routes, (
        "Android gateway contains paths not implemented by RootPulse API: "
        + ", ".join(sorted(client_routes - backend_routes))
    )


def test_android_gateway_does_not_embed_rootpulse_service_secret():
    java_sources = list(
        (REPOSITORY_ROOT / "android" / "rootpulse-integration" / "src" / "main" / "java")
        .rglob("*.java")
    )
    for source_path in java_sources:
        source = source_path.read_text(encoding="utf-8")
        assert not re.search(
            r"(?:String|char\\s*\\[\\])\\s+ROOTPULSE_API_TOKEN\\s*=",
            source,
        ), f"RootPulse service token must not be defined in Android code: {source_path}"
        assert "BuildConfig.ROOTPULSE_API_TOKEN" not in source, (
            f"RootPulse service token must not be read from APK BuildConfig: {source_path}"
        )
