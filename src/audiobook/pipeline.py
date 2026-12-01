"""The build pipeline: text -> chunks -> speech (cached) -> chapter audio -> tagged MP3 files."""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import audio
from .cache import ChunkCache
from .config import Settings
from .errors import AudioError, AudiobookError, BuildError, SelectionError, TTSError
from .model import Book, Chapter
from .naming import chapter_filename, chapter_title
from .tagging import tag_mp3
from .text import apply_pronunciations, chunk_paragraph, ends_sentence, make_softener, normalize_text
from .text.pronounce import Pronunciations
from .tts import TTSProvider, synthesize_with_retry

log = logging.getLogger("audiobook")

_SPEAKABLE_RE = re.compile(r"[^\W_]")  # any letter or digit
_DEFAULT_SCENE_BREAK_PAUSE = 1.8

# Rough speaking speed of a Turkish neural voice at rate 1.0, used only for estimates.
CHARS_PER_SECOND = 14.5


# --- progress reporting ------------------------------------------------------------


class Progress:
    """Receives progress events. The CLI overrides these; the default does nothing."""

    def chapter_start(self, position: int, total: int, title: str) -> None: ...
    def chunk_done(self, done: int, total: int) -> None: ...
    def chapter_done(self, position: int, total: int, files: list[str], seconds: float) -> None: ...
    def chapter_skipped(self, position: int, total: int, title: str) -> None: ...


# --- chapter selection ---------------------------------------------------------------


def parse_selection(spec: str | None, total: int) -> set[int] | None:
    """'3', '3-5' or '1,3,5-7' -> {indexes}. None means all chapters."""
    if not spec:
        return None
    selected: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not match:
            raise SelectionError(f"Invalid chapter selection '{spec}'. Use forms like 3, 3-5 or 1,3,5-7.")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start > end or start < 1 or end > total:
            raise SelectionError(f"Chapter selection '{part}' is outside the valid range 1-{total} for this book.")
        selected.update(range(start, end + 1))
    return selected


# --- text preparation -----------------------------------------------------------------


def prepare_paragraphs(
    text: str,
    settings: Settings,
    provider_max: int,
    pronunciations: Pronunciations,
    respell: Callable[[str], str] | None = None,
) -> list[list[str]]:
    """Chapter text -> list of paragraphs, each a list of speakable chunks."""
    limit = min(settings.max_chunk_chars, provider_max)
    result = []
    for paragraph in text.split("\n\n"):
        if not paragraph.strip():
            continue
        paragraph = apply_pronunciations(paragraph, pronunciations)
        paragraph = normalize_text(paragraph)
        if respell is not None:
            paragraph = respell(paragraph)
        # Chunks with nothing to pronounce (e.g. "* * *") make TTS services return empty audio. Never send them.
        chunks = [c for c in chunk_paragraph(paragraph, limit, settings.pause_sentence > 0) if _SPEAKABLE_RE.search(c)]
        # A paragraph with no speakable text is a scene break: kept as an empty entry that becomes a longer pause.
        result.append(chunks)
    return result


def prepare_spoken(text: str, settings: Settings, provider_max: int, pronunciations: Pronunciations) -> list[str]:
    """Short spoken lines (title, intro): flattened chunks."""
    return [c for chunks in prepare_paragraphs(text, settings, provider_max, pronunciations) for c in chunks]


def intro_text(book: Book) -> str:
    return f"{book.title}. {book.author}." if book.author else f"{book.title}."


def estimate(book: Book, settings: Settings, provider_max: int, pronunciations: Pronunciations) -> list[tuple[Chapter, int]]:
    """Characters that would be sent to the TTS service for each chapter (title included)."""
    rows = []
    for chapter in book.chapters:
        spoken = chapter_title(chapter.index, chapter.title) + "\n\n" + chapter.text
        paragraphs = prepare_paragraphs(spoken, settings, provider_max, pronunciations)
        rows.append((chapter, sum(len(c) for chunks in paragraphs for c in chunks)))
    return rows


# --- state ----------------------------------------------------------------------------


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class _Throttle:
    def __init__(self, requests_per_minute: int | None):
        self.interval = 60.0 / requests_per_minute if requests_per_minute else 0.0
        self._last = 0.0

    def wait(self) -> None:
        if self.interval:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


# --- the pipeline -----------------------------------------------------------------------


@dataclass
class BuildResult:
    built: list[str]
    skipped: int


class Pipeline:
    def __init__(
        self,
        provider: TTSProvider,
        settings: Settings,
        out_dir: Path,
        pronunciations: Pronunciations | None = None,
        progress: Progress | None = None,
        pronunciation_signature: str = "",
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.provider = provider
        self.settings = settings
        self.out_dir = out_dir
        self.mp3_dir = out_dir / "mp3"
        self.cache = ChunkCache(out_dir / "cache")
        self.pronunciations = pronunciations or []
        self.pronunciation_signature = pronunciation_signature
        self.progress = progress or Progress()
        self._throttle = _Throttle(settings.requests_per_minute)
        self._sleep = sleep
        self.state_path = out_dir / "state.json"
        self._voice_id = settings.voice
        # Respelling verbs the way they are spoken only suits voices that imitate a person (XTTS), not the fixed Azure voices.
        self._respell = (
            make_softener(settings.soften_future_verbs, settings.soften_present_verbs)
            if getattr(provider, "spoken_spelling", False)
            else None
        )

    # -- synthesis ---

    def _resolve_voice(self) -> None:
        """Providers that clone a recording identify the voice by name plus a fingerprint of the recording."""
        getter = getattr(self.provider, "cache_voice_id", None)
        self._voice_id = getter(self.settings.voice) if getter else self.settings.voice

    def _synthesize(self, text: str) -> Path:
        def create() -> bytes:
            self._throttle.wait()
            return synthesize_with_retry(
                self.provider, text, self.settings.voice, self.settings.rate, sleep=self._sleep
            )

        path, _cached = self.cache.get_or_create(
            self.provider.name, self._voice_id, self.settings.rate, text, self.provider.audio_ext, create
        )
        return path

    def _spoken_pcm(self, chunks: list[str], counter: list[int], total: int) -> bytes:
        parts = []
        for number, chunk in enumerate(chunks):
            path = self._synthesize(chunk)
            try:
                parts.append(audio.decode_to_pcm(path))
            except AudioError:
                # A damaged cache file (e.g. from an interrupted download): discard it and fetch the audio again once.
                log.warning("Discarding unreadable cached audio %s", path.name)
                path.unlink(missing_ok=True)
                parts.append(audio.decode_to_pcm(self._synthesize(chunk)))
            # A pause after each finished sentence, except the last piece: the caller adds the paragraph pause there.
            if self.settings.pause_sentence > 0 and number < len(chunks) - 1 and ends_sentence(chunk):
                parts.append(audio.silence(self.settings.pause_sentence))
            counter[0] += 1
            self.progress.chunk_done(counter[0], total)
        return b"".join(parts)

    # -- chapter assembly ---

    def _fingerprint(self, book: Book, chapter: Chapter, first: bool) -> str:
        s = self.settings
        parts = [
            self.provider.name, self._voice_id, s.rate, s.intro and first, s.max_part_minutes, s.max_chunk_chars,
            s.bitrate, s.pause_paragraph, s.pause_title, chapter.index, chapter.title, chapter.text,
            book.title, book.author, len(book.chapters),
            hashlib.sha256(book.cover or b"").hexdigest(), self.pronunciation_signature,
        ]
        # Only added when changed from the default, so chapters built before this setting existed stay valid.
        if s.pause_scene_break != _DEFAULT_SCENE_BREAK_PAUSE:
            parts.append(["scene_break", s.pause_scene_break])
        if s.pause_sentence:
            parts.append(["sentence", s.pause_sentence])
        if self._respell is not None:
            parts.append(["soften", s.soften_future_verbs, s.soften_present_verbs])
        payload = json.dumps(parts, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _build_chapter(self, book: Book, chapter: Chapter, first: bool) -> list[Path]:
        s = self.settings
        pmax = self.provider.max_chars
        title = chapter_title(chapter.index, chapter.title)

        paragraphs = prepare_paragraphs(chapter.text, s, pmax, self.pronunciations, self._respell)
        title_chunks = prepare_spoken(title, s, pmax, self.pronunciations)
        intro_chunks = prepare_spoken(intro_text(book), s, pmax, self.pronunciations) if (s.intro and first) else []

        # Part announcements ("<title>, 2. kısım") are only needed when splitting; compute lazily.
        total_chunks = sum(len(c) for c in paragraphs) + len(title_chunks) + len(intro_chunks)
        counter = [0]

        intro_pcm = b""
        if intro_chunks:
            intro_pcm = self._spoken_pcm(intro_chunks, counter, total_chunks) + audio.silence(s.pause_title + 0.5)
        title_pcm = self._spoken_pcm(title_chunks, counter, total_chunks) + audio.silence(s.pause_title)

        paragraph_pcm = []
        for chunks in paragraphs:
            pause = s.pause_paragraph if chunks else s.pause_scene_break
            paragraph_pcm.append(self._spoken_pcm(chunks, counter, total_chunks) + audio.silence(pause))

        max_seconds = s.max_part_minutes * 60 if s.max_part_minutes else None
        durations = [audio.duration(p) for p in paragraph_pcm]
        groups = audio.split_paragraphs(durations, max_seconds) if paragraph_pcm else [[]]

        outputs: list[Path] = []
        for part_no, group in enumerate(groups, start=1):
            if part_no == 1:
                head = intro_pcm + title_pcm
            else:
                announcement = prepare_spoken(f"{title}, {part_no}. kısım", s, pmax, self.pronunciations)
                head = self._spoken_pcm(announcement, [0], len(announcement)) + audio.silence(s.pause_title)
            pcm = head + b"".join(paragraph_pcm[i] for i in group)

            filename = chapter_filename(chapter.index, chapter.title, len(book.chapters), part_no, len(groups))
            target = self.mp3_dir / filename
            audio.encode_mp3(pcm, target, s.bitrate)
            tag_title = title if len(groups) == 1 else f"{title} ({part_no}/{len(groups)})"
            tag_mp3(target, tag_title, book.title, book.author, chapter.index, len(book.chapters), book.cover)
            outputs.append(target)
        return outputs

    # -- public API ---

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        """Allow only one build of a book at a time. Two builds would overwrite each other's files and state."""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        handle = open(self.out_dir / ".build.lock", "w")
        try:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BuildError(
                    "Another conversion of this book is already running (in another window?). "
                    "Wait for it to finish, or stop it first, then run this again."
                ) from None
            except OSError:  # the file system does not support locks; carry on without protection
                log.warning("Could not lock %s; running without concurrent-build protection", self.out_dir)
            yield
        finally:
            handle.close()  # closing releases the lock

    def build(self, book: Book, selected: set[int] | None = None) -> BuildResult:
        with self._exclusive():
            return self._build_locked(book, selected)

    def _build_locked(self, book: Book, selected: set[int] | None = None) -> BuildResult:
        try:
            self._resolve_voice()
        except TTSError as exc:
            raise BuildError(str(exc)) from exc
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.mp3_dir.mkdir(parents=True, exist_ok=True)
        state = _read_json(self.state_path)
        state.setdefault("chapters", {})
        chapters = [c for c in book.chapters if selected is None or c.index in selected]
        total = len(chapters)
        first_index = book.chapters[0].index
        built: list[str] = []
        skipped = 0

        for position, chapter in enumerate(chapters, start=1):
            title = chapter_title(chapter.index, chapter.title)
            fingerprint = self._fingerprint(book, chapter, chapter.index == first_index)
            entry = state["chapters"].get(str(chapter.index))
            if entry and entry.get("fingerprint") == fingerprint and all((self.mp3_dir / f).exists() for f in entry["files"]):
                skipped += 1
                self.progress.chapter_skipped(position, total, title)
                continue

            self.progress.chapter_start(position, total, title)
            started = time.monotonic()
            try:
                outputs = self._build_chapter(book, chapter, chapter.index == first_index)
            except TTSError as exc:
                log.error("Chapter %s failed: %s", chapter.index, exc)
                raise BuildError(
                    f"Stopped at chapter {chapter.index} ('{title}'): {exc}\n"
                    "Everything finished so far is kept. Run the same command again to continue."
                ) from exc

            names = [p.name for p in outputs]
            if entry:  # remove files from an earlier build that are no longer produced (e.g. changed splitting)
                for old in set(entry["files"]) - set(names):
                    (self.mp3_dir / old).unlink(missing_ok=True)
            state["chapters"][str(chapter.index)] = {"fingerprint": fingerprint, "files": names}
            _write_json(self.state_path, state)
            built.extend(names)
            log.info("Chapter %s done: %s", chapter.index, ", ".join(names))
            self.progress.chapter_done(position, total, names, time.monotonic() - started)

        return BuildResult(built=built, skipped=skipped)

    def preview(self, book: Book, chapter_index: int, paragraphs: int = 3) -> Path:
        chapter = next((c for c in book.chapters if c.index == chapter_index), None)
        if chapter is None:
            raise SelectionError(f"Chapter {chapter_index} does not exist. This book has chapters 1-{len(book.chapters)}.")
        s = self.settings
        try:
            self._resolve_voice()
        except TTSError as exc:
            raise BuildError(f"Preview failed: {exc}") from exc
        prepared = prepare_paragraphs(chapter.text, s, self.provider.max_chars, self.pronunciations, self._respell)[:paragraphs]
        if not prepared:
            raise SelectionError(f"Chapter {chapter_index} has no text to preview.")
        total = sum(len(c) for c in prepared)
        counter = [0]
        try:
            pcm = b"".join(
                self._spoken_pcm(chunks, counter, total) + audio.silence(s.pause_paragraph) for chunks in prepared
            )
        except AudiobookError as exc:
            raise BuildError(f"Preview failed: {exc}") from exc
        target = self.out_dir / "preview.mp3"
        audio.encode_mp3(pcm, target, s.bitrate)
        return target
