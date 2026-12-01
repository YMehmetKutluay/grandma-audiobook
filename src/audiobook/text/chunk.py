"""Split text into chunks that fit a TTS request, cutting at sentence boundaries."""

from __future__ import annotations

import re

_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])[\"')\]]*\s+")
_ENDS_SENTENCE_RE = re.compile(r"[.!?…][\"')\]»”’]*$")


def ends_sentence(chunk: str) -> bool:
    return bool(_ENDS_SENTENCE_RE.search(chunk.rstrip()))



def _split_sentences(paragraph: str) -> list[str]:
    sentences = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(paragraph):
        sentences.append(paragraph[start : match.end()].strip())
        start = match.end()
    tail = paragraph[start:].strip()
    if tail:
        sentences.append(tail)
    return [s for s in sentences if s]


def _split_long(sentence: str, limit: int) -> list[str]:
    """Split an over-long sentence at commas/semicolons, then at spaces. Never inside a word."""
    if len(sentence) <= limit:
        return [sentence]

    pieces: list[str] = []
    current = ""
    for fragment in re.split(r"(?<=[,;:])\s+", sentence):
        candidate = f"{current} {fragment}".strip()
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            pieces.append(current)
            current = ""
        if len(fragment) <= limit:
            current = fragment
            continue
        # Fragment itself is too long: break at spaces.
        for word in fragment.split(" "):
            candidate = f"{current} {word}".strip()
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    pieces.append(current)
                # A single "word" longer than the limit (should not happen in prose): hard cut as a last resort.
                while len(word) > limit:
                    pieces.append(word[:limit])
                    word = word[limit:]
                current = word
    if current:
        pieces.append(current)
    return pieces


def chunk_paragraph(paragraph: str, max_chars: int, one_sentence_per_chunk: bool = False) -> list[str]:
    """Split one paragraph into chunks of at most max_chars, merging short sentences together.

    With one_sentence_per_chunk, a chunk never contains the end of one sentence and the start of the next,
    so the caller can put a pause between sentences."""
    if max_chars < 50:
        raise ValueError("max_chars must be at least 50")
    paragraph = " ".join(paragraph.split())
    if not paragraph:
        return []

    chunks: list[str] = []
    current = ""
    for sentence in _split_sentences(paragraph):
        if one_sentence_per_chunk and current:
            chunks.append(current)
            current = ""
        for piece in _split_long(sentence, max_chars):
            candidate = f"{current} {piece}".strip()
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks
