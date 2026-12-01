"""ElevenLabs speech to text, text to speech and the user's voice list."""

from pathlib import Path

import httpx2

BASE_URL = "https://api.elevenlabs.io"
# Newest first; the older name is tried if an account does not offer the newer one.
TRANSCRIPTION_MODELS = ("scribe_v3", "scribe_v2")
SPEECH_MODEL = "eleven_flash_v2_5"
MAXIMUM_SPOKEN = 2500


class ElevenLabs:
    def __init__(
        self, api_key: str, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if not api_key:
            raise ValueError("Add your ElevenLabs API key in the Voice tab.")
        self.api_key = api_key
        self.transport = transport

    def _client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=BASE_URL,
            headers={"xi-api-key": self.api_key},
            timeout=60,
            transport=self.transport,
        )

    @staticmethod
    def _check(response: httpx2.Response, doing: str) -> None:
        if response.is_success:
            return
        if response.status_code == 401:
            raise RuntimeError(
                f"ElevenLabs refused the API key while {doing}. Check the key and that it "
                "is allowed to use this feature."
            )
        raise RuntimeError(
            f"ElevenLabs failed while {doing} (HTTP {response.status_code}): "
            f"{response.text[:300]}"
        )

    async def transcribe(self, audio_path: Path) -> str:
        audio = audio_path.read_bytes()
        async with self._client() as client:
            for model in TRANSCRIPTION_MODELS:
                response = await client.post(
                    "/v1/speech-to-text",
                    data={"model_id": model, "tag_audio_events": "false"},
                    files={"file": (audio_path.name, audio, "audio/wav")},
                )
                unknown_model = (
                    response.status_code in {400, 404, 422}
                    and "model" in response.text.casefold()
                )
                if unknown_model and model != TRANSCRIPTION_MODELS[-1]:
                    continue
                self._check(response, "transcribing")
                text = str(response.json().get("text", "")).strip()
                if not text:
                    raise RuntimeError("I did not catch any words. Hold the keys and try again.")
                return text
        raise RuntimeError("ElevenLabs has no usable transcription model.")

    async def voices(self) -> list[tuple[str, str]]:
        """(voice id, name) pairs available to this account."""

        async with self._client() as client:
            response = await client.get("/v2/voices", params={"page_size": 100})
        self._check(response, "listing voices")
        return [
            (str(voice["voice_id"]), str(voice.get("name") or voice["voice_id"]))
            for voice in response.json().get("voices", [])
        ]

    async def speak(self, text: str, voice_id: str) -> bytes:
        """MP3 audio for the text."""

        if len(text) > MAXIMUM_SPOKEN:
            text = text[:MAXIMUM_SPOKEN].rsplit(" ", 1)[0] + "..."
        async with self._client() as client:
            response = await client.post(
                f"/v1/text-to-speech/{voice_id}",
                params={"output_format": "mp3_44100_128"},
                json={"text": text, "model_id": SPEECH_MODEL},
            )
        self._check(response, "creating speech")
        return response.content
