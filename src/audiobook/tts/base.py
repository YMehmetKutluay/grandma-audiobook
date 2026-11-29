from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Voice:
    name: str
    locale: str
    gender: str = ""
    description: str = ""


class TTSProvider(Protocol):
    """A text-to-speech service. Add a new service by implementing this and registering it in tts/__init__.py."""

    name: str
    max_chars: int  # largest text a single synthesize() call accepts
    audio_ext: str  # file extension of the returned audio, e.g. "mp3"

    def synthesize(self, text: str, voice: str, rate: float) -> bytes:
        """Return audio bytes for the text. Raise TTSTemporaryError for retryable failures, TTSError otherwise."""
        ...

    # Optional: def cache_voice_id(self, voice: str) -> str
    #   Providers whose voice is a user-supplied recording can return "name@fingerprint" here. The cache then
    #   treats a replaced recording as a different voice. Providers with fixed voices need not define it.

    def list_voices(self, locale: str = "tr-TR") -> list[Voice]: ...
