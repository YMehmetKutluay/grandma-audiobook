import importlib.util
import wave
from pathlib import Path

import numpy as np
import pytest

SPEC = importlib.util.spec_from_file_location(
    "reference_clips", Path(__file__).parent.parent / "tools" / "reference_clips.py"
)
reference_clips = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reference_clips)

RATE = 22050


def recording(seconds: float, pause_every: float = 7.0, pause: float = 0.5) -> np.ndarray:
    """A tone with a short silence every few seconds, like sentences."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = 8000 * np.sin(2 * np.pi * 180 * t)
    x[(t % pause_every) > (pause_every - pause)] = 0
    return x.astype("<i2")


def test_a_short_recording_stays_in_one_piece(tmp_path):
    path = tmp_path / "mom.wav"
    reference_clips.write_wav(path, recording(25.0), RATE)
    clips, total = reference_clips.split_reference(path, tmp_path / "clips")
    assert clips == [path] and total == pytest.approx(25.0, abs=0.01)


@pytest.mark.parametrize("seconds", [30.0, 49.0, 69.0, 120.0])
def test_a_long_recording_is_split_into_clips_the_model_accepts_and_nothing_is_lost(tmp_path, seconds):
    path = tmp_path / "mom.wav"
    samples = recording(seconds)
    reference_clips.write_wav(path, samples, RATE)
    clips, total = reference_clips.split_reference(path, tmp_path / "clips")
    assert total == pytest.approx(seconds, abs=0.01)
    assert len(clips) >= 2
    lengths = []
    for clip in clips:
        data, rate = reference_clips.read_wav(clip)
        assert rate == RATE
        lengths.append(len(data) / rate)
    assert max(lengths) <= 29.0  # the model cuts every clip at 30 seconds
    assert sum(lengths) == pytest.approx(seconds, abs=0.01)  # every sample is in some clip
    joined = np.concatenate([reference_clips.read_wav(c)[0] for c in clips])
    assert np.array_equal(joined, samples)


def test_cuts_fall_in_pauses_not_in_words():
    samples = recording(69.0, pause_every=4.0)  # a sentence every 4 seconds
    cuts = reference_clips.cut_points(samples, RATE)
    assert len(cuts) == 3
    for cut in cuts:
        window = samples[cut - int(0.05 * RATE): cut + int(0.05 * RATE)]
        assert np.abs(window).max() == 0  # the cut is inside a stretch of silence


def test_stereo_is_mixed_to_one_channel(tmp_path):
    path = tmp_path / "stereo.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.repeat(recording(2.0), 2).astype("<i2").tobytes())
    samples, rate = reference_clips.read_wav(path)
    assert rate == RATE and len(samples) == int(2.0 * RATE)


def test_a_wav_that_is_not_16_bit_is_explained(tmp_path):
    path = tmp_path / "eight.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(RATE)
        w.writeframes(b"\x80" * 1000)
    with pytest.raises(ValueError, match="16-bit"):
        reference_clips.read_wav(path)
