"""Offline stand-in for a TTS service, used in tests and for dry runs. Produces a quiet tone, never speech."""

from __future__ import annotations

import io
import math
import struct
import wave

from ..errors import TTSError, TTSTemporaryError
from .base import Voice

SAMPLE_RATE = 24000


class FakeProvider:
    name = "fake"
    max_chars = 5000
    audio_ext = "wav"

    def __init__(self, seconds_per_char: float = 0.01, fail_on: str | None = None, fail_times: int | None = None):
        self.seconds_per_char = seconds_per_char
        self.fail_on = fail_on  # raise a temporary error when the text contains this string
        self.fail_times = fail_times  # None = always fail; otherwise fail this many times, then succeed
        self.calls: list[str] = []

    def synthesize(self, text: str, voice: str, rate: float) -> bytes:
        if self.fail_on and self.fail_on in text:
            if self.fail_times is None or self.fail_times > 0:
                if self.fail_times is not None:
                    self.fail_times -= 1
                raise TTSTemporaryError("simulated temporary failure")
        if voice == "bad-voice":
            raise TTSError("simulated: unknown voice")
        self.calls.append(text)
        seconds = max(0.1, len(text) * self.seconds_per_char / rate)
        frames = int(seconds * SAMPLE_RATE)
        samples = (int(800 * math.sin(2 * math.pi * 220 * i / SAMPLE_RATE)) for i in range(frames))
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(b"".join(struct.pack("<h", s) for s in samples))
        return buffer.getvalue()

    def list_voices(self, locale: str = "tr-TR") -> list[Voice]:
        return [Voice("fake-voice", locale, "", "Silent test voice")]
