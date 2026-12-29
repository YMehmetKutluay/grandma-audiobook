"""Command-line interface."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Callable, Optional

import typer

from . import __version__
from . import audio
from . import calibrate as calibration
from .config import Settings, find_config, load_inline_pronunciations, load_settings, save_voice_profile, voice_profile
from .errors import AudiobookError, ConfigError
from .naming import book_slug
from .pipeline import CHARS_PER_SECOND, Pipeline, Progress, estimate, parse_selection
from .readers import load_book
from .text import load_pronunciations, pronunciations_from_mapping
from .tts import create_provider

app = typer.Typer(
    help="Turn Turkish EPUB or PDF books into per-chapter MP3 audiobooks using a cloud voice.",
    no_args_is_help=True,
    add_completion=False,
)

BookArg = Annotated[Path, typer.Argument(help="Path to a .epub or .pdf file.", show_default=False)]
OutputOpt = Annotated[
    Path,
    typer.Option("--output", "-o", envvar="AUDIOBOOK_OUTPUT", help="Folder where results are written."),
]
ConfigOpt = Annotated[
    Optional[Path],
    typer.Option("--config", help="Settings file (.yaml or .toml). Default: config.yaml next to the book, if present."),
]
PronOpt = Annotated[
    Optional[Path],
    typer.Option("--pronunciations", help="Pronunciation file. Default: pronunciations.txt next to the book, if present."),
]
VoiceOpt = Annotated[Optional[str], typer.Option(help="Name of a recording in voices/, e.g. mom. See the 'voices' command.")]
RateOpt = Annotated[Optional[float], typer.Option(help="Speaking speed. 1.0 is normal, 0.9 is slightly slower.")]
ProviderOpt = Annotated[Optional[str], typer.Option(help="Voice provider: xtts (a cloned voice) or fake (silent, for tests).")]
RefreshOpt = Annotated[
    bool, typer.Option("--refresh-text", help="Overwrite the editable text files with a fresh extraction from the book.")
]
VerboseOpt = Annotated[bool, typer.Option("--verbose", "-v", help="Show detailed logs.")]


def _handle_errors(func: Callable) -> Callable:
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except AudiobookError as exc:
            typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from None
        except KeyboardInterrupt:
            typer.secho("\nInterrupted. Finished work is kept; run the same command again to continue.", err=True)
            raise typer.Exit(130) from None

    return wrapper


class _ConsoleProgress(Progress):
    def __init__(self) -> None:
        self._tty = sys.stdout.isatty()

    def chapter_start(self, position: int, total: int, title: str) -> None:
        typer.echo(f"[{position}/{total}] {title}")

    def chunk_done(self, done: int, total: int) -> None:
        if self._tty:
            typer.echo(f"\r    speech {done}/{total}", nl=False)

    def chapter_done(self, position: int, total: int, files: list[str], seconds: float) -> None:
        if self._tty:
            typer.echo("\r" + " " * 40 + "\r", nl=False)
        for name in files:
            typer.echo(f"    -> {name} ({seconds:.0f}s)")

    def chapter_skipped(self, position: int, total: int, title: str) -> None:
        typer.echo(f"[{position}/{total}] {title}  (already done, skipped)")


def _setup_logging(log_file: Path | None, verbose: bool) -> None:
    logger = logging.getLogger("audiobook")
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    if verbose:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(stream)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs are noise


def _context(
    book_path: Path,
    output: Path,
    config: Path | None,
    pronunciations: Path | None,
    overrides: dict,
):
    if config is not None:
        if not config.is_file():
            raise ConfigError(f"Config file not found: {config}")
        config_path: Path | None = config
    else:  # fall back to a config file next to the book
        config_path = find_config(book_path.parent)
    settings = load_settings(config_path, overrides)

    # Pronunciations: the optional pronunciations.txt next to the book, plus the 'pronunciations:' section of the config.
    pron_path = pronunciations or book_path.parent / "pronunciations.txt"
    inline = load_inline_pronunciations(config_path)
    entries = load_pronunciations(pron_path) + pronunciations_from_mapping(inline)
    fingerprint_source = (pron_path.read_bytes() if pron_path.is_file() else b"") + json.dumps(
        inline, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    signature = hashlib.sha256(fingerprint_source).hexdigest() if (pron_path.is_file() or inline) else ""
    out_dir = output / book_slug(book_path.stem)
    return settings, entries, signature, out_dir


def _describe(settings: Settings) -> str:
    split = f", chapters split at {settings.max_part_minutes:g} min" if settings.max_part_minutes else ""
    return (
        f"Voice {settings.voice}{' (calibrated)' if settings.calibrated else ''}, speed {settings.rate:g}, pauses: paragraph {settings.pause_paragraph:g}s / "
        f"title {settings.pause_title:g}s / scene break {settings.pause_scene_break:g}s"
        + (f" / sentence {settings.pause_sentence:g}s" if settings.pause_sentence else "")
        + split
    )


def _fmt_duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


@app.callback()
def _main(version: Annotated[bool, typer.Option("--version", help="Show the version and exit.", is_eager=True)] = False):
    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command()
@_handle_errors
def build(
    book: BookArg,
    voice: VoiceOpt = None,
    rate: RateOpt = None,
    provider: ProviderOpt = None,
    chapters: Annotated[Optional[str], typer.Option(help="Only these chapters, e.g. 3, 3-5 or 1,3,5-7.")] = None,
    no_intro: Annotated[bool, typer.Option("--no-intro", help="Skip the spoken title and author at the start.")] = False,
    max_part_minutes: Annotated[
        Optional[float], typer.Option(help="Split chapters longer than this many minutes into parts. Default: never split.")
    ] = None,
    output: OutputOpt = Path("output"),
    config: ConfigOpt = None,
    pronunciations: PronOpt = None,
    refresh_text: RefreshOpt = False,
    calibrate_first: Annotated[
        bool,
        typer.Option(
            "--calibrate/--no-calibrate",
            help="Calibrate the voice first if it has not been calibrated for this recording (needs the original recording).",
        ),
    ] = True,
    verbose: VerboseOpt = False,
) -> None:
    """Convert a book into one MP3 per chapter."""
    overrides = {
        "voice": voice, "rate": rate, "provider": provider,
        "intro": False if no_intro else None, "max_part_minutes": max_part_minutes,
    }
    settings, entries, signature, out_dir = _context(book, output, config, pronunciations, overrides)
    _setup_logging(out_dir / "build.log", verbose)
    tts = create_provider(settings.provider)
    config_path = config if config is not None else find_config(book.parent)
    if calibrate_first and getattr(tts, "calibratable", False) and config_path is not None:
        settings = _calibrate_if_needed(tts, settings, config_path, overrides)
    loaded = load_book(book, settings, out_dir / "text", refresh=refresh_text)
    selected = parse_selection(chapters, len(loaded.chapters))

    typer.echo(f"{loaded.title}" + (f" - {loaded.author}" if loaded.author else "") + f" ({len(loaded.chapters)} chapters)")
    typer.echo(_describe(settings))
    pipeline = Pipeline(tts, settings, out_dir, entries, _ConsoleProgress(), signature)
    result = pipeline.build(loaded, selected)
    typer.echo(f"\nDone. {len(result.built)} file(s) written, {result.skipped} chapter(s) already up to date.")
    typer.echo(f"Audio files: {out_dir / 'mp3'}")


def _run_calibration(tts, settings: Settings, recording: Path, text_path: Path, takes: int) -> calibration.Calibration:
    text = calibration.sample_text(text_path)
    original = calibration.to_float(audio.decode_to_pcm(recording))
    total = calibration.pieces_to_render(tts, settings, text, takes)
    done = [0]
    tty = sys.stdout.isatty()

    def piece() -> None:
        done[0] += 1
        if tty:
            typer.echo(f"\r    reading the sample in the cloned voice: {done[0]}/{total}", nl=False)

    typer.echo(f"Reading the text of {recording.name} in the voice '{settings.voice}', {takes} time(s)...")
    result = calibration.calibrate(tts, settings, original, text, takes, piece)
    if tty:
        typer.echo("\r" + " " * 70 + "\r", nl=False)
    return result


def _calibrate_if_needed(tts, settings: Settings, config_path: Path, overrides: dict) -> Settings:
    """Part of 'build': calibrate once per recording, write the result to config.yaml, then carry on with it."""
    if not settings.voice:
        return settings
    recording_id = tts.cache_voice_id(settings.voice)
    profile = voice_profile(config_path, settings.voice)
    if profile.get("calibrated") and profile.get("recording") == recording_id:
        return settings  # already done for this recording
    recording = calibration.find_recording(settings.voice, calibration.default_voices_dir())
    text_path = calibration.default_text_path()
    if recording is None or not text_path.is_file():
        typer.secho(
            f"Not calibrating the voice '{settings.voice}': the original recording ({settings.voice}.m4a or similar in "
            f"voices/) or the text {text_path} is missing. Carrying on with the settings in config.yaml.",
            fg=typer.colors.YELLOW,
        )
        return settings
    typer.echo(f"The voice '{settings.voice}' has not been calibrated for this recording. Doing it now (once).")
    result = _run_calibration(tts, settings, recording, text_path, takes=2)
    typer.echo(calibration.report(result))
    try:
        save_voice_profile(config_path, settings.voice, result.profile(recording_id))
    except OSError as exc:  # e.g. config.yaml is mounted read-only
        typer.secho(f"Could not write {config_path} ({exc}). Using the numbers for this run only.", fg=typer.colors.YELLOW)
        return replace(settings, **{k: getattr(result, k) for k in ("rate", "pause_sentence", "pause_paragraph")})
    typer.echo(f"Saved to {config_path.name}. It is not done again for this recording.\n")
    return load_settings(config_path, overrides)


@app.command(name="calibrate")
@_handle_errors
def calibrate_cmd(
    voice: VoiceOpt = None,
    takes: Annotated[int, typer.Option(help="How many times the sample is read. The results are averaged.")] = 2,
    text: Annotated[Optional[Path], typer.Option(help="The text the person read. Default: docs/voice-sample.md.")] = None,
    recording: Annotated[
        Optional[Path], typer.Option(help="The original recording. Default: voices/<voice>.m4a (or another audio format).")
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Calibrate again even if this recording was calibrated before.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show the result without writing it to config.yaml.")] = False,
    config: ConfigOpt = None,
    provider: ProviderOpt = None,
    verbose: VerboseOpt = False,
) -> None:
    """Compare the cloned voice with the recording it was cloned from and set its speed and pauses to match."""
    _setup_logging(None, verbose)
    config_path = config if config is not None else find_config(Path("."))
    if config_path is None or not config_path.is_file():
        raise ConfigError("No config.yaml found. Run this from the project folder, or give --config.")
    settings = load_settings(config_path, {"voice": voice, "provider": provider})
    if not settings.voice:
        raise ConfigError("Name the voice: --voice mom, or set 'voice:' in config.yaml.")
    tts = create_provider(settings.provider)
    if not getattr(tts, "calibratable", False):
        raise ConfigError(f"The provider '{settings.provider}' cannot be calibrated.")
    recording_id = tts.cache_voice_id(settings.voice)
    profile = voice_profile(config_path, settings.voice)
    if profile.get("calibrated") and profile.get("recording") == recording_id and not force:
        typer.echo(f"The voice '{settings.voice}' is already calibrated for this recording. Use --force to do it again.")
        return
    recording_path = recording or calibration.find_recording(settings.voice, calibration.default_voices_dir())
    if recording_path is None:
        raise ConfigError(
            f"The original recording of '{settings.voice}' was not found in {calibration.default_voices_dir()}. "
            "Give it with --recording."
        )
    result = _run_calibration(tts, settings, recording_path, text or calibration.default_text_path(), takes)
    typer.echo(calibration.report(result))
    if dry_run:
        typer.echo("\nDry run: config.yaml was not changed.")
        return
    save_voice_profile(config_path, settings.voice, result.profile(recording_id))
    typer.echo(f"\nSaved to {config_path.name} under 'voices: {settings.voice}'. A later build uses these numbers.")


@app.command()
@_handle_errors
def preview(
    book: BookArg,
    chapter: Annotated[int, typer.Option(help="Chapter number to take the excerpt from.")] = 1,
    paragraphs: Annotated[int, typer.Option(help="Number of paragraphs to read.")] = 3,
    voice: VoiceOpt = None,
    rate: RateOpt = None,
    provider: ProviderOpt = None,
    output: OutputOpt = Path("output"),
    config: ConfigOpt = None,
    pronunciations: PronOpt = None,
    refresh_text: RefreshOpt = False,
    verbose: VerboseOpt = False,
) -> None:
    """Create a short sample (preview.mp3) to test a voice before converting the whole book."""
    overrides = {"voice": voice, "rate": rate, "provider": provider}
    settings, entries, signature, out_dir = _context(book, output, config, pronunciations, overrides)
    _setup_logging(out_dir / "build.log", verbose)
    tts = create_provider(settings.provider)
    loaded = load_book(book, settings, out_dir / "text", refresh=refresh_text)
    typer.echo(_describe(settings))
    target = Pipeline(tts, settings, out_dir, entries, None, signature).preview(loaded, chapter, paragraphs)
    typer.echo(f"Preview written to {target}")


@app.command()
@_handle_errors
def chapters(
    book: BookArg,
    output: OutputOpt = Path("output"),
    config: ConfigOpt = None,
    refresh_text: RefreshOpt = False,
) -> None:
    """List the chapters found in a book. Also writes the editable text files."""
    settings, _entries, _sig, out_dir = _context(book, output, config, None, {})
    loaded = load_book(book, settings, out_dir / "text", refresh=refresh_text)
    typer.echo(f"{loaded.title}" + (f" - {loaded.author}" if loaded.author else ""))
    typer.echo(f"{'No.':>4}  {'Characters':>10}  Title")
    for chapter in loaded.chapters:
        typer.echo(f"{chapter.index:>4}  {len(chapter.text):>10,}  {chapter.title or '(no title)'}")
    typer.echo(f"\nEditable text: {out_dir / 'text'}")


@app.command(name="estimate")
@_handle_errors
def estimate_cmd(
    book: BookArg,
    rate: RateOpt = None,
    output: OutputOpt = Path("output"),
    config: ConfigOpt = None,
    pronunciations: PronOpt = None,
    refresh_text: RefreshOpt = False,
) -> None:
    """Show how many characters would be sent to the voice service and the approximate audio length."""
    settings, entries, _sig, out_dir = _context(book, output, config, pronunciations, {"rate": rate})
    loaded = load_book(book, settings, out_dir / "text", refresh=refresh_text)
    rows = estimate(loaded, settings, settings.max_chunk_chars, entries)
    total_chars = sum(chars for _, chars in rows)
    typer.echo(f"{'No.':>4}  {'Characters':>10}  {'Approx. length':>14}  Title")
    for chapter, chars in rows:
        seconds = chars / CHARS_PER_SECOND / settings.rate
        typer.echo(f"{chapter.index:>4}  {chars:>10,}  {_fmt_duration(seconds):>14}  {chapter.title or '(no title)'}")
    total_seconds = total_chars / CHARS_PER_SECOND / settings.rate
    typer.echo(f"\nTotal: {total_chars:,} characters, about {_fmt_duration(total_seconds)} of audio at rate {settings.rate}.")
    typer.echo("Compare the character total with your voice provider's current free allowance and prices.")


@app.command()
@_handle_errors
def voices(provider: ProviderOpt = None) -> None:
    """List the voices the voice server has (the recordings in voices/)."""
    settings = Settings() if provider is None else Settings(provider=provider)
    tts = create_provider(settings.provider)
    found = tts.list_voices()
    if not found:
        typer.echo("No voices found. Put a recording in the voices/ folder.")
        return
    for v in found:
        typer.echo(f"{v.name:<24} {v.description}")


# Optional feature: publish as a private podcast. To remove it, delete these lines and the publish/ package.
from types import SimpleNamespace  # noqa: E402

from .publish.cli import register as _register_publish  # noqa: E402

_register_publish(
    app,
    SimpleNamespace(
        handle_errors=_handle_errors,
        context=_context,
        setup_logging=_setup_logging,
        BookArg=BookArg,
        OutputOpt=OutputOpt,
        ConfigOpt=ConfigOpt,
        VerboseOpt=VerboseOpt,
    ),
)


if __name__ == "__main__":
    app()
