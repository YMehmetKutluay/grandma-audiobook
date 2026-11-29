"""Audio assembly with ffmpeg. All intermediate audio is raw 24 kHz mono 16-bit PCM."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .errors import AudioError

SAMPLE_RATE = 24000
BYTES_PER_SECOND = SAMPLE_RATE * 2  # 16-bit mono


def _ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise AudioError("ffmpeg was not found. Run the tool through Docker (see README) or install ffmpeg.")
    return path


def decode_to_pcm(path: Path) -> bytes:
    """Decode any audio file ffmpeg understands to raw PCM."""
    cmd = [_ffmpeg(), "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise AudioError(f"ffmpeg could not decode {path.name}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def silence(seconds: float) -> bytes:
    frames = int(round(seconds * SAMPLE_RATE))
    return b"\x00" * (frames * 2)


def duration(pcm: bytes) -> float:
    return len(pcm) / BYTES_PER_SECOND


def verify_mp3(path: Path) -> None:
    """Decode the whole file; raise AudioError if it is damaged or truncated."""
    result = subprocess.run(
        [_ffmpeg(), "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True
    )
    problems = result.stderr.decode("utf-8", "replace").strip()
    if result.returncode != 0 or problems:
        raise AudioError(f"{path.name} is damaged after writing ({problems.splitlines()[0] if problems else 'unknown'}).")


def encode_mp3(pcm: bytes, out_path: Path, bitrate: str = "64k") -> None:
    """Loudness-normalize and encode PCM to MP3. Writes to a private temporary file, verifies it, then renames."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # A unique name per call, so two processes can never write the same temporary file.
    fd, tmp_name = tempfile.mkstemp(dir=out_path.parent, prefix=".encode-", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    cmd = [
        _ffmpeg(), "-y", "-v", "error",
        "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "-",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", "44100",
        "-codec:a", "libmp3lame", "-b:a", bitrate,
        "-f", "mp3", str(tmp),
    ]
    try:
        result = subprocess.run(cmd, input=pcm, capture_output=True)
        if result.returncode != 0:
            raise AudioError(
                f"ffmpeg failed to encode {out_path.name}: {result.stderr.decode('utf-8', 'replace').strip()}"
            )
        verify_mp3(tmp)
        os.chmod(tmp, 0o644)  # mkstemp creates private files; the finished MP3 should be readable normally
        tmp.replace(out_path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def split_paragraphs(durations: list[float], max_seconds: float | None) -> list[list[int]]:
    """Group paragraph indexes into parts of roughly equal length, cutting only between paragraphs.

    With max_seconds=None (or a chapter shorter than the maximum) everything stays in one part.
    """
    indexes = list(range(len(durations)))
    total = sum(durations)
    if not max_seconds or total <= max_seconds or len(durations) < 2:
        return [indexes]

    parts_count = math.ceil(total / max_seconds)
    target = total / parts_count
    parts: list[list[int]] = [[] for _ in range(parts_count)]
    elapsed = 0.0
    for i, length in enumerate(durations):
        midpoint = elapsed + length / 2
        parts[min(parts_count - 1, int(midpoint // target))].append(i)
        elapsed += length
    return [p for p in parts if p]
