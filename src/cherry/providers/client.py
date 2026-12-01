import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx2

from cherry.core.tools import ModelTurn, ToolCall, ToolCallResult, ToolDefinition
from cherry.providers.models import ModelProviderConfig, ProviderKind

FALLBACK_MODELS = {"claude-opus-5-5"}
History = Sequence[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class ProviderProbeResult:
    provider_id: str
    connected: bool
    detail: str


def _history_messages(history: History) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for user_text, assistant_text in history:
        messages.append({"role": "user", "content": user_text})
        messages.append({"role": "assistant", "content": assistant_text})
    return messages


def _openai_content(text: str, screen_image: str | None) -> str | list[dict[str, Any]]:
    if not screen_image:
        return text
    return [
        {"type": "input_text", "text": text},
        {"type": "input_image", "image_url": screen_image, "detail": "high"},
    ]


def _anthropic_content(text: str, screen_image: str | None) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    if screen_image:
        header, encoded_image = screen_image.split(",", 1)
        media_type = header.removeprefix("data:").split(";")[0]
        content.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": encoded_image},
            }
        )
    if text:
        content.append({"type": "text", "text": text})
    return content


def _ollama_message(text: str, screen_image: str | None) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "user", "content": text}
    if screen_image:
        message["images"] = [screen_image.split(",", 1)[1]]
    return message


def _openai_tools(tools: Sequence[ToolDefinition]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
        }
        for tool in tools
    ]


def _anthropic_tools(tools: Sequence[ToolDefinition]) -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema,
        }
        for tool in tools
    ]


def _ollama_tools(tools: Sequence[ToolDefinition]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }
        for tool in tools
    ]


class HttpModelSession:
    def __init__(
        self,
        config: ModelProviderConfig,
        api_key: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.api_key = api_key
        self.transport = transport
        self.system_prompt = ""

    async def _post(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        async with httpx2.AsyncClient(
            transport=self.transport,
            timeout=180,
            headers=headers,
        ) as client:
            response = await client.post(url, json=payload)
            try:
                response.raise_for_status()
            except httpx2.HTTPStatusError as error:
                detail = response.text[:1000]
                raise RuntimeError(
                    f"Model provider returned HTTP {response.status_code}: {detail}"
                ) from error
            return response.json()


class OpenAIModelSession(HttpModelSession):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.input_items: list[dict[str, Any]] = []

    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
        history: History = (),
        references: Sequence[str] = (),
    ) -> ModelTurn:
        if not self.api_key:
            raise ValueError("OpenAI API key is missing")
        self.system_prompt = system_prompt
        self.input_items = [
            *_history_messages(history),
            {"role": "user", "content": _openai_content(user_prompt, screen_image)},
        ]
        self.input_items.extend(
            {"role": "user", "content": _openai_content("Attached picture:", image)}
            for image in references
        )
        return await self._next(tools)

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
        follow_up: str = "",
        screen_image: str | None = None,
        references: Sequence[str] = (),
    ) -> ModelTurn:
        self.input_items.extend(
            {
                "type": "function_call_output",
                "call_id": result.call_id,
                "output": result.output,
            }
            for result in results
        )
        if follow_up or screen_image:
            self.input_items.append(
                {"role": "user", "content": _openai_content(follow_up, screen_image)}
            )
        for image in references:
            self.input_items.append(
                {"role": "user", "content": _openai_content("Other window:", image)}
            )
        return await self._next(tools)

    async def _next(self, tools: Sequence[ToolDefinition]) -> ModelTurn:
        base_url = (self.config.base_url or "https://api.openai.com/v1").rstrip("/")
        payload = {
            "model": self.config.model,
            "instructions": self.system_prompt,
            "input": self.input_items,
            "tools": _openai_tools(tools),
            "parallel_tool_calls": False,
            "store": False,
        }
        data = await self._post(
            f"{base_url}/responses",
            payload,
            {"Authorization": f"Bearer {self.api_key}"},
        )
        output_items = data.get("output", [])
        self.input_items.extend(output_items)
        tool_calls = []
        text_parts = []
        for item in output_items:
            if item.get("type") == "function_call":
                arguments = item.get("arguments", {})
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                tool_calls.append(
                    ToolCall(
                        id=item["call_id"],
                        name=item["name"],
                        arguments=arguments,
                    )
                )
            if item.get("type") == "message":
                for content in item.get("content", []):
                    if content.get("type") == "output_text":
                        text_parts.append(content.get("text", ""))
        return ModelTurn(text="\n".join(text_parts), tool_calls=tuple(tool_calls))


class AnthropicModelSession(HttpModelSession):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.messages: list[dict[str, Any]] = []

    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
        history: History = (),
        references: Sequence[str] = (),
    ) -> ModelTurn:
        if not self.api_key:
            raise ValueError("Anthropic API key is missing")
        self.system_prompt = system_prompt
        self.messages = [
            *_history_messages(history),
            {"role": "user", "content": _anthropic_content(user_prompt, screen_image)},
        ]
        for image in references:
            self.messages[-1]["content"].extend(
                _anthropic_content("Attached picture:", image)
            )
        return await self._next(tools)

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
        follow_up: str = "",
        screen_image: str | None = None,
        references: Sequence[str] = (),
    ) -> ModelTurn:
        content: list[dict[str, Any]] = [
            {
                "type": "tool_result",
                "tool_use_id": result.call_id,
                "content": result.output,
                "is_error": result.is_error,
            }
            for result in results
        ]
        # Tool results must come first; the fresh observation follows them.
        content.extend(_anthropic_content(follow_up, screen_image))
        for image in references:
            content.extend(_anthropic_content("Other window:", image))
        self.messages.append({"role": "user", "content": content})
        return await self._next(tools)

    async def _next(self, tools: Sequence[ToolDefinition]) -> ModelTurn:
        base_url = (self.config.base_url or "https://api.anthropic.com").rstrip("/")
        payload: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": 8000,
            "system": self.system_prompt,
            "messages": self.messages,
            "tools": _anthropic_tools(tools),
            # Each step resends the screenshots so far, so cache the shared prefix.
            "cache_control": {"type": "ephemeral"},
        }
        headers = {
            "x-api-key": self.api_key or "",
            "anthropic-version": "2023-06-01",
        }
        first_party = urlparse(base_url).hostname == "api.anthropic.com"
        if first_party and self.config.model in FALLBACK_MODELS:
            payload["fallbacks"] = "default"
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
        data = await self._post(f"{base_url}/v1/messages", payload, headers)
        stop_reason = data.get("stop_reason")
        if stop_reason == "refusal":
            raise RuntimeError("The model declined this request.")
        if stop_reason == "max_tokens":
            raise RuntimeError("The model's reply was cut off before it finished.")
        content = data.get("content", [])
        self.messages.append({"role": "assistant", "content": content})
        text = "\n".join(
            block.get("text", "") for block in content if block.get("type") == "text"
        )
        tool_calls = tuple(
            ToolCall(
                id=block["id"],
                name=block["name"],
                arguments=block.get("input", {}),
            )
            for block in content
            if block.get("type") == "tool_use"
        )
        return ModelTurn(text=text, tool_calls=tool_calls)


class OllamaModelSession(HttpModelSession):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.messages: list[dict[str, Any]] = []
        self.turn_number = 0

    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
        history: History = (),
        references: Sequence[str] = (),
    ) -> ModelTurn:
        self.system_prompt = system_prompt
        self.messages = [
            {"role": "system", "content": system_prompt},
            *_history_messages(history),
            _ollama_message(user_prompt, screen_image),
        ]
        self.messages.extend(
            _ollama_message("Attached picture:", image) for image in references
        )
        return await self._next(tools)

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
        follow_up: str = "",
        screen_image: str | None = None,
        references: Sequence[str] = (),
    ) -> ModelTurn:
        self.messages.extend(
            {
                "role": "tool",
                "tool_name": result.name,
                "content": result.output,
            }
            for result in results
        )
        if follow_up or screen_image:
            self.messages.append(_ollama_message(follow_up, screen_image))
        for image in references:
            self.messages.append(_ollama_message("Other window:", image))
        return await self._next(tools)

    async def _next(self, tools: Sequence[ToolDefinition]) -> ModelTurn:
        self.turn_number += 1
        base_url = (self.config.base_url or "http://127.0.0.1:11434").rstrip("/")
        data = await self._post(
            f"{base_url}/api/chat",
            {
                "model": self.config.model,
                "messages": self.messages,
                "tools": _ollama_tools(tools),
                "stream": False,
            },
        )
        message = data.get("message", {})
        self.messages.append(message)
        tool_calls = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function", {})
            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            tool_calls.append(
                ToolCall(
                    id=f"ollama_{self.turn_number}_{index}",
                    name=function.get("name", ""),
                    arguments=arguments,
                )
            )
        return ModelTurn(
            text=message.get("content", ""),
            tool_calls=tuple(tool_calls),
        )


def create_model_session(
    config: ModelProviderConfig,
    api_key: str | None,
) -> HttpModelSession:
    session_types = {
        ProviderKind.OPENAI: OpenAIModelSession,
        ProviderKind.ANTHROPIC: AnthropicModelSession,
        ProviderKind.OLLAMA: OllamaModelSession,
    }
    return session_types[config.kind](config, api_key)


async def probe_provider(
    config: ModelProviderConfig,
    api_key: str | None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> ProviderProbeResult:
    base_url = (config.base_url or "").rstrip("/")
    headers: dict[str, str] = {}
    if config.kind is ProviderKind.OPENAI:
        if not api_key:
            return ProviderProbeResult(config.id, False, "API key is missing")
        url = f"{base_url}/models"
        headers["Authorization"] = f"Bearer {api_key}"
    elif config.kind is ProviderKind.ANTHROPIC:
        if not api_key:
            return ProviderProbeResult(config.id, False, "API key is missing")
        url = f"{base_url}/v1/models"
        headers.update(
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        )
    else:
        url = f"{base_url}/api/tags"

    try:
        async with httpx2.AsyncClient(
            timeout=15,
            transport=transport,
            headers=headers,
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()
    except Exception as error:
        return ProviderProbeResult(
            config.id,
            False,
            str(error) or type(error).__name__,
        )

    if config.kind is ProviderKind.OLLAMA:
        model_names = [model.get("name", "") for model in data.get("models", [])]
        if config.model not in model_names:
            available = ", ".join(model_names[:5]) or "none installed"
            return ProviderProbeResult(
                config.id,
                False,
                f"Connected, but {config.model!r} is unavailable. Installed: {available}",
            )
        return ProviderProbeResult(config.id, True, f"Local model {config.model} is ready")
    return ProviderProbeResult(config.id, True, "API credentials accepted")
