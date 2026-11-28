from pathlib import Path

import httpx2

from cherry.providers.models import ModelProviderConfig, ProviderKind


async def transcribe_audio(
    provider: ModelProviderConfig,
    api_key: str | None,
    audio_path: Path,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> str:
    if provider.kind is not ProviderKind.OPENAI:
        raise ValueError(
            "Push-to-talk transcription currently requires an OpenAI provider. "
            "Typed requests work with every provider."
        )
    if not api_key:
        raise ValueError("OpenAI API key is missing")
    base_url = (provider.base_url or "https://api.openai.com/v1").rstrip("/")
    async with httpx2.AsyncClient(timeout=90, transport=transport) as client:
        with audio_path.open("rb") as audio_file:
            response = await client.post(
                f"{base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {api_key}"},
                data={"model": "gpt-transcribe", "response_format": "json"},
                files={"file": (audio_path.name, audio_file, "audio/wav")},
            )
        try:
            response.raise_for_status()
        except httpx2.HTTPStatusError as error:
            raise RuntimeError(
                f"Transcription failed with HTTP {response.status_code}: "
                f"{response.text[:1000]}"
            ) from error
        text = response.json().get("text", "").strip()
        if not text:
            raise RuntimeError("The transcription service returned no text.")
        return text
