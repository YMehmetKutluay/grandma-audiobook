"""User-defined pronunciation replacements.

File format (UTF-8), one entry per line:

    # comment
    Beethoven = Betoven
    NASA = nasa

Matching is for whole words and ignores case using Turkish rules.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import ConfigError
from .turkish import tr_lower, tr_upper

Pronunciations = list[tuple[re.Pattern[str], str]]

_WORD_CHARS = r"\wçğıöşüÇĞİÖŞÜ"


def pronunciations_from_mapping(mapping: dict[str, str]) -> Pronunciations:
    return [(_compile(word), replacement) for word, replacement in mapping.items() if word.strip()]


def load_pronunciations(path: Path | None) -> Pronunciations:
    if path is None or not path.is_file():
        return []
    entries: Pronunciations = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"{path}, line {number}: expected 'word = replacement'.")
        word, _, replacement = line.partition("=")
        word, replacement = word.strip(), replacement.strip()
        if not word:
            raise ConfigError(f"{path}, line {number}: the word to replace is empty.")
        entries.append((_compile(word), replacement))
    return entries


def _compile(word: str) -> re.Pattern[str]:
    # Case-insensitive with Turkish rules: i pairs with İ, and ı pairs with I.
    parts = []
    for ch in word:
        if ch.isalpha():
            lower, upper = tr_lower(ch), tr_upper(ch)
            parts.append(f"[{re.escape(lower)}{re.escape(upper)}]" if lower != upper else re.escape(ch))
        else:
            parts.append(re.escape(ch))
    return re.compile(rf"(?<![{_WORD_CHARS}])" + "".join(parts) + rf"(?![{_WORD_CHARS}])")


def apply_pronunciations(text: str, entries: Pronunciations) -> str:
    for pattern, replacement in entries:
        text = pattern.sub(lambda _m, r=replacement: r, text)
    return text
