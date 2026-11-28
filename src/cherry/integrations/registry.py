import json
import os
from pathlib import Path
from typing import Protocol

import keyring
from keyring.errors import PasswordDeleteError

from cherry.integrations.models import McpServerConfig

MCP_KEYRING_SERVICE = "CHERRY MCP Servers"


class McpSecretStore(Protocol):
    def set(self, server_id: str, secret: str) -> None: ...

    def get(self, server_id: str) -> str | None: ...

    def delete(self, server_id: str) -> None: ...


class McpCredentialStore:
    def set(self, server_id: str, secret: str) -> None:
        keyring.set_password(MCP_KEYRING_SERVICE, server_id, secret)

    def get(self, server_id: str) -> str | None:
        return keyring.get_password(MCP_KEYRING_SERVICE, server_id)

    def delete(self, server_id: str) -> None:
        try:
            keyring.delete_password(MCP_KEYRING_SERVICE, server_id)
        except PasswordDeleteError:
            pass


def default_registry_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base_directory = Path(local_app_data) if local_app_data else Path.home() / ".cherry"
    return base_directory / "CHERRY" / "mcp_servers.json"


class McpRegistry:
    def __init__(
        self,
        path: Path | None = None,
        secret_store: McpSecretStore | None = None,
    ) -> None:
        self.path = path or default_registry_path()
        self.secret_store = secret_store or McpCredentialStore()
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

    def get_resolved(self, server_id: str) -> McpServerConfig | None:
        server = self.get(server_id)
        return self._with_credentials(server) if server else None

    def upsert(self, server: McpServerConfig, bearer_token: str | None = None) -> None:
        self._servers[server.id] = server
        if bearer_token:
            self.secret_store.set(server.id, bearer_token)
        self.save()

    def remove(self, server_id: str) -> None:
        if server_id in self._servers:
            del self._servers[server_id]
            self.secret_store.delete(server_id)
            self.save()

    def set_enabled(self, server_id: str, enabled: bool) -> None:
        current = self._servers[server_id]
        self._servers[server_id] = current.model_copy(update={"enabled": enabled})
        self.save()

    def matching_servers(self, executable_name: str) -> list[McpServerConfig]:
        normalized_name = executable_name.casefold()
        return [
            self._with_credentials(server)
            for server in self.list_servers()
            if server.enabled
            and (
                not server.app_matchers
                or any(matcher.casefold() == normalized_name for matcher in server.app_matchers)
            )
        ]

    def _with_credentials(self, server: McpServerConfig) -> McpServerConfig:
        token = self.secret_store.get(server.id)
        if not token or "Authorization" in server.headers:
            return server
        return server.model_copy(
            update={"headers": {**server.headers, "Authorization": f"Bearer {token}"}}
        )

