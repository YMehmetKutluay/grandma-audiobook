"""Azure AI Speech (Neural TTS) over its REST API."""

from __future__ import annotations

import os
from xml.sax.saxutils import escape

import httpx

from ..errors import ConfigError, TTSError, TTSTemporaryError
from .base import Voice

_OUTPUT_FORMAT = "audio-24khz-96kbitrate-mono-mp3"


class AzureProvider:
    name = "azure"
    max_chars = 3000
    audio_ext = "mp3"

    def __init__(self, key: str | None = None, region: str | None = None, timeout: float = 60.0):
        self._key = key or os.environ.get("AZURE_SPEECH_KEY", "")
        self._region = region or os.environ.get("AZURE_SPEECH_REGION", "")
        if not self._key:
            raise ConfigError(
                "Missing Azure Speech key. Set the AZURE_SPEECH_KEY environment variable "
                "(see .env.example and the README)."
            )
        if not self._region:
            raise ConfigError(
                "Missing Azure Speech region. Set the AZURE_SPEECH_REGION environment variable, e.g. 'westeurope'."
            )
        self._base = f"https://{self._region}.tts.speech.microsoft.com/cognitiveservices"
        self._client = httpx.Client(timeout=timeout)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"Ocp-Apim-Subscription-Key": self._key, "User-Agent": "audiobook-cli"}
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def build_ssml(text: str, voice: str, rate: float) -> str:
        locale = "-".join(voice.split("-")[:2]) or "tr-TR"
        return (
            f"<speak version='1.0' xml:lang='{locale}' xmlns='http://www.w3.org/2001/10/synthesis'>"
            f"<voice name='{escape(voice)}'><prosody rate='{rate:.2f}'>{escape(text)}</prosody></voice></speak>"
        )

    def synthesize(self, text: str, voice: str, rate: float) -> bytes:
        ssml = self.build_ssml(text, voice, rate)
        try:
            response = self._client.post(
                f"{self._base}/v1",
                content=ssml.encode("utf-8"),
                headers=self._headers(
                    {
                        "Content-Type": "application/ssml+xml",
                        "X-Microsoft-OutputFormat": _OUTPUT_FORMAT,
                    }
                ),
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TTSTemporaryError(f"Network problem talking to Azure: {exc.__class__.__name__}") from exc

        status = response.status_code
        if status == 200:
            if len(response.content) < 100:  # a real MP3 for any speech is far larger
                raise TTSError(f"Azure returned no audio for this text: {text[:60]!r}")
            return response.content
        if status == 429 or status >= 500:
            retry_after = response.headers.get("Retry-After")
            raise TTSTemporaryError(
                f"Azure returned HTTP {status} (rate limit or server problem).",
                retry_after=float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else None,
            )
        if status in (401, 403):
            raise TTSError(
                f"Azure rejected the credentials (HTTP {status}). Check AZURE_SPEECH_KEY and AZURE_SPEECH_REGION."
            )
        if status == 400:
            raise TTSError(f"Azure rejected the request (HTTP 400). Is the voice name '{voice}' valid? Try the 'voices' command.")
        raise TTSError(f"Azure returned unexpected HTTP {status}.")

    def list_voices(self, locale: str = "tr-TR") -> list[Voice]:
        try:
            response = self._client.get(f"{self._base}/voices/list", headers=self._headers())
        except httpx.HTTPError as exc:
            raise TTSError(f"Could not reach Azure to list voices: {exc.__class__.__name__}") from exc
        if response.status_code in (401, 403):
            raise TTSError("Azure rejected the credentials. Check AZURE_SPEECH_KEY and AZURE_SPEECH_REGION.")
        if response.status_code != 200:
            raise TTSError(f"Azure returned HTTP {response.status_code} when listing voices.")
        return [
            Voice(v["ShortName"], v["Locale"], v.get("Gender", ""), v.get("LocalName", ""))
            for v in response.json()
            if v.get("Locale") == locale
        ]
