import pytest

from audiobook.audio import split_paragraphs
from audiobook.cache import ChunkCache, chunk_key
from audiobook.config import load_settings
from audiobook.errors import ConfigError, SelectionError, TTSError, TTSTemporaryError
from audiobook.naming import book_slug, chapter_filename, safe_name
from audiobook.pipeline import parse_selection
from audiobook.tts import synthesize_with_retry
from audiobook.tts.azure import AzureProvider


def test_cache_key_changes_with_every_input():
    base = chunk_key("azure", "v", 1.0, "metin")
    assert base == chunk_key("azure", "v", 1.0, "metin")
    assert base != chunk_key("azure", "v", 1.0, "metin.")
    assert base != chunk_key("azure", "v2", 1.0, "metin")
    assert base != chunk_key("azure", "v", 0.9, "metin")
    assert base != chunk_key("fake", "v", 1.0, "metin")


def test_cache_hit_skips_creation(tmp_path):
    cache = ChunkCache(tmp_path)
    calls = []

    def create():
        calls.append(1)
        return b"audio"

    path, cached = cache.get_or_create("p", "v", 1.0, "t", "mp3", create)
    assert not cached and path.read_bytes() == b"audio"
    path2, cached2 = cache.get_or_create("p", "v", 1.0, "t", "mp3", create)
    assert cached2 and path2 == path and len(calls) == 1
    assert not list(tmp_path.rglob("*.tmp"))


def test_cache_failure_leaves_no_file(tmp_path):
    cache = ChunkCache(tmp_path)

    def boom():
        raise TTSError("nope")

    with pytest.raises(TTSError):
        cache.get_or_create("p", "v", 1.0, "t", "mp3", boom)
    assert not list(tmp_path.rglob("*.mp3"))


def test_filenames():
    assert chapter_filename(3, "Şeker Portakalı: Giriş?", 12) == "03 - Şeker Portakalı Giriş.mp3"
    assert chapter_filename(1, "", 5) == "01 - Bölüm 1.mp3"
    assert chapter_filename(7, "Başlık", 120) == "007 - Başlık.mp3"
    assert chapter_filename(3, "Başlık", 12, part=2, parts=3) == "03 - Başlık (2 of 3).mp3"
    assert chapter_filename(3, "Başlık", 12, part=1, parts=1) == "03 - Başlık.mp3"
    assert chapter_filename(3, "Başlık", 12, part=2, parts=12) == "03 - Başlık (02 of 12).mp3"
    names = [chapter_filename(3, "Başlık", 12, part=p, parts=12) for p in range(1, 13)]
    assert names == sorted(names)
    assert "/" not in safe_name("a/b\\c")
    assert book_slug("Küçük Prens") == "Küçük-Prens"


def test_selection():
    assert parse_selection(None, 10) is None
    assert parse_selection("3", 10) == {3}
    assert parse_selection("1,3,5-7", 10) == {1, 3, 5, 6, 7}
    for bad in ["0", "11", "5-3", "a", "1-"]:
        with pytest.raises(SelectionError):
            parse_selection(bad, 10)


def test_split_paragraphs():
    assert split_paragraphs([60.0] * 10, None) == [list(range(10))]
    assert split_paragraphs([60.0] * 10, 20 * 60) == [list(range(10))]  # exactly fits: one part
    parts = split_paragraphs([60.0] * 10, 5 * 60)
    assert len(parts) == 2 and sum(parts, []) == list(range(10))
    parts = split_paragraphs([60.0] * 10, 3 * 60)
    assert len(parts) == 4 and sum(parts, []) == list(range(10))
    assert split_paragraphs([1000.0], 60) == [[0]]  # a single huge paragraph cannot be split


def test_retry_succeeds_after_temporary_errors():
    class Flaky:
        name = "flaky"
        max_chars = 100
        audio_ext = "wav"

        def __init__(self):
            self.calls = 0

        def synthesize(self, text, voice, rate):
            self.calls += 1
            if self.calls < 3:
                raise TTSTemporaryError("busy")
            return b"ok"

    sleeps = []
    provider = Flaky()
    assert synthesize_with_retry(provider, "x", "v", 1.0, sleep=sleeps.append) == b"ok"
    assert provider.calls == 3 and len(sleeps) == 2


def test_retry_gives_up_and_does_not_retry_permanent_errors():
    class Always:
        calls = 0

        def synthesize(self, text, voice, rate):
            Always.calls += 1
            raise TTSTemporaryError("busy")

    with pytest.raises(TTSTemporaryError, match="Gave up"):
        synthesize_with_retry(Always(), "x", "v", 1.0, attempts=3, sleep=lambda s: None)
    assert Always.calls == 3

    class Permanent:
        calls = 0

        def synthesize(self, text, voice, rate):
            Permanent.calls += 1
            raise TTSError("bad credentials")

    with pytest.raises(TTSError):
        synthesize_with_retry(Permanent(), "x", "v", 1.0, sleep=lambda s: None)
    assert Permanent.calls == 1


def test_azure_requires_credentials(monkeypatch):
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    monkeypatch.delenv("AZURE_SPEECH_REGION", raising=False)
    with pytest.raises(ConfigError, match="AZURE_SPEECH_KEY"):
        AzureProvider()
    monkeypatch.setenv("AZURE_SPEECH_KEY", "k")
    with pytest.raises(ConfigError, match="AZURE_SPEECH_REGION"):
        AzureProvider()


def test_ssml_escapes_text():
    ssml = AzureProvider.build_ssml("Tom & <Jerry>", "tr-TR-EmelNeural", 0.9)
    assert "Tom &amp; &lt;Jerry&gt;" in ssml
    assert "xml:lang='tr-TR'" in ssml and "rate='0.90'" in ssml


def test_settings_precedence(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('voice = "tr-TR-AhmetNeural"\nrate = 0.9\n', encoding="utf-8")
    settings = load_settings(config, {"rate": 0.8, "voice": None})
    assert settings.voice == "tr-TR-AhmetNeural" and settings.rate == 0.8
    config.write_text("bogus = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="bogus"):
        load_settings(config)
    with pytest.raises(ConfigError):
        load_settings(None, {"rate": 0})


def test_azure_empty_audio_is_an_error_not_cached(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setenv("AZURE_SPEECH_KEY", "k")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")
    provider = AzureProvider()
    provider._client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"")))
    with pytest.raises(TTSError, match="no audio"):
        provider.synthesize("* * *", "tr-TR-EmelNeural", 1.0)
    cache = ChunkCache(tmp_path)
    with pytest.raises(TTSError):
        cache.get_or_create("azure", "v", 1.0, "x", "mp3", lambda: b"")
    assert not list(tmp_path.rglob("*.mp3"))


def test_yaml_config(tmp_path):
    from audiobook.config import load_inline_pronunciations

    config = tmp_path / "config.yaml"
    config.write_text(
        "voice: tr-TR-AhmetNeural\nrate: 0.85\npause_paragraph: 0.9\npause_title: 2\npause_scene_break: 3\n"
        "intro: false\nmax_part_minutes: 30\nrequests_per_minute:\nbitrate: 96k\n"
        "pronunciations:\n  Beethoven: Betoven\n  NASA: nasa\n",
        encoding="utf-8",
    )
    s = load_settings(config)
    assert (s.voice, s.rate, s.pause_paragraph, s.pause_title, s.pause_scene_break) == (
        "tr-TR-AhmetNeural", 0.85, 0.9, 2.0, 3.0,
    )
    assert s.intro is False and s.max_part_minutes == 30.0 and s.bitrate == "96k"
    assert s.requests_per_minute is None  # an empty value keeps the default
    assert load_inline_pronunciations(config) == {"Beethoven": "Betoven", "NASA": "nasa"}
    assert load_settings(config, {"rate": 1.1}).rate == 1.1  # command-line flags win


def test_yaml_config_errors(tmp_path):
    config = tmp_path / "config.yaml"
    cases = {
        "rate: fast\n": "rate",
        "intro: maybe\n": "intro",
        "voice: 5\n": "voice",
        "pause_title: -1\n": "pause_title",
        "pause_paragraph: 99\n": "pause_paragraph",
        "rate: 3\n": "rate",
        "requests_per_minute: 1.5\n": "requests_per_minute",
        "max_part_minutes: 0\n": "max_part_minutes",
        "colour: red\n": "colour",
        "- just\n- a list\n": "setting: value",
        "rate: [1\n": "Cannot parse",
    }
    for content, expected in cases.items():
        config.write_text(content, encoding="utf-8")
        with pytest.raises(ConfigError, match=expected):
            load_settings(config)


def test_empty_yaml_uses_defaults(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("# only comments\npronunciations:\n  # Beethoven: Betoven\n", encoding="utf-8")
    assert load_settings(config) == load_settings(None)


def test_find_config_prefers_yaml(tmp_path):
    from audiobook.config import find_config

    assert find_config(tmp_path) is None
    (tmp_path / "config.toml").write_text("rate = 0.9\n")
    assert find_config(tmp_path).name == "config.toml"
    (tmp_path / "config.yaml").write_text("rate: 0.8\n")
    assert find_config(tmp_path).name == "config.yaml"
