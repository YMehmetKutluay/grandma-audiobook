import pytest
from mutagen.id3 import ID3
from mutagen.mp3 import MP3

from audiobook.config import Settings
from audiobook.errors import BuildError, SelectionError
from audiobook.model import Book, Chapter
from audiobook.pipeline import Pipeline, Progress
from audiobook.tts.fake import FakeProvider


def make_book(chapter_texts=None):
    texts = chapter_texts or [
        "\n\n".join(f"Birinci bölümün {i}. paragrafı burada yer alıyor ve biraz uzun." for i in range(1, 4)),
        "\n\n".join(f"İkinci bölümün {i}. paragrafı burada yer alıyor ve biraz uzun." for i in range(1, 4)),
        "Üçüncü bölüm tek paragraftan oluşuyor.",
    ]
    chapters = [Chapter(i, t, text) for i, (t, text) in enumerate(zip(["Giriş", "Gelişme", ""], texts), start=1)]
    return Book("Test Kitabı", "Yazar Adı", None, chapters)


def make_pipeline(tmp_path, provider=None, **settings):
    provider = provider or FakeProvider()
    return Pipeline(provider, Settings(provider="fake", voice="fake-voice", **settings), tmp_path, sleep=lambda s: None), provider


def duration(path):
    return MP3(path).info.length


def test_build_produces_tagged_files(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    result = pipeline.build(make_book())
    names = sorted(p.name for p in (tmp_path / "mp3").iterdir())
    assert names == ["01 - Giriş.mp3", "02 - Gelişme.mp3", "03 - Bölüm 3.mp3"]
    assert result.built == names[:1] + names[1:] and result.skipped == 0

    tags = ID3(tmp_path / "mp3" / "02 - Gelişme.mp3")
    assert str(tags["TIT2"]) == "Gelişme"
    assert str(tags["TALB"]) == "Test Kitabı"
    assert str(tags["TPE1"]) == "Yazar Adı"
    assert str(tags["TRCK"]) == "2/3"
    assert all(duration(tmp_path / "mp3" / n) > 1 for n in names)


def test_intro_only_on_first_chapter_and_can_be_disabled(tmp_path):
    pipeline, provider = make_pipeline(tmp_path / "a")
    pipeline.build(make_book())
    intro_calls = [c for c in provider.calls if c.startswith("Test Kitabı.")]
    assert intro_calls == ["Test Kitabı. Yazar Adı."]

    pipeline2, provider2 = make_pipeline(tmp_path / "b", intro=False)
    pipeline2.build(make_book())
    assert not any(c.startswith("Test Kitabı.") for c in provider2.calls)
    first = duration(tmp_path / "a" / "mp3" / "01 - Giriş.mp3")
    first_without = duration(tmp_path / "b" / "mp3" / "01 - Giriş.mp3")
    assert first > first_without


def test_titles_are_spoken_and_numbers_expanded(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    pipeline.build(make_book())
    assert "Giriş" in provider.calls and "Bölüm üç" in provider.calls
    assert "İkinci bölümün birinci paragrafı burada yer alıyor ve biraz uzun." in provider.calls


def test_second_run_skips_everything_and_costs_nothing(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    book = make_book()
    pipeline.build(book)
    calls = len(provider.calls)

    pipeline2, _ = make_pipeline(tmp_path, provider)
    result = pipeline2.build(book)
    assert result.skipped == 3 and result.built == [] and len(provider.calls) == calls


def test_editing_one_chapter_regenerates_only_that_chapter(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    book = make_book()
    pipeline.build(book)
    before = len(provider.calls)

    book.chapters[1].text = book.chapters[1].text.replace("İkinci bölümün 1.", "Düzeltilmiş bölümün 1.", 1)
    pipeline2, _ = make_pipeline(tmp_path, provider)
    result = pipeline2.build(book)
    assert result.skipped == 2 and len(result.built) == 1 and result.built[0].startswith("02")
    new = provider.calls[before:]
    assert new == ["Düzeltilmiş bölümün birinci paragrafı burada yer alıyor ve biraz uzun."]  # rest from cache


def test_changing_voice_rebuilds(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    book = make_book()
    pipeline.build(book)
    pipeline2 = Pipeline(provider, Settings(provider="fake", voice="other", rate=0.9), tmp_path, sleep=lambda s: None)
    assert pipeline2.build(book).skipped == 0


def test_failure_keeps_finished_work_and_resume_continues(tmp_path):
    provider = FakeProvider(fail_on="İkinci bölümün ikinci")
    pipeline, _ = make_pipeline(tmp_path, provider)
    book = make_book()
    with pytest.raises(BuildError, match=r"chapter 2 \('Gelişme'\)"):
        pipeline.build(book)
    assert [p.name for p in (tmp_path / "mp3").iterdir()] == ["01 - Giriş.mp3"]
    assert not list((tmp_path / "mp3").glob("*.tmp"))
    assert not list((tmp_path / "cache").rglob("*.tmp"))

    provider.fail_on = None
    calls_before = len(provider.calls)
    result = Pipeline(provider, Settings(provider="fake", voice="fake-voice"), tmp_path, sleep=lambda s: None).build(book)
    assert result.skipped == 1
    assert sorted(p.name for p in (tmp_path / "mp3").iterdir()) == ["01 - Giriş.mp3", "02 - Gelişme.mp3", "03 - Bölüm 3.mp3"]
    # chunks of chapter 2 that were synthesized before the failure are not synthesized again
    assert "İkinci bölümün birinci paragrafı burada yer alıyor ve biraz uzun." not in provider.calls[calls_before:]


def test_temporary_error_is_retried(tmp_path):
    provider = FakeProvider(fail_on="Üçüncü", fail_times=2)
    pipeline, _ = make_pipeline(tmp_path, provider)
    pipeline.build(make_book())
    assert (tmp_path / "mp3" / "03 - Bölüm 3.mp3").exists()


def test_chapter_selection(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    result = pipeline.build(make_book(), selected={2})
    assert [n[:2] for n in result.built] == ["02"]
    assert not any(c.startswith("Test Kitabı.") for c in provider.calls)  # no intro: chapter 1 not selected


def test_optional_splitting_and_unsplitting(tmp_path):
    book = make_book(["\n\n".join(f"Paragraf {i}. " + "Uzun bir cümle burada yer alıyor. " * 8 for i in range(1, 9))])
    provider = FakeProvider(seconds_per_char=0.02)
    pipeline, _ = make_pipeline(tmp_path, provider, intro=False, max_part_minutes=0.5)
    result = pipeline.build(book)
    assert len(result.built) >= 2
    assert all(f"({n} of {len(result.built)})" in name for n, name in enumerate(sorted(result.built), start=1))
    assert all(duration(tmp_path / "mp3" / n) < 45 for n in result.built)
    calls = len(provider.calls)

    # Switching splitting off later: one file again, old parts removed, text synthesized from cache (only the
    # spoken part announcement is no longer needed; nothing new is requested).
    pipeline2 = Pipeline(provider, Settings(provider="fake", voice="fake-voice", intro=False), tmp_path, sleep=lambda s: None)
    result2 = pipeline2.build(book)
    assert [p.name for p in (tmp_path / "mp3").iterdir()] == ["01 - Giriş.mp3"]
    assert result2.built == ["01 - Giriş.mp3"]
    assert len(provider.calls) == calls


def test_preview(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    target = pipeline.preview(make_book(), 1, paragraphs=2)
    assert target.name == "preview.mp3" and duration(target) > 1
    assert len(provider.calls) == 2
    with pytest.raises(SelectionError):
        pipeline.preview(make_book(), 9)


def test_progress_events(tmp_path):
    events = []

    class Recorder(Progress):
        def chapter_start(self, position, total, title):
            events.append(("start", position, total))

        def chapter_done(self, position, total, files, seconds):
            events.append(("done", position))

        def chapter_skipped(self, position, total, title):
            events.append(("skip", position))

    pipeline = Pipeline(FakeProvider(), Settings(provider="fake", voice="fake-voice"), tmp_path, progress=Recorder())
    pipeline.build(make_book())
    assert events[0] == ("start", 1, 3) and ("done", 3) in events


def test_scene_breaks_are_never_sent_to_the_voice(tmp_path):
    text = "Birinci bölüm metni burada.\n\n* * *\n\nİkinci kısım metni burada.\n\n...\n\n—"
    book = make_book([text])
    pipeline, provider = make_pipeline(tmp_path, intro=False)
    pipeline.build(book)
    assert all(any(ch.isalnum() for ch in call) for call in provider.calls)
    assert "* * *" not in provider.calls

    # the scene break adds a longer pause than a normal paragraph gap
    plain, _ = make_pipeline(tmp_path / "plain", intro=False)
    plain.build(make_book(["Birinci bölüm metni burada.\n\nİkinci kısım metni burada."]))
    with_break = duration(tmp_path / "mp3" / "01 - Giriş.mp3")
    without = duration(tmp_path / "plain" / "mp3" / "01 - Giriş.mp3")
    assert with_break > without + 1.0


def test_damaged_cache_file_is_replaced(tmp_path):
    pipeline, provider = make_pipeline(tmp_path)
    book = make_book()
    pipeline.build(book)
    # Corrupt every cached chunk: an empty file and a garbage file
    cached = sorted((tmp_path / "cache" / "fake").iterdir())
    cached[0].write_bytes(b"")
    cached[1].write_bytes(b"this is not audio")
    (tmp_path / "state.json").unlink()  # force the chapters to be rebuilt

    calls_before = len(provider.calls)
    make_pipeline(tmp_path, provider)[0].build(book)
    assert len(provider.calls) - calls_before == 2  # exactly the two damaged pieces were fetched again
    assert all(p.stat().st_size > 100 for p in cached)


def test_pauses_come_from_settings(tmp_path):
    book = make_book(["Birinci paragraf burada.\n\nİkinci paragraf burada.\n\n* * *\n\nÜçüncü paragraf burada."])
    short, _ = make_pipeline(tmp_path / "short", intro=False, pause_paragraph=0.2, pause_title=0.2, pause_scene_break=0.2)
    long, _ = make_pipeline(tmp_path / "long", intro=False, pause_paragraph=2.0, pause_title=3.0, pause_scene_break=5.0)
    short.build(book)
    long.build(book)
    a = duration(tmp_path / "short" / "mp3" / "01 - Giriş.mp3")
    b = duration(tmp_path / "long" / "mp3" / "01 - Giriş.mp3")
    # Silence in the short book: 3 paragraphs x 0.2 + scene break 0.2 + title 0.2 = 1.0 s.
    # Silence in the long book: 3 paragraphs x 2.0 + scene break 5.0 + title 3.0 = 14.0 s. Difference: 13 s.
    assert 12 < b - a < 14


def test_changing_a_pause_rebuilds_but_default_scene_break_keeps_old_fingerprints(tmp_path):
    book = make_book()
    first, provider = make_pipeline(tmp_path)
    first.build(book)
    calls = len(provider.calls)

    same = Pipeline(provider, Settings(provider="fake", voice="fake-voice"), tmp_path, sleep=lambda s: None)
    assert same.build(book).skipped == 3

    slower = Pipeline(provider, Settings(provider="fake", voice="fake-voice", pause_paragraph=1.5), tmp_path, sleep=lambda s: None)
    result = slower.build(book)
    assert result.skipped == 0 and len(provider.calls) == calls  # rebuilt from cache: no new speech requests


def test_second_build_of_the_same_book_is_refused(tmp_path):
    first, _ = make_pipeline(tmp_path)
    second, _ = make_pipeline(tmp_path)
    with first._exclusive():
        with pytest.raises(BuildError, match="already running"):
            second.build(make_book())
    # once the first one is done, a new build works
    assert second.build(make_book()).skipped == 0


def test_lock_is_released_after_a_failed_build(tmp_path):
    provider = FakeProvider(fail_on="Birinci")
    pipeline, _ = make_pipeline(tmp_path, provider)
    with pytest.raises(BuildError):
        pipeline.build(make_book())
    provider.fail_on = None
    assert make_pipeline(tmp_path, provider)[0].build(make_book()).skipped == 0


def _tone(seconds):
    import math
    import struct

    from audiobook.audio import SAMPLE_RATE

    return b"".join(
        struct.pack("<h", int(3000 * math.sin(2 * math.pi * 220 * i / SAMPLE_RATE))) for i in range(int(seconds * SAMPLE_RATE))
    )


def test_encoding_uses_private_temp_files_and_leaves_none_behind(tmp_path):
    from audiobook import audio

    pcm = _tone(1.0)
    target = tmp_path / "out" / "a.mp3"
    audio.encode_mp3(pcm, target)
    audio.encode_mp3(pcm, target)  # overwriting is fine
    assert [p.name for p in target.parent.iterdir()] == ["a.mp3"]
    assert oct(target.stat().st_mode & 0o777) == "0o644"


def test_damaged_mp3_is_detected(tmp_path):
    from audiobook import audio
    from audiobook.errors import AudioError

    good = tmp_path / "good.mp3"
    audio.encode_mp3(_tone(2.0), good)
    audio.verify_mp3(good)  # no error

    data = good.read_bytes()
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(data[:2000] + b"\x00" * 3000 + data[5000:])
    with pytest.raises(AudioError, match="damaged"):
        audio.verify_mp3(bad)
def test_sentence_pause_adds_silence_between_sentences_only(tmp_path):
    text = "Birinci cümle burada. İkinci cümle burada. Üçüncü cümle burada."
    off, off_provider = make_pipeline(tmp_path / "off", intro=False)
    on, on_provider = make_pipeline(tmp_path / "on", intro=False, pause_sentence=1.0)
    off.build(make_book([text]))
    on.build(make_book([text]))
    a = duration(tmp_path / "off" / "mp3" / "01 - Giriş.mp3")
    b = duration(tmp_path / "on" / "mp3" / "01 - Giriş.mp3")
    # Three sentences: a pause after the first two only (the paragraph pause follows the last one).
    assert 1.5 < b - a < 2.5
    assert len(off_provider.calls) < len(on_provider.calls)  # sentences are no longer merged into one request
def test_sentence_pause_defaults_to_off_and_changes_the_fingerprint(tmp_path):
    assert Settings().pause_sentence == 0.0
    book = make_book()
    first, provider = make_pipeline(tmp_path)
    first.build(book)
    again = Pipeline(provider, Settings(provider="fake", voice="fake-voice", pause_sentence=0.5), tmp_path, sleep=lambda s: None)
    assert again.build(book).skipped == 0
