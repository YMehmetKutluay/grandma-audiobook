"""File and folder names that are readable on an iPhone, keep Turkish letters and are safe on every OS."""

from __future__ import annotations

import re
import unicodedata

_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
MAX_TITLE_LENGTH = 80


def safe_name(text: str, max_length: int = MAX_TITLE_LENGTH) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _FORBIDDEN.sub("", text)
    text = " ".join(text.split()).strip(" .")
    if len(text) > max_length:
        text = text[:max_length].rsplit(" ", 1)[0].strip(" .,;:-") or text[:max_length]
    return text


def chapter_title(index: int, title: str) -> str:
    return title.strip() or f"Bölüm {index}"


def chapter_filename(index: int, title: str, total: int, part: int | None = None, parts: int | None = None) -> str:
    width = max(2, len(str(total)))
    name = safe_name(chapter_title(index, title)) or f"Bölüm {index}"
    # Part numbers are zero-padded so "(02 of 12)" sorts before "(10 of 12)".
    pad = len(str(parts)) if parts else 1
    suffix = f" ({part:0{pad}d} of {parts})" if part and parts and parts > 1 else ""
    return f"{index:0{width}d} - {name}{suffix}.mp3"


def book_slug(name: str) -> str:
    slug = safe_name(name, max_length=60).replace(" ", "-")
    return slug or "book"
