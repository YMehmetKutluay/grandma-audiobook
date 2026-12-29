"""Split a long reference recording into clips the voice model accepts.

XTTS cuts every reference clip at 30 seconds, but it takes a list of clips and averages them. So a recording of a
minute or two is used in full by giving the model several clips of about 20 seconds. Each cut is moved to the
quietest moment near where it would fall, so no word is cut in half.
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

TARGET_CLIP_SECONDS = 22.0  # a clip is about this long, and at most 29 seconds after the cuts have moved a little
SINGLE_CLIP_SECONDS = 29.0  # a recording up to this long stays in one piece
SEARCH_SECONDS = 3.0  # how far a cut may move to find a quiet moment
FRAME_SECONDS = 0.05


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{path.name} must be a 16-bit WAV file (prepare it with tools/prepare_voice.py).")
        channels, rate = w.getnchannels(), w.getframerate()
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype("<i2")
    return samples, rate


def write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.astype("<i2").tobytes())


def cut_points(samples: np.ndarray, rate: int) -> list[int]:
    """Sample positions where to cut. Empty when the recording fits in one clip."""
    total = len(samples) / rate
    if total <= SINGLE_CLIP_SECONDS:
        return []
    parts = math.ceil(total / TARGET_CLIP_SECONDS)
    frame = max(1, int(FRAME_SECONDS * rate))
    usable = len(samples) // frame
    energy = np.sqrt(np.mean(samples[: usable * frame].astype(np.float64).reshape(usable, frame) ** 2, axis=1))
    cuts: list[int] = []
    for k in range(1, parts):
        target = k * total / parts
        low = max(target - SEARCH_SECONDS, (cuts[-1] / rate + 5.0) if cuts else 5.0)
        high = min(target + SEARCH_SECONDS, total - 5.0)
        first, last = int(low / FRAME_SECONDS), max(int(low / FRAME_SECONDS) + 1, int(high / FRAME_SECONDS))
        window = energy[first:last]
        quietest = first + int(np.argmin(window)) if len(window) else int(target / FRAME_SECONDS)
        cuts.append(int((quietest + 0.5) * frame))
    return cuts


def split_reference(path: Path, folder: Path) -> tuple[list[Path], float]:
    """Write the clips of a recording into `folder`. Returns their paths and the total length in seconds."""
    samples, rate = read_wav(path)
    total = len(samples) / rate
    cuts = cut_points(samples, rate)
    if not cuts:
        return [path], total
    folder.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, (a, b) in enumerate(zip([0, *cuts], [*cuts, len(samples)])):
        clip = folder / f"{path.stem}-{i + 1}.wav"
        write_wav(clip, samples[a:b], rate)
        clips.append(clip)
    return clips, total
