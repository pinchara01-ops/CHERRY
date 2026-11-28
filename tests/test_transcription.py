import asyncio
from pathlib import Path

import httpx2

from cherry.providers.models import ModelProviderConfig, ProviderKind
from cherry.providers.transcription import transcribe_audio


def test_openai_transcription_uploads_audio(tmp_path: Path) -> None:
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"RIFF-test-audio")
    captured = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = request.content
        return httpx2.Response(200, json={"text": "open settings"})

    provider = ModelProviderConfig(
        id="openai",
        name="OpenAI",
        kind=ProviderKind.OPENAI,
        model="test-model",
        base_url="https://example.test/v1",
    )
    text = asyncio.run(
        transcribe_audio(
            provider,
            "test-key",
            audio_path,
            transport=httpx2.MockTransport(handler),
        )
    )

    assert text == "open settings"
    assert captured["authorization"] == "Bearer test-key"
    assert b"gpt-transcribe" in captured["body"]
    assert b"RIFF-test-audio" in captured["body"]
