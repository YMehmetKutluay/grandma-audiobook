"""Turn a recording into a reference clip for voice cloning: voices/<name>.<any format> -> voices/<name>.wav.

It removes the silence at the start and the end, evens out the volume, and keeps the whole recording (up to two
minutes; a longer one is cut at a pause between sentences). The voice server splits it into clips the model accepts.
Needs ffmpeg, so run it inside the Docker image:

    docker run --rm --entrypoint python -v "$PWD/voices:/voices" -v "$PWD/tools/prepare_voice.py:/p.py" audiobook \
        /p.py /voices/mom.m4a /voices/mom.wav
"""

import re
import subprocess
import sys
from pathlib import Path

MIN_SECONDS = 10.0
MAX_SECONDS = 120.0
SILENCE_DB = -40
SILENCE_MIN = 0.35  # seconds of quiet that count as a pause between sentences
PAD = 0.15


class PrepareError(Exception):
    pass


def _ffmpeg(args: list[str]) -> str:
    result = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *args], capture_output=True, text=True)
    return result.stderr


def duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        raise PrepareError(f"Cannot read audio from {path.name}. Is it an audio file?") from None


def silences(path: Path) -> list[tuple[float, float]]:
    """(start, end) of every pause. A trailing silence that never ends is reported with end = file length."""
    text = _ffmpeg(["-i", str(path), "-af", f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_MIN}", "-f", "null", "-"])
    starts = [float(m) for m in re.findall(r"silence_start: (-?[\d.]+)", text)]
    ends = [float(m) for m in re.findall(r"silence_end: ([\d.]+)", text)]
    total = duration(path)
    pairs = []
    for i, start in enumerate(starts):
        pairs.append((max(start, 0.0), ends[i] if i < len(ends) else total))
    return pairs


def choose_window(total: float, pauses: list[tuple[float, float]]) -> tuple[float, float]:
    """Start after the leading silence and end where the last speech ends. A recording longer than MAX_SECONDS is cut
    at the last pause that keeps it within the limit."""
    start = 0.0
    if pauses and pauses[0][0] <= 0.1:
        start = max(0.0, pauses[0][1] - PAD)
    end = total
    if pauses and pauses[-1][1] >= total - 0.1 and pauses[-1][0] > start:
        end = pauses[-1][0] + PAD  # a silence that runs to the end of the file
    limit = start + MAX_SECONDS
    if end > limit:
        candidates = [p_start for p_start, _ in pauses if start + MIN_SECONDS <= p_start <= limit]
        end = candidates[-1] + PAD if candidates else limit
    return start, min(end, total)


def peak_db(path: Path) -> float | None:
    match = re.search(r"max_volume: (-?[\d.]+) dB", _ffmpeg(["-i", str(path), "-af", "volumedetect", "-f", "null", "-"]))
    return float(match.group(1)) if match else None


def prepare(source: Path, target: Path) -> list[str]:
    """Write the reference clip and return advice for the user (empty when everything looks fine)."""
    if not source.is_file():
        raise PrepareError(f"File not found: {source}")
    total = duration(source)
    if total < MIN_SECONDS:
        raise PrepareError(f"The recording is only {total:.0f} seconds long. Record at least {MIN_SECONDS:.0f} seconds (about a minute is best).")

    pauses = silences(source)
    start, end = choose_window(total, pauses)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.stem + ".tmp.wav")
    log = _ffmpeg([
        "-y", "-ss", f"{start:.2f}", "-to", f"{end:.2f}", "-i", str(source),
        "-af", "highpass=f=70,loudnorm=I=-20:TP=-2:LRA=7",
        "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(tmp),
    ])
    if not tmp.is_file() or tmp.stat().st_size < 1000:
        tmp.unlink(missing_ok=True)
        raise PrepareError(f"ffmpeg could not convert the recording:\n{log[-400:]}")
    tmp.replace(target)

    advice = []
    if end - start < MIN_SECONDS:
        advice.append(f"Only {end - start:.0f} seconds of speech could be used. A longer, steadier recording clones better.")
    peak = peak_db(source)
    if peak is not None and peak > -0.5:
        advice.append("The recording is clipping (too loud). Record again with the phone a little further away.")
    if not pauses:
        advice.append("No pauses were found at all, which can mean constant background noise. Record in a quieter room.")
    print(f"Prepared {target.name}: used {start:.1f}s to {end:.1f}s of {total:.1f}s ({end - start:.1f}s of speech).")
    return advice


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    try:
        advice = prepare(Path(argv[1]), Path(argv[2]))
    except PrepareError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for line in advice:
        print(f"Note: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
