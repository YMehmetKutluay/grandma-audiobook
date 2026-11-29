"""Text-based PDF reader (no OCR)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # older PyMuPDF versions only provide the "fitz" name
    import fitz  # type: ignore[no-redef]

from ..errors import BookReadError, ProtectedBookError, ScannedPdfError
from ..model import Book, Chapter
from ..text.clean import clean_text
from ..text.turkish import tr_lower

_MARGIN_FRACTION = 0.08  # top/bottom part of the page searched for headers and footers
_MIN_CHARS_PER_PAGE = 50  # below this average the PDF is treated as scanned
_PAGE_NUMBER_RE = re.compile(r"^\s*[-–—]?\s*(\d{1,4}|[ivxlcdm]{1,6})\s*[-–—]?\s*$", re.I)
_SENTENCE_END = tuple('.!?…:"”»)\'')

_HEADING_PATTERNS = [
    re.compile(r"^\s*(bölüm|kısım|kitap|chapter|part)\s+([0-9]+|[ivxlc]+|\w+)\b.{0,60}$", re.I),
    re.compile(r"^\s*\w+\s+(bölüm|kısım)\s*$", re.I),
]


@dataclass
class _Paragraph:
    page: int  # 1-based
    text: str


def _normalize_margin_text(text: str) -> str:
    return re.sub(r"\d+", "", " ".join(text.split())).strip().lower()


def _join_lines(block_text: str) -> str:
    """Join the lines of one text block into a paragraph, removing end-of-line hyphenation."""
    lines = [ln.strip() for ln in block_text.splitlines() if ln.strip()]
    out = ""
    for line in lines:
        if not out:
            out = line
        elif out.endswith("-") and len(out) > 1 and out[-2].isalpha() and line[:1].islower():
            out = out[:-1] + line  # "ya-" + "zar" -> "yazar"
        else:
            out = f"{out} {line}"
    return out


def _extract_paragraphs(doc: fitz.Document) -> list[_Paragraph]:
    pages = []
    margin_counts: Counter[str] = Counter()
    for page in doc:
        height = page.rect.height
        blocks = []
        for x0, y0, x1, y1, text, _no, block_type in page.get_text("blocks", sort=True):
            if block_type != 0 or not text.strip():
                continue
            in_margin = y1 < height * _MARGIN_FRACTION or y0 > height * (1 - _MARGIN_FRACTION)
            blocks.append((text, in_margin))
            if in_margin:
                margin_counts[_normalize_margin_text(text)] += 1
        pages.append(blocks)

    repeat_threshold = max(3, int(len(doc) * 0.3))
    repeated = {key for key, count in margin_counts.items() if key and count >= repeat_threshold}

    paragraphs: list[_Paragraph] = []
    for page_no, blocks in enumerate(pages, start=1):
        for text, in_margin in blocks:
            if in_margin:
                if _normalize_margin_text(text) in repeated or _PAGE_NUMBER_RE.match(text):
                    continue
            joined = _join_lines(text)
            if not joined:
                continue
            previous = paragraphs[-1] if paragraphs else None
            # A paragraph continuing across a block or page break starts in lowercase and
            # the previous one did not end a sentence.
            if previous and not previous.text.endswith(_SENTENCE_END) and joined[:1].islower():
                previous.text = f"{previous.text} {joined}"
            else:
                paragraphs.append(_Paragraph(page_no, joined))
    return paragraphs


def _matches_heading(text: str) -> bool:
    return len(text) <= 80 and any(p.match(text) for p in _HEADING_PATTERNS)


def _chapters_from_outline(doc: fitz.Document, paragraphs: list[_Paragraph]) -> list[tuple[str, list[_Paragraph]]] | None:
    toc = doc.get_toc()
    if not toc:
        return None
    top_level = min(level for level, _, _ in toc)
    entries = [(title.strip(), page) for level, title, page in toc if level == top_level and page > 0]
    if len(entries) < 2:
        return None

    starts: list[int] = []
    for title, page in entries:
        first_on_or_after = next((i for i, p in enumerate(paragraphs) if p.page >= page), len(paragraphs))
        wanted = tr_lower(" ".join(title.split()))
        start = first_on_or_after
        for i in range(first_on_or_after, len(paragraphs)):
            if paragraphs[i].page != page:
                break
            if tr_lower(paragraphs[i].text).startswith(wanted):
                start = i
                break
        starts.append(max(start, starts[-1] if starts else 0))

    result: list[tuple[str, list[_Paragraph]]] = []
    if starts[0] > 0:
        front = paragraphs[: starts[0]]
        if sum(len(p.text) for p in front) > 3000:  # substantial front matter (preface etc.) is kept
            result.append(("", front))
    for i, (title, _page) in enumerate(entries):
        end = starts[i + 1] if i + 1 < len(starts) else len(paragraphs)
        body = paragraphs[starts[i] : end]
        # Drop the heading paragraph itself when it repeats the title.
        if body and tr_lower(body[0].text).startswith(tr_lower(" ".join(title.split()))) and len(body[0].text) <= len(title) + 20:
            body = body[1:]
        result.append((title, body))
    return result


def _chapters_from_headings(paragraphs: list[_Paragraph]) -> list[tuple[str, list[_Paragraph]]] | None:
    heading_indexes = [i for i, p in enumerate(paragraphs) if _matches_heading(p.text)]
    if len(heading_indexes) < 2:
        return None
    result: list[tuple[str, list[_Paragraph]]] = []
    if heading_indexes[0] > 0:
        front = paragraphs[: heading_indexes[0]]
        if sum(len(p.text) for p in front) > 3000:
            result.append(("", front))
    for n, start in enumerate(heading_indexes):
        end = heading_indexes[n + 1] if n + 1 < len(heading_indexes) else len(paragraphs)
        result.append((paragraphs[start].text, paragraphs[start + 1 : end]))
    return result


def _chapters_by_size(paragraphs: list[_Paragraph], part_chars: int) -> list[tuple[str, list[_Paragraph]]]:
    parts: list[list[_Paragraph]] = [[]]
    size = 0
    for p in paragraphs:
        if size >= part_chars and parts[-1]:
            parts.append([])
            size = 0
        parts[-1].append(p)
        size += len(p.text)
    return [("", part) for part in parts if part]


def read_pdf(path: Path, pdf_part_chars: int = 30000) -> Book:
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise BookReadError(f"Cannot read '{path.name}' as a PDF: {exc}") from exc

    with doc:
        if doc.needs_pass:
            raise ProtectedBookError(f"'{path.name}' is password-protected. A DRM-free, unlocked PDF is required.")
        if len(doc) == 0:
            raise BookReadError(f"'{path.name}' has no pages.")

        paragraphs = _extract_paragraphs(doc)
        total_chars = sum(len(p.text) for p in paragraphs)
        if total_chars < _MIN_CHARS_PER_PAGE * len(doc):
            raise ScannedPdfError(
                f"'{path.name}' contains little or no selectable text. It looks like a scanned PDF, "
                "which is not supported (it would need OCR). Use a text-based PDF or an EPUB."
            )
        for p in paragraphs:
            p.text = clean_text(p.text)
        paragraphs = [p for p in paragraphs if p.text]

        groups = (
            _chapters_from_outline(doc, paragraphs)
            or _chapters_from_headings(paragraphs)
            or _chapters_by_size(paragraphs, pdf_part_chars)
        )
        metadata = doc.metadata or {}

    groups = [(title, body) for title, body in groups if body]
    if not groups:
        raise BookReadError(f"No readable text found in '{path.name}'.")
    chapters = [
        Chapter(index=i, title=clean_text(title), text="\n\n".join(p.text for p in body))
        for i, (title, body) in enumerate(groups, start=1)
    ]
    return Book(
        title=(metadata.get("title") or "").strip() or path.stem,
        author=(metadata.get("author") or "").strip(),
        cover=None,
        chapters=chapters,
    )
