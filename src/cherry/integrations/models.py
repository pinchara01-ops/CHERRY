from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field, model_validator


class McpTransport(StrEnum):
    STDIO = "stdio"
    STREAMABLE_HTTP = "streamable_http"


class McpServerConfig(BaseModel):
    id: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=80)
    transport: McpTransport
    enabled: bool = True
    trusted: bool = False
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    working_directory: str | None = None
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    secret_env_keys: list[str] = Field(default_factory=list)
    app_matchers: list[str] = Field(default_factory=list)
    enabled_tools: list[str] | None = None

    @model_validator(mode="after")
    def validate_transport_configuration(self) -> "McpServerConfig":
        if self.transport is McpTransport.STDIO:
            if not self.command:
                raise ValueError("Local stdio servers require a command")
            if self.url:
                raise ValueError("Local stdio servers cannot define a remote URL")
        else:
            if not self.url:
                raise ValueError("Remote servers require a URL")
            parsed_url = urlparse(self.url)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError("Remote server URL must use http or https")
            if self.command:
                raise ValueError("Remote servers cannot define a local command")

        if self.working_directory and not Path(self.working_directory).is_absolute():
            raise ValueError("Working directory must be an absolute path")

        return self

