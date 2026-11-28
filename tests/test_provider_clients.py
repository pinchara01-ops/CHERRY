import asyncio
import json

import httpx2

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolCallResult, ToolDefinition
from cherry.providers.client import OllamaModelSession, OpenAIModelSession, probe_provider
from cherry.providers.models import ModelProviderConfig, ProviderKind


def _tool() -> ToolDefinition:
    return ToolDefinition(
        name="get_value",
        description="Get a value",
        input_schema={
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
        risk=ToolRisk.READ,
        source="test",
    )


def test_openai_responses_tool_loop_preserves_output_items() -> None:
    requests = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            return httpx2.Response(
                200,
                json={
                    "output": [
                        {
                            "type": "function_call",
                            "id": "fc_1",
                            "call_id": "call_1",
                            "name": "get_value",
                            "arguments": "{\"key\":\"demo\"}",
                        }
                    ]
                },
            )
        return httpx2.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Value received."}],
                    }
                ]
            },
        )

    config = ModelProviderConfig(
        id="openai",
        name="OpenAI",
        kind=ProviderKind.OPENAI,
        model="test-model",
        base_url="https://example.test/v1",
    )
    session = OpenAIModelSession(
        config,
        "test-key",
        transport=httpx2.MockTransport(handler),
    )

    first = asyncio.run(
        session.start(
            "system",
            "user",
            [_tool()],
            "data:image/png;base64,dGVzdA==",
        )
    )
    second = asyncio.run(
        session.continue_with_results(
            [ToolCallResult("call_1", "get_value", "42")], [_tool()]
        )
    )

    assert first.tool_calls[0].arguments == {"key": "demo"}
    assert second.text == "Value received."
    assert requests[0]["input"][0]["content"][1]["type"] == "input_image"
    assert any(item.get("type") == "function_call_output" for item in requests[1]["input"])


def test_ollama_tool_loop_uses_local_chat_format() -> None:
    requests = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            return httpx2.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "get_value",
                                    "arguments": {"key": "demo"},
                                }
                            }
                        ],
                    }
                },
            )
        return httpx2.Response(
            200,
            json={"message": {"role": "assistant", "content": "Value received."}},
        )

    config = ModelProviderConfig(
        id="ollama",
        name="Ollama",
        kind=ProviderKind.OLLAMA,
        model="test-model",
        base_url="http://ollama.test",
    )
    session = OllamaModelSession(
        config,
        None,
        transport=httpx2.MockTransport(handler),
    )

    first = asyncio.run(session.start("system", "user", [_tool()]))
    second = asyncio.run(
        session.continue_with_results(
            [ToolCallResult(first.tool_calls[0].id, "get_value", "42")], [_tool()]
        )
    )

    assert first.tool_calls[0].name == "get_value"
    assert second.text == "Value received."
    assert requests[1]["messages"][-1]["role"] == "tool"


def test_probe_ollama_checks_configured_model() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/api/tags"
        return httpx2.Response(200, json={"models": [{"name": "qwen3"}]})

    config = ModelProviderConfig(
        id="ollama",
        name="Ollama",
        kind=ProviderKind.OLLAMA,
        model="qwen3",
        base_url="http://ollama.test",
    )
    result = asyncio.run(
        probe_provider(config, None, transport=httpx2.MockTransport(handler))
    )

    assert result.connected
    assert "ready" in result.detail
