import subprocess
import sys
from pathlib import Path

SCRIPT = """
import asyncio, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"

class Blocked:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "cryptography":
            raise ImportError("An Application Control policy has blocked this file.")

sys.meta_path.insert(0, Blocked())

import cherry.app
from cherry.integrations.client import probe_server_safely
from cherry.integrations.models import McpServerConfig, McpTransport

config = McpServerConfig(id="x", name="x", transport=McpTransport.STDIO, command="python")
result = asyncio.run(probe_server_safely(config))
assert not result.connected
print(result.error)
"""


def test_cherry_starts_when_windows_blocks_a_connector_component() -> None:
    source = Path(__file__).parents[1] / "src"

    finished = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
        env={**__import__("os").environ, "PYTHONPATH": str(source)},
    )

    assert finished.returncode == 0, finished.stderr
    assert "MCP connectors are unavailable" in finished.stdout
    assert "Application Control" in finished.stdout
