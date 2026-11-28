from enum import StrEnum
from urllib.parse import urlparse

from pydantic import BaseModel, Field, model_validator


class ProviderKind(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"


class ModelProviderConfig(BaseModel):
    id: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=80)
    kind: ProviderKind
    model: str = Field(min_length=1, max_length=120)
    base_url: str | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_endpoint(self) -> "ModelProviderConfig":
        if self.base_url:
            parsed_url = urlparse(self.base_url)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError("Provider endpoint must use http or https")
        if self.kind is ProviderKind.OLLAMA and not self.base_url:
            raise ValueError("Ollama requires a local endpoint")
        return self
