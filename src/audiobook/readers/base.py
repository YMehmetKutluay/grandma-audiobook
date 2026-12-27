"""Format dispatch and the editable chapter text files in <output>/<book>/text/."""

from __future__ import annotations

from pathlib import Path

from ..config import Settings
from ..cover import load_cover
from ..errors import BookReadError, UnsupportedFormatError
from ..model import Book, Chapter
from .epub import read_epub
from .pdf import read_pdf


def read_book(path: Path, settings: Settings) -> Book:
    if not path.is_file():
        raise BookReadError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".epub":
        return read_epub(path, min_chapter_chars=settings.min_chapter_chars)
    if suffix == ".pdf":
        return read_pdf(path, pdf_part_chars=settings.pdf_part_chars)
    raise UnsupportedFormatError(f"Unsupported file type '{path.suffix}'. Supported formats: .epub, .pdf")


def _chapter_file(text_dir: Path, index: int) -> Path:
    return text_dir / f"{index:03d}.txt"


def _write_chapter(path: Path, chapter: Chapter) -> None:
    path.write_text(f"# {chapter.title}\n\n{chapter.text}\n", encoding="utf-8")


def _parse_chapter(path: Path, index: int) -> Chapter:
    raw = path.read_text(encoding="utf-8")
    first, _, rest = raw.partition("\n")
    first = first.strip().lstrip("\ufeff").strip()  # a stray space or byte-order mark before the "#" must not lose the title
    if first.startswith("#"):
        title = first[1:].strip()
        body = rest
    else:  # user removed the title line
        title, body = "", raw
    paragraphs = [" ".join(p.split()) for p in body.split("\n\n")]
    return Chapter(index=index, title=title, text="\n\n".join(p for p in paragraphs if p))


def load_book(path: Path, settings: Settings, text_dir: Path, refresh: bool = False) -> Book:
    """Read the book, then use (or create) the editable text files.

    Existing files in text_dir take precedence over freshly extracted text, so manual fixes survive.
    Pass refresh=True to overwrite them with a new extraction.
    """
    book = read_book(path, settings)
    book.cover = load_cover(path) or book.cover  # a picture next to the book wins over the one inside it
    text_dir.mkdir(parents=True, exist_ok=True)
    for chapter in book.chapters:
        target = _chapter_file(text_dir, chapter.index)
        if target.exists() and not refresh:
            edited = _parse_chapter(target, chapter.index)
            chapter.title, chapter.text = edited.title, edited.text
        else:
            _write_chapter(target, chapter)
    return book
