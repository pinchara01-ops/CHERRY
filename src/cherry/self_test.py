import json
from pathlib import Path


def run_self_test(output_path: Path) -> int:
    checks = {}
    try:
        import httpx2
        import keyring
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.streamable_http import streamable_http_client

        from cherry.desktop.automation import WindowsAutomation
        from cherry.providers.models import ModelProviderConfig, ProviderKind

        del ClientSession, StdioServerParameters, streamable_http_client
        checks["httpx2"] = httpx2.__version__
        checks["keyring_backend"] = type(keyring.get_keyring()).__name__
        checks["cursor_position"] = WindowsAutomation().cursor_position()
        checks["provider_model"] = ModelProviderConfig(
            id="self-test",
            name="Self test",
            kind=ProviderKind.OLLAMA,
            model="test",
            base_url="http://127.0.0.1:11434",
        ).kind.value
        payload = {"ok": True, "checks": checks}
        exit_code = 0
    except Exception as error:
        payload = {
            "ok": False,
            "checks": checks,
            "error": str(error) or type(error).__name__,
            "error_type": type(error).__name__,
        }
        exit_code = 1
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return exit_code
