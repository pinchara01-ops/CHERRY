import json
import os
from pathlib import Path

from cherry.integrations.models import McpServerConfig


def default_registry_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base_directory = Path(local_app_data) if local_app_data else Path.home() / ".cherry"
    return base_directory / "CHERRY" / "mcp_servers.json"


class McpRegistry:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_registry_path()
        self._servers: dict[str, McpServerConfig] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._servers = {}
            return

        payload = json.loads(self.path.read_text(encoding="utf-8"))
        servers = [McpServerConfig.model_validate(item) for item in payload.get("servers", [])]
        self._servers = {server.id: server for server in servers}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "servers": [
                server.model_dump(mode="json")
                for server in sorted(self._servers.values(), key=lambda item: item.name.lower())
            ],
        }
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary_path.replace(self.path)

    def list_servers(self) -> list[McpServerConfig]:
        return sorted(self._servers.values(), key=lambda item: item.name.lower())

    def get(self, server_id: str) -> McpServerConfig | None:
        return self._servers.get(server_id)

    def upsert(self, server: McpServerConfig) -> None:
        self._servers[server.id] = server
        self.save()

    def remove(self, server_id: str) -> None:
        if server_id in self._servers:
            del self._servers[server_id]
            self.save()

    def set_enabled(self, server_id: str, enabled: bool) -> None:
        current = self._servers[server_id]
        self._servers[server_id] = current.model_copy(update={"enabled": enabled})
        self.save()

    def matching_servers(self, executable_name: str) -> list[McpServerConfig]:
        normalized_name = executable_name.casefold()
        return [
            server
            for server in self.list_servers()
            if server.enabled
            and (
                not server.app_matchers
                or any(matcher.casefold() == normalized_name for matcher in server.app_matchers)
            )
        ]

