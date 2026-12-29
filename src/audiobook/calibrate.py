"""Calibrate a cloned voice against the recording it was cloned from.

The person recorded a known text (docs/voice-sample.md). The tool reads the same text in the cloned voice and
compares the two with numbers we control:

* speaking speed: words per second of speech, pauses left out         -> `rate`
* pauses at the end of sentences and of paragraphs                    -> `pause_sentence`, `pause_paragraph`

The cloned voice already puts some silence between two pieces of text by itself. The pauses we add come on top, so
they are the difference between what the person does and what the voice does. The voice is random, so the sample is
read more than once and the results are averaged.

What it cannot do: it cannot make the clone sound more like the person than XTTS allows. It sets the global speed
and pauses, nothing more.
"""
from __future__ import annotations

import io
import re
import wave
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np

from . import audio
from .config import Settings
from .errors import AudiobookError, ConfigError
from .pipeline import prepare_paragraphs
from .text import ends_sentence, make_softener
from .tts import synthesize_with_retry

SAMPLE_RATE = audio.SAMPLE_RATE
FRAME = 1024  # samples per analysis frame (about 43 ms) and the step between frames (about 11 ms)
HOP = 256
TOP_DB = 35  # a frame more than this far below the loudest one counts as silence
MIN_PAUSE = 0.15  # seconds of silence that count as a pause, shorter ones are part of speech. The cloned voice leaves
# about 0.2 s between two pieces by itself, so this must be lower than that or its speed would look slower than it is.
MIN_RATE, MAX_RATE = 0.6, 1.4
MAX_PAUSE_SENTENCE, MAX_PAUSE_PARAGRAPH = 1.5, 3.0
AUDIO_SUFFIXES = (".m4a", ".mp3", ".aac", ".caf", ".flac", ".ogg", ".aiff", ".mp4", ".wav")
SAMPLE_TEXT_HEADINGS = ("text", "okunacak metin")


# --- finding the inputs -------------------------------------------------------------------------------------------
def default_voices_dir() -> Path:
    return Path("/voices") if Path("/voices").is_dir() else Path("voices")


def default_text_path() -> Path:
    return Path("/docs/voice-sample.md") if Path("/docs/voice-sample.md").is_file() else Path("docs/voice-sample.md")


def find_recording(voice: str, voices_dir: Path) -> Path | None:
    """The recording of a voice: the original file, or the prepared voices/<name>.wav when that is longer than 30
    seconds. A shorter .wav is a clip from an older version of the tool and holds only the first part of the text."""
    found = [voices_dir / f"{voice}{suffix}" for suffix in AUDIO_SUFFIXES if suffix != ".wav"]
    for path in found:
        if path.is_file():
            return path
    clip = voices_dir / f"{voice}.wav"
    if clip.is_file():
        try:
            with wave.open(str(clip)) as w:
                if w.getnframes() / w.getframerate() > 30:  # a whole recording, not an old 28 second clip
                    return clip
        except (wave.Error, EOFError):
            pass
    return None


def sample_text(path: Path) -> str:
    """The text the person read: the 'Text' section of a Markdown handout, or a plain text file. One paragraph per line."""
    if not path.is_file():
        raise ConfigError(f"The text of the recording was not found: {path}. Use --text to give the file.")
    raw = path.read_text(encoding="utf-8")
    body = raw
    for match in re.finditer(r"^## (.+?)\s*$", raw, re.M):
        if match.group(1).strip().lower() in SAMPLE_TEXT_HEADINGS:
            rest = raw[match.end():]
            nxt = re.search(r"^## ", rest, re.M)
            body = rest[: nxt.start()] if nxt else rest
            break
    lines = [line.strip() for line in body.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        raise ConfigError(f"There is no text to read in {path}.")
    return "\n\n".join(lines)


# --- measuring ---------------------------------------------------------------------------------------------------
@dataclass
class Analysis:
    start: float  # seconds: where the first word starts and the last one ends
    end: float
    silences: list[tuple[float, float]] = field(default_factory=list)  # silent stretches between the words

    @property
    def gaps(self) -> list[float]:
        return [b - a for a, b in self.silences]

    @property
    def pause_time(self) -> float:
        return sum(g for g in self.gaps if g >= MIN_PAUSE)

    @property
    def speech_time(self) -> float:
        return max(1e-6, (self.end - self.start) - self.pause_time)

    def gap_at(self, seconds: float, tolerance: float = 0.06) -> float:
        """The length of the silence at this moment, or 0 when somebody is talking. The tolerance covers a piece that
        ends in speech right up to the end: the silence then starts a few hundredths of a second after it."""
        for a, b in self.silences:
            if a - tolerance <= seconds <= b + tolerance:
                return b - a
        return 0.0


def to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


def analyze(x: np.ndarray, sr: int = SAMPLE_RATE) -> Analysis:
    """Find the stretches of speech and the silences between them, with a simple loudness threshold."""
    if len(x) < FRAME * 2:
        raise AudiobookError("The audio is too short to analyze.")
    squares = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    starts = np.arange(0, len(x) - FRAME + 1, HOP)
    rms = np.sqrt((squares[starts + FRAME] - squares[starts]) / FRAME)
    db = 20 * np.log10(rms / (rms.max() + 1e-12) + 1e-12)
    floor = float(np.percentile(db, 2))  # the noise of a quiet room, when the recording has some
    # Never above -25 dB: audio with hardly any silence (a voice reading) would otherwise lose its soft consonants.
    active = db > min(max(-TOP_DB, floor + 10.0), -25.0)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], active.astype(np.int8), [0]])))
    runs = [(int(edges[i]), int(edges[i + 1])) for i in range(0, len(edges), 2)]  # active frames [first, last)
    if not runs:
        raise AudiobookError("There is no speech in the audio.")
    # A frame is loud as soon as it touches speech. So the first loud frame starts one frame length before the speech
    # does, and the last loud frame starts where the speech ends.
    begin = lambda frame: frame * HOP / sr  # noqa: E731  (the time a frame starts)
    silences = [(begin(runs[i][1] - 1), begin(runs[i + 1][0]) + FRAME / sr) for i in range(len(runs) - 1)]
    silences = [(a, b) for a, b in silences if b > a]
    return Analysis(start=begin(runs[0][0]) + FRAME / sr, end=begin(runs[-1][1] - 1), silences=silences)


# --- reading the sample with the cloned voice -------------------------------------------------------------------
@dataclass
class Boundary:
    at: float  # seconds into the render
    kind: str  # "sentence" (inside a paragraph), "paragraph", or "other" (a long sentence cut in two)


@dataclass
class Render:
    x: np.ndarray
    boundaries: list[Boundary]


def wav_to_float(data: bytes) -> np.ndarray:
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() != 2 or w.getnchannels() != 1 or w.getframerate() != SAMPLE_RATE:
                raise AudiobookError(f"Unexpected audio from the voice: {w.getframerate()} Hz, {w.getnchannels()} channel(s).")
            return to_float(w.readframes(w.getnframes()))
    except (wave.Error, EOFError) as exc:
        raise AudiobookError(f"The voice returned audio that cannot be read: {exc}") from exc


def render_sample(
    provider, voice: str, paragraphs: list[list[str]], on_piece: Callable[[], None] | None = None
) -> Render:
    """Read the paragraphs piece by piece at normal speed, with no silence added between the pieces."""
    parts: list[np.ndarray] = []
    boundaries: list[Boundary] = []
    position = 0
    for p_index, paragraph in enumerate(paragraphs):
        for i, piece in enumerate(paragraph):
            x = wav_to_float(synthesize_with_retry(provider, piece, voice, 1.0))
            parts.append(x)
            position += len(x)
            if on_piece:
                on_piece()
            last_in_paragraph = i == len(paragraph) - 1
            if last_in_paragraph and p_index == len(paragraphs) - 1:
                continue
            kind = "paragraph" if last_in_paragraph else ("sentence" if ends_sentence(piece) else "other")
            boundaries.append(Boundary(position / SAMPLE_RATE, kind))
    return Render(np.concatenate(parts), boundaries)


# --- from the measurements to settings ---------------------------------------------------------------------------
@dataclass
class Calibration:
    rate: float
    pause_sentence: float
    pause_paragraph: float
    words: int
    original_rate_wps: float  # words per second of speech
    voice_rate_wps: float
    original_pause_time: float
    original_sentence_gap: float
    original_paragraph_gap: float
    voice_sentence_gap: float  # the silence the voice leaves by itself, at normal speed
    voice_paragraph_gap: float
    takes: int
    notes: list[str] = field(default_factory=list)

    def profile(self, recording_id: str) -> dict:
        """What goes into the 'voices:' section of config.yaml."""
        return {
            "calibrated": True,
            "recording": recording_id,
            "rate": self.rate,
            "pause_sentence": self.pause_sentence,
            "pause_paragraph": self.pause_paragraph,
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _mean(values: list[float]) -> float:
    return float(np.mean(values)) if values else 0.0


def count_words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def suggest(original: Analysis, renders: list[Render], words: int) -> Calibration:
    """Compare the person's reading with the cloned voice's readings and work out the settings."""
    notes: list[str] = []
    original_wps = words / original.speech_time
    if not 0.8 <= original_wps <= 4.5:
        raise AudiobookError(
            f"The recording speaks {original_wps:.1f} words per second, which is not plausible for this text. "
            "Is it a recording of the same text? Give the right one with --text or --recording."
        )
    analyses = [analyze(r.x) for r in renders]
    voice_wps = _mean([words / a.speech_time for a in analyses])
    rate = round(_clamp(original_wps / voice_wps, MIN_RATE, MAX_RATE), 2)
    if rate in (MIN_RATE, MAX_RATE):
        notes.append(f"The speed needed is outside {MIN_RATE} to {MAX_RATE}. It was limited to {rate}.")

    n_sentence = sum(1 for b in renders[0].boundaries if b.kind == "sentence")
    n_paragraph = sum(1 for b in renders[0].boundaries if b.kind == "paragraph")
    # The person's longest silences are taken to be the ends of paragraphs, then the ends of sentences.
    longest = sorted(original.gaps, reverse=True)
    longest += [0.0] * max(0, n_sentence + n_paragraph - len(longest))
    original_paragraph = _mean(longest[:n_paragraph])
    original_sentence = _mean(longest[n_paragraph : n_paragraph + n_sentence])

    def voice_gap(kind: str) -> float:
        return _mean([a.gap_at(b.at) for a, r in zip(analyses, renders) for b in r.boundaries if b.kind == kind])

    voice_sentence, voice_paragraph = voice_gap("sentence"), voice_gap("paragraph")
    # Slowing the voice down stretches its own silences too.
    pause_sentence = round(_clamp(original_sentence - voice_sentence / rate, 0.0, MAX_PAUSE_SENTENCE) / 0.05) * 0.05
    pause_paragraph = round(_clamp(original_paragraph - voice_paragraph / rate, 0.0, MAX_PAUSE_PARAGRAPH) / 0.05) * 0.05
    pause_paragraph = max(pause_paragraph, pause_sentence)
    if original_sentence < voice_sentence / rate:
        notes.append("The voice already pauses longer between sentences than the person does, so no extra pause is added.")
    return Calibration(
        rate=rate,
        pause_sentence=round(pause_sentence, 2),
        pause_paragraph=round(pause_paragraph, 2),
        words=words,
        original_rate_wps=original_wps,
        voice_rate_wps=voice_wps,
        original_pause_time=original.pause_time,
        original_sentence_gap=original_sentence,
        original_paragraph_gap=original_paragraph,
        voice_sentence_gap=voice_sentence,
        voice_paragraph_gap=voice_paragraph,
        takes=len(renders),
        notes=notes,
    )


def calibrate(
    provider,
    settings: Settings,
    original: np.ndarray,
    text: str,
    takes: int = 2,
    on_piece: Callable[[], None] | None = None,
) -> Calibration:
    """Read the sample text `takes` times in the cloned voice and compare it with the person's recording."""
    if takes < 1:
        raise ConfigError("--takes must be at least 1.")
    # One sentence per piece, as in a real build, so the end of a sentence is a place where a pause can be added.
    sample_settings = replace(settings, pause_sentence=max(settings.pause_sentence, 0.5))
    respell = (
        make_softener(settings.soften_future_verbs, settings.soften_present_verbs)
        if getattr(provider, "spoken_spelling", False)
        else None
    )
    paragraphs = prepare_paragraphs(text, sample_settings, provider.max_chars, [], respell)
    if sum(len(p) for p in paragraphs) < 3:
        raise ConfigError("The text of the recording is too short to calibrate with.")
    renders = [render_sample(provider, settings.voice, paragraphs, on_piece) for _ in range(takes)]
    return suggest(analyze(original), renders, count_words(text))


def pieces_to_render(provider, settings: Settings, text: str, takes: int) -> int:
    """How many requests the voice will get, for a progress display."""
    paragraphs = prepare_paragraphs(text, replace(settings, pause_sentence=0.5), provider.max_chars, [], None)
    return takes * sum(len(p) for p in paragraphs)


def report(c: Calibration) -> str:
    rows = [
        ("", "recording", "cloned voice"),
        ("speed, words per second", f"{c.original_rate_wps:.2f}", f"{c.voice_rate_wps:.2f}"),
        ("silence after a sentence", f"{c.original_sentence_gap:.2f} s", f"{c.voice_sentence_gap:.2f} s"),
        ("silence after a paragraph", f"{c.original_paragraph_gap:.2f} s", f"{c.voice_paragraph_gap:.2f} s"),
    ]
    lines = [f"{a:<28}{b:>12}{c_:>16}" for a, b, c_ in rows]
    lines.append(f"(the voice was read {c.takes} time(s) and averaged)")
    lines.append(f"Suggested: rate {c.rate:g}, pause_sentence {c.pause_sentence:g}, pause_paragraph {c.pause_paragraph:g}")
    lines.extend(c.notes)
    return "\n".join(lines)
