"""Settings. Precedence: built-in defaults < config file (config.yaml) < the calibrated entry of the voice < command-line flags."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError

CONFIG_FILE_NAMES = ("config.yaml", "config.yml", "config.toml")
_NON_SETTING_KEYS = {"pronunciations", "voices"}
# What a calibrated voice may override, see calibrate.py.
_PROFILE_SETTINGS = ("rate", "pause_sentence", "pause_paragraph")


@dataclass(frozen=True)
class Settings:
    provider: str = "xtts"  # "xtts" (a cloned voice) or "fake" (silent, for tests)
    voice: str = ""  # name of a recording in voices/, e.g. "mom" for voices/mom.wav
    rate: float = 1.0  # speaking speed, 0.5 - 2.0
    intro: bool = True
    max_part_minutes: float | None = None  # None = one file per chapter
    max_chunk_chars: int = 2000
    bitrate: str = "64k"
    min_chapter_chars: int = 1200  # EPUB sections shorter than this merge into the previous chapter
    pdf_part_chars: int = 30000  # PDF without detectable chapters is split into parts of about this size
    pause_paragraph: float = 0.6  # seconds of silence between paragraphs
    pause_title: float = 1.0  # seconds of silence after a chapter title
    pause_scene_break: float = 1.8  # seconds of silence for a scene break such as "* * *"
    soften_future_verbs: bool = False  # read a sentence-final -acak/-ecek verb as it is spoken (olacak -> olucak)
    soften_present_verbs: bool = False  # read a sentence-final -yor verb as it is spoken (geliyor -> geliyo)
    pause_sentence: float = 0.0  # seconds of silence after each sentence; 0 = off (sentences are merged into one request)
    calibrated: bool = False  # the settings of this voice come from the 'voices:' entry written by 'calibrate'


_PAUSE_FIELDS = ("pause_paragraph", "pause_title", "pause_scene_break", "pause_sentence")
_MAX_PAUSE = 10.0


def find_config(directory: Path) -> Path | None:
    """The first config file found in a directory, preferring YAML."""
    for name in CONFIG_FILE_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def read_config_file(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    suffix = path.suffix.lower()
    try:
        if suffix in (".yaml", ".yml"):
            data = yaml.safe_load(text)
        elif suffix == ".toml":
            data = tomllib.loads(text)
        else:
            raise ConfigError(f"Unsupported config file type '{path.suffix}'. Use .yaml or .toml.")
    except (yaml.YAMLError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Cannot parse {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain 'setting: value' lines.")
    return data


def _check_type(name: str, value: Any, default: Any) -> Any:
    """Reject values of the wrong kind with a message that names the setting."""
    if value is None:
        return None
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"Setting '{name}' must be true or false, not {value!r}.")
    elif isinstance(default, str):
        if not isinstance(value, str):
            raise ConfigError(f"Setting '{name}' must be text, not {value!r}.")
    elif isinstance(default, (int, float)) or default is None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"Setting '{name}' must be a number, not {value!r}.")
        if isinstance(default, float) or name == "max_part_minutes":
            return float(value)
        if not float(value).is_integer():  # the remaining numeric settings count things
            raise ConfigError(f"Setting '{name}' must be a whole number, not {value!r}.")
        return int(value)
    return value


def load_settings(config_path: Path | None, overrides: dict[str, Any] | None = None) -> Settings:
    defaults = Settings()
    settings = defaults
    known = {f.name for f in fields(Settings)}

    if config_path is not None and config_path.is_file():
        data = read_config_file(config_path)
        unknown = set(data) - known - _NON_SETTING_KEYS
        if unknown:
            raise ConfigError(
                f"Unknown setting(s) in {config_path}: {', '.join(sorted(unknown))}. "
                f"Valid settings: {', '.join(sorted(known | _NON_SETTING_KEYS))}."
            )
        values = {}
        for key, value in data.items():
            if key in _NON_SETTING_KEYS or value is None:
                continue  # an empty value means "use the default"
            values[key] = _check_type(key, value, getattr(defaults, key))
        settings = replace(settings, **values)
        # The calibrated entry of the voice in use (a --voice given on the command line counts) wins over the top-level values.
        voice = (overrides or {}).get("voice") or settings.voice
        profile = _profiles(data, config_path).get(voice) or {}
        if profile.get("calibrated"):
            from_profile = {
                name: _check_type(f"voices.{voice}.{name}", profile[name], getattr(defaults, name))
                for name in _PROFILE_SETTINGS
                if profile.get(name) is not None
            }
            settings = replace(settings, calibrated=True, **from_profile)

    if overrides:
        clean = {k: v for k, v in overrides.items() if v is not None and k in known}
        settings = replace(settings, **clean)

    if not 0.5 <= settings.rate <= 2.0:
        raise ConfigError("Setting 'rate' (speaking speed) must be between 0.5 and 2.0. 1.0 is normal speed.")
    for name in _PAUSE_FIELDS:
        if not 0 <= getattr(settings, name) <= _MAX_PAUSE:
            raise ConfigError(f"Setting '{name}' must be between 0 and {_MAX_PAUSE:g} seconds.")
    if settings.max_part_minutes is not None and settings.max_part_minutes <= 0:
        raise ConfigError("Setting 'max_part_minutes' must be greater than 0 (or empty for no splitting).")
    return settings


def load_inline_pronunciations(config_path: Path | None) -> dict[str, str]:
    """The optional 'pronunciations:' section of the config file: {word: how it should sound}."""
    if config_path is None or not config_path.is_file():
        return {}
    section = read_config_file(config_path).get("pronunciations")
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise ConfigError(f"'pronunciations' in {config_path} must be a list of 'word: replacement' lines.")
    return {str(word): "" if replacement is None else str(replacement) for word, replacement in section.items()}


# --- calibrated voices ---------------------------------------------------------------------------------------
# 'calibrate' writes one entry per voice into the 'voices:' section at the end of config.yaml:
#   voices:
#     mom:
#       calibrated: true
#       recording: mom@3fa9c1d2e4-c28    (which recording and voice setup the numbers belong to)
#       rate: 0.9
#       pause_sentence: 0.3
#       pause_paragraph: 0.6
_VOICES_HEADER = (
    "# ---------------------------------------------------------------- Calibrated voices\n"
    "# Written by the 'calibrate' command, one entry per voice. They win over the settings above for that voice.\n"
    "# Delete an entry to calibrate that voice again.\n"
)


def _profiles(data: dict[str, Any], config_path: Path) -> dict[str, dict[str, Any]]:
    section = data.get("voices")
    if section is None:
        return {}
    if not isinstance(section, dict) or not all(isinstance(v, dict) for v in section.values()):
        raise ConfigError(f"'voices' in {config_path} must list voices with settings under each name.")
    return section


def voice_profile(config_path: Path | None, voice: str) -> dict[str, Any]:
    """The calibrated entry of a voice in the config file, or an empty dict."""
    if config_path is None or not config_path.is_file() or config_path.suffix.lower() not in (".yaml", ".yml"):
        return {}
    return dict(_profiles(read_config_file(config_path), config_path).get(voice) or {})


def _replace_voices_block(text: str, block: str) -> str:
    """Put the block in place of the existing 'voices:' section, or at the end of the file. Comments elsewhere stay."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.startswith("voices:")), None)
    if start is None:
        return text.rstrip("\n") + "\n\n" + block
    # The header comment lines directly above 'voices:' belong to the block.
    while start > 0 and lines[start - 1].startswith("#") and re.match(r"# -{10,} Calibrated voices|# (Written by|Delete an)", lines[start - 1]):
        start -= 1
    end = next((i for i, line in enumerate(lines) if i > start and line.startswith("voices:")), start)
    end += 1
    while end < len(lines) and (not lines[end].strip() or lines[end][0] in " \t"):
        end += 1
    while end > start and not lines[end - 1].strip():  # keep the blank line(s) before whatever follows
        end -= 1
    tail = "".join(lines[end:])
    return "".join(lines[:start]) + block + ("\n" + tail.lstrip("\n") if tail.strip() else "")


def save_voice_profile(config_path: Path, voice: str, profile: dict[str, Any]) -> None:
    """Write the calibrated entry of a voice into config.yaml and leave the rest of the file, comments included, as it was.

    The file is rewritten in place (not replaced), so it also works when only this one file is mounted into Docker.
    """
    if config_path.suffix.lower() not in (".yaml", ".yml"):
        raise ConfigError("The calibrated settings can only be saved in a config.yaml file.")
    text = config_path.read_text(encoding="utf-8")
    profiles = dict(_profiles(read_config_file(config_path), config_path))
    profiles[voice] = profile
    body = yaml.safe_dump({"voices": profiles}, sort_keys=False, allow_unicode=True, default_flow_style=False)
    config_path.write_text(_replace_voices_block(text, _VOICES_HEADER + body), encoding="utf-8")
