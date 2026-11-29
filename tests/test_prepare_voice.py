import importlib.util
import math
import struct
import wave
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("prepare_voice", Path(__file__).parent.parent / "tools" / "prepare_voice.py")
prepare_voice = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare_voice)

RATE = 22050


def write_wav(path, parts):
    """parts: list of (seconds, loud). A loud part is a 220 Hz tone, a quiet part is silence."""
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        for seconds, loud in parts:
            frames = int(seconds * RATE)
            wav.writeframes(
                b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / RATE)) if loud else 0) for i in range(frames))
            )


def seconds_of(path):
    return prepare_voice.duration(path)


def test_window_starts_after_leading_silence_and_ends_at_a_pause():
    # silence 1.2s, then phrases of 8s, 9s, 8s, 9s separated by 0.6 s pauses
    pauses = [(0.0, 1.2), (9.2, 9.8), (18.8, 19.4), (27.4, 28.0), (37.0, 37.6)]
    start, end = prepare_voice.choose_window(46.0, pauses)
    assert start == pytest.approx(1.05)
    assert end == pytest.approx(27.4 + prepare_voice.PAD)  # the last pause that keeps the clip under about 28 s
    assert prepare_voice.MIN_SECONDS <= end - start <= prepare_voice.MAX_SECONDS + 1


def test_window_without_pauses_is_cut_at_the_limit():
    start, end = prepare_voice.choose_window(60.0, [])
    assert (start, end) == (0.0, prepare_voice.MAX_SECONDS)
    assert prepare_voice.choose_window(15.0, []) == (0.0, 15.0)


def test_prepare_converts_trims_and_normalizes(tmp_path):
    source = tmp_path / "mom.wav"
    write_wav(source, [(1.0, False), (9, True), (0.6, False), (9, True), (0.6, False), (9, True), (0.6, False), (9, True)])
    target = tmp_path / "out" / "mom.wav"
    advice = prepare_voice.prepare(source, target)
    assert advice == []
    length = seconds_of(target)
    # Speech runs 1.0-10.0, 10.6-19.6, 20.2-29.2 and 29.8-38.8 s. The clip starts at about 0.85 s and the last pause
    # that keeps it under 28 s starts at 19.6 s, so the clip is about 19 s long.
    assert length == pytest.approx(18.9, abs=0.5)
    with wave.open(str(target)) as wav:
        assert wav.getframerate() == 22050 and wav.getnchannels() == 1
    assert not list(target.parent.glob("*.tmp.wav"))


def test_too_short_recording_is_rejected(tmp_path):
    source = tmp_path / "short.wav"
    write_wav(source, [(1.0, False), (4.0, True)])
    with pytest.raises(prepare_voice.PrepareError, match="at least"):
        prepare_voice.prepare(source, tmp_path / "short-ref.wav")


def test_missing_and_non_audio_files_are_explained(tmp_path):
    with pytest.raises(prepare_voice.PrepareError, match="not found"):
        prepare_voice.prepare(tmp_path / "nothing.m4a", tmp_path / "x.wav")
    bogus = tmp_path / "notes.m4a"
    bogus.write_text("this is not audio")
    with pytest.raises(prepare_voice.PrepareError, match="audio"):
        prepare_voice.prepare(bogus, tmp_path / "x.wav")
