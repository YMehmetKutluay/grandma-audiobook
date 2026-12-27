"""Settings. Precedence: built-in defaults < config file (config.yaml) < command-line flags."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError

CONFIG_FILE_NAMES = ("config.yaml", "config.yml", "config.toml")
_NON_SETTING_KEYS = {"pronunciations"}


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
