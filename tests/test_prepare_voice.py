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


def test_the_whole_recording_is_kept_from_the_first_word_to_the_last():
    # silence 1.2 s, then phrases of 8 s, 9 s, 8 s, 9 s separated by 0.6 s pauses, speech until the end of the file
    pauses = [(0.0, 1.2), (9.2, 9.8), (18.8, 19.4), (27.4, 28.0), (37.0, 37.6)]
    start, end = prepare_voice.choose_window(46.0, pauses)
    assert start == pytest.approx(1.05)
    assert end == pytest.approx(46.0)


def test_silence_at_the_end_is_cut_off():
    pauses = [(0.0, 1.0), (12.0, 13.0), (24.0, 30.0)]  # the last silence runs to the end of the 30 s file
    start, end = prepare_voice.choose_window(30.0, pauses)
    assert start == pytest.approx(0.85) and end == pytest.approx(24.0 + prepare_voice.PAD)


def test_a_recording_longer_than_the_limit_is_cut_at_a_pause():
    pauses = [(0.0, 1.0)] + [(10.0 * k - 0.6, 10.0 * k) for k in range(1, 21)]  # a pause every 10 s up to 200 s
    start, end = prepare_voice.choose_window(205.0, pauses)
    assert end - start <= prepare_voice.MAX_SECONDS + prepare_voice.PAD
    assert end > prepare_voice.MAX_SECONDS - 12  # as much as fits
    assert any(abs(end - (p[0] + prepare_voice.PAD)) < 1e-6 for p in pauses)  # it ends at a pause


def test_window_without_pauses_is_cut_at_the_limit():
    start, end = prepare_voice.choose_window(300.0, [])
    assert (start, end) == (0.0, prepare_voice.MAX_SECONDS)
    assert prepare_voice.choose_window(15.0, []) == (0.0, 15.0)


def test_prepare_converts_trims_and_normalizes(tmp_path):
    source = tmp_path / "mom.wav"
    write_wav(source, [(1.0, False), (9, True), (0.6, False), (9, True), (0.6, False), (9, True), (0.6, False), (9, True)])
    target = tmp_path / "out" / "mom.wav"
    advice = prepare_voice.prepare(source, target)
    assert advice == []
    length = seconds_of(target)
    # Speech runs 1.0-10.0, 10.6-19.6, 20.2-29.2 and 29.8-38.8 s. The clip starts at about 0.85 s and keeps everything
    # to the end, so it is about 38 s long.
    assert length == pytest.approx(37.95, abs=0.5)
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
