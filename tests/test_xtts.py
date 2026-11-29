import json

import httpx
import pytest

from audiobook.config import Settings
from audiobook.errors import BuildError, TTSError, TTSTemporaryError
from audiobook.pipeline import Pipeline
from audiobook.tts import PROVIDERS, create_provider
from audiobook.tts.fake import FakeProvider
from audiobook.tts.xtts import XttsProvider
from test_pipeline import make_book

WAV = b"RIFF" + b"\x00" * 2000


def provider_with(handler) -> XttsProvider:
    provider = XttsProvider(url="http://server:8020")
    provider._client = httpx.Client(transport=httpx.MockTransport(handler))
    return provider


def test_registered():
    assert "xtts" in PROVIDERS
    assert create_provider("xtts").name == "xtts"


def test_synthesize_sends_text_voice_and_speed():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=WAV)

    audio = provider_with(handler).synthesize("Merhaba dünya.", "sample1", 0.9)
    assert audio == WAV
    assert seen["url"] == "http://server:8020/synthesize"
    assert seen["body"] == {"text": "Merhaba dünya.", "voice": "sample1", "speed": 0.9, "language": "tr"}


def test_errors_are_explained():
    def respond(status, payload=None):
        return lambda request: httpx.Response(status, json=payload or {})

    with pytest.raises(TTSError, match="boom") as failed:
        provider_with(respond(500, {"error": "boom"})).synthesize("x", "v", 1.0)
    assert not isinstance(failed.value, TTSTemporaryError)  # a server-side failure is not retried
    with pytest.raises(TTSTemporaryError, match="busy"):
        provider_with(respond(503, {"error": "busy"})).synthesize("x", "v", 1.0)
    with pytest.raises(TTSError, match="not found"):
        provider_with(respond(404, {"error": "Voice 'v' not found."})).synthesize("x", "v", 1.0)
    with pytest.raises(TTSError):  # a 200 without real audio is not accepted
        provider_with(lambda r: httpx.Response(200, content=b"")).synthesize("x", "v", 1.0)

    def refuse(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(TTSError, match="xtts.command"):
        provider_with(refuse).synthesize("x", "v", 1.0)

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(TTSTemporaryError):
        provider_with(slow).synthesize("x", "v", 1.0)


def test_voice_id_contains_a_fingerprint_and_unknown_voices_are_explained():
    def handler(request):
        return httpx.Response(200, json={"voices": {"sample1": "abc123", "other": "def456"}})

    provider = provider_with(handler)
    assert provider.cache_voice_id("sample1") == "sample1@abc123"
    with pytest.raises(TTSError, match=r"sample1, other|other, sample1"):
        provider.cache_voice_id("nobody")
    assert [v.name for v in provider.list_voices()] == ["other", "sample1"]


class RecordingFake(FakeProvider):
    """A fake provider that, like XTTS, ties the voice to the content of a recording."""

    def __init__(self):
        super().__init__()
        self.fingerprint = "v1"

    def cache_voice_id(self, voice):
        return f"{voice}@{self.fingerprint}"


def test_a_replaced_recording_never_reuses_cached_audio(tmp_path):
    provider = RecordingFake()
    settings = Settings(provider="fake", voice="fake-voice")
    book = make_book()
    Pipeline(provider, settings, tmp_path, sleep=lambda s: None).build(book)
    calls = len(provider.calls)

    # same recording: everything is skipped
    assert Pipeline(provider, settings, tmp_path, sleep=lambda s: None).build(book).skipped == 3

    # the recording was replaced under the same name: chapters are rebuilt and new speech is requested
    provider.fingerprint = "v2"
    result = Pipeline(provider, settings, tmp_path, sleep=lambda s: None).build(book)
    assert result.skipped == 0 and len(provider.calls) > calls


def test_server_down_stops_the_build_with_advice(tmp_path):
    def refuse(request):
        raise httpx.ConnectError("refused")

    provider = provider_with(refuse)
    pipeline = Pipeline(provider, Settings(provider="xtts", voice="sample1"), tmp_path, sleep=lambda s: None)
    with pytest.raises(BuildError, match="xtts.command"):
        pipeline.build(make_book())
    with pytest.raises(BuildError, match="xtts.command"):
        pipeline.preview(make_book(), 1)
