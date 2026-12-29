"""Voice cloning with XTTS v2, through the local server in tools/xtts_server.py (started by ./xtts.command)."""

from __future__ import annotations

import os

import httpx

from ..errors import TTSError, TTSTemporaryError
from .base import Voice

DEFAULT_URL = "http://host.docker.internal:8020"  # how a Docker container reaches the Mac itself


class XttsProvider:
    name = "xtts"
    max_chars = 220  # XTTS warns that Turkish pieces over 226 characters may come out truncated
    audio_ext = "wav"
    calibratable = True  # its speed and pauses can be calibrated against the recording the voice was cloned from
    spoken_spelling = True  # a cloned voice reads respelled text (olucak) as the person would say it

    def __init__(self, url: str | None = None, timeout: float = 900.0):
        self._url = (url or os.environ.get("XTTS_URL") or DEFAULT_URL).rstrip("/")
        self._client = httpx.Client(timeout=timeout)
        self._voice_ids: dict[str, str] = {}

    def _unreachable(self, exc: Exception) -> TTSError:
        return TTSError(
            f"Cannot reach the voice server at {self._url}. Start it in a separate Terminal window with ./xtts.command "
            f"and wait for 'Listening' ({exc.__class__.__name__})."
        )

    def _available(self) -> dict[str, str]:
        try:
            response = self._client.get(f"{self._url}/voices", timeout=10)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        if response.status_code != 200:
            raise TTSError(f"The voice server returned HTTP {response.status_code} when listing voices.")
        return response.json().get("voices", {})

    def cache_voice_id(self, voice: str) -> str:
        """Name plus a fingerprint of the reference recording, so a new recording never reuses old cached audio."""
        if voice not in self._voice_ids:
            available = self._available()
            if voice not in available:
                names = ", ".join(sorted(available)) or "none"
                raise TTSError(
                    f"No voice recording named '{voice}' in the voices folder (available: {names}). "
                    "Set 'voice' in config.yaml to the name of a file voices/<name>.wav."
                )
            self._voice_ids[voice] = f"{voice}@{available[voice]}"
        return self._voice_ids[voice]

    def synthesize(self, text: str, voice: str, rate: float) -> bytes:
        try:
            response = self._client.post(
                f"{self._url}/synthesize", json={"text": text, "voice": voice, "speed": rate, "language": "tr"}
            )
        except httpx.TimeoutException as exc:
            raise TTSTemporaryError("The voice server took too long to answer.") from exc
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc

        if response.status_code == 200 and len(response.content) > 1000:
            return response.content
        detail = ""
        try:
            detail = response.json().get("error", "")
        except ValueError:
            pass
        if response.status_code == 503:
            raise TTSTemporaryError(f"The voice server is busy: {detail or response.status_code}")
        if response.status_code >= 500:  # a failure on your own computer will not fix itself by retrying
            raise TTSError(f"The voice server failed: {detail or response.status_code}")
        raise TTSError(f"The voice server refused the request (HTTP {response.status_code}): {detail}")

    def list_voices(self) -> list[Voice]:
        return [Voice(name, f"your recording voices/{name}.wav") for name in sorted(self._available())]
