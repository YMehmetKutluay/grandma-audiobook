"""Remove artifacts that should not be read aloud."""

from __future__ import annotations

import re
import unicodedata

_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUPERSCRIPT_RE = re.compile(f"[{_SUPERSCRIPTS}]+")
# Bracketed footnote markers such as [1], [12], (*) or [*]
_BRACKET_NOTE_RE = re.compile(r"\s?\[\s*(?:\d{1,3}|\*+)\s*\]|\s?\(\s*\*+\s*\)")
# A digit glued to the end of a word right before punctuation or a space: "söz1." -> "söz."
# Only applied to lowercase Turkish letters followed by 1-2 digits and then sentence punctuation,
# so ordinary numbers and "2. Dünya" are left alone.
_GLUED_NOTE_RE = re.compile(r"(?<=[a-zçğıöşü])\d{1,2}(?=[.,;:!?…](?:\s|$))")
_WHITESPACE_RE = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]+")

_REPLACEMENTS = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "«": '"',
    "»": '"',
    "\u00ad": "",  # soft hyphen
    "\ufeff": "",
}


def clean_text(text: str) -> str:
    """Return text with markers, odd whitespace and typographic characters cleaned up.

    Paragraph breaks (blank lines) are preserved.
    """
    text = unicodedata.normalize("NFC", text)
    for old, new in _REPLACEMENTS.items():
        text = text.replace(old, new)
    text = _SUPERSCRIPT_RE.sub("", text)
    text = _BRACKET_NOTE_RE.sub("", text)
    text = _GLUED_NOTE_RE.sub("", text)

    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        # Dialogue dash at the start of a paragraph is a typographic marker, not a pause.
        block = re.sub(r"^\s*[\-\u2013\u2014]\s*", "", block)
        block = block.replace("\u2013", ", ").replace("\u2014", ", ")
        block = _WHITESPACE_RE.sub(" ", block.replace("\n", " ").replace("\r", " "))
        block = re.sub(r"\s+([,.;:!?])", r"\1", block)
        block = re.sub(r",\s*,", ",", block)
        block = block.strip()
        if block:
            paragraphs.append(block)
    return "\n\n".join(paragraphs)
