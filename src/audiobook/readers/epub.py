"""EPUB reader."""

from __future__ import annotations

import re
import warnings
import zipfile
from pathlib import Path

import ebooklib
from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)  # EPUB pages are XHTML; the HTML parser is fine
from ebooklib import epub

from ..errors import BookReadError, ProtectedBookError
from ..model import Book, Chapter
from ..text.clean import clean_text

# Encryption methods that only obfuscate embedded fonts. Anything else means the content is DRM-protected.
_FONT_OBFUSCATION = {
    "http://www.idpf.org/2008/embedding",
    "http://ns.adobe.com/pdf/enc#RC",
}
_SKIP_NAME_RE = re.compile(r"(^|[/_\-.])(cover|toc|nav|copyright|titlepage|title_page|colophon|imprint)(?=$|[/_\-.\d])", re.I)
_LEAF_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dt", "dd", "pre", "figcaption", "td", "th"}
_CONTAINER_TAGS = {"div", "section", "article", "blockquote", "body", "ul", "ol", "dl", "table", "tbody", "tr", "main", "aside"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_MIN_SECTION_CHARS = 60  # sections with less text than this are not reading content


def _check_protection(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "META-INF/rights.xml" in names:
                raise ProtectedBookError(
                    f"'{path.name}' is DRM-protected (it contains license information). "
                    "This tool needs a DRM-free EPUB and does not remove protection."
                )
            if "META-INF/encryption.xml" in names:
                xml = archive.read("META-INF/encryption.xml").decode("utf-8", errors="ignore")
                algorithms = set(re.findall(r'Algorithm="([^"]+)"', xml))
                content_algorithms = {a for a in algorithms if a not in _FONT_OBFUSCATION and "xmlenc#sha" not in a}
                if content_algorithms:
                    raise ProtectedBookError(
                        f"'{path.name}' is DRM-protected (its content is encrypted). "
                        "This tool needs a DRM-free EPUB and does not remove protection."
                    )
    except zipfile.BadZipFile as exc:
        raise BookReadError(f"'{path.name}' is not a valid EPUB file.") from exc


def _has_block_children(tag: Tag) -> bool:
    return any(isinstance(d, Tag) and d.name in _LEAF_TAGS | _CONTAINER_TAGS for d in tag.descendants)


def _collect(node: Tag, out: list[tuple[str, str]]) -> None:
    """Collect (tag_name, text) pairs for reading blocks, in document order."""
    for child in node.children:
        if isinstance(child, NavigableString):
            stray = " ".join(str(child).split())
            if stray:
                out.append(("text", stray))
            continue
        if not isinstance(child, Tag):
            continue
        if child.name in ("script", "style", "nav", "sup"):
            # <sup> holds footnote markers in most EPUBs.
            continue
        if child.name in _LEAF_TAGS:
            for sup in child.find_all("sup"):
                sup.decompose()
            text = " ".join(child.get_text(" ").split())
            if text:
                out.append((child.name, text))
        elif child.name in _CONTAINER_TAGS:
            if _has_block_children(child):
                _collect(child, out)
            else:
                text = " ".join(child.get_text(" ").split())
                if text:
                    out.append(("text", text))
        else:  # inline element sitting directly under a container
            text = " ".join(child.get_text(" ").split())
            if text:
                out.append(("text", text))


def _metadata(book: epub.EpubBook, key: str, default: str) -> str:
    values = book.get_metadata("DC", key)
    if values and values[0] and values[0][0]:
        return str(values[0][0]).strip()
    return default


def _cover(book: epub.EpubBook) -> bytes | None:
    for item in book.get_items_of_type(ebooklib.ITEM_COVER):
        return item.get_content()
    for _, attrs in book.get_metadata("OPF", "cover") or []:
        item = book.get_item_with_id(attrs.get("content", ""))
        if item is not None:
            return item.get_content()
    return None


def read_epub(path: Path, min_chapter_chars: int = 1200) -> Book:
    _check_protection(path)
    try:
        book = epub.read_epub(str(path), options={"ignore_ncx": True})
    except Exception as exc:  # ebooklib raises many different exception types
        raise BookReadError(f"Cannot read '{path.name}' as an EPUB: {exc}") from exc

    sections: list[tuple[str, list[str]]] = []  # (title, paragraphs)
    for item_id, _linear in book.spine:
        item = book.get_item_with_id(item_id)
        if item is None or item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        if isinstance(item, epub.EpubNav) or "nav" in (getattr(item, "properties", None) or []):
            continue
        if _SKIP_NAME_RE.search(item.get_name()) or _SKIP_NAME_RE.search(item_id or ""):
            continue

        soup = BeautifulSoup(item.get_content(), "lxml")
        body = soup.body or soup
        blocks: list[tuple[str, str]] = []
        _collect(body, blocks)
        if not blocks:
            continue

        title = ""
        if blocks[0][0] in _HEADINGS:
            title = blocks[0][1]
            blocks = blocks[1:]
        paragraphs = [clean_text(text) for _, text in blocks]
        paragraphs = [p for p in paragraphs if p]
        title = clean_text(title)
        if sum(len(p) for p in paragraphs) + len(title) < _MIN_SECTION_CHARS:
            continue
        sections.append((title, paragraphs))

    if not sections:
        raise BookReadError(f"No readable text found in '{path.name}'.")

    # Merge short sections into the previous chapter so we don't produce many tiny audio files.
    merged: list[tuple[str, list[str]]] = []
    for title, paragraphs in sections:
        size = sum(len(p) for p in paragraphs)
        if merged and size < min_chapter_chars:
            prev_title, prev_paragraphs = merged[-1]
            if title:
                prev_paragraphs.append(title)
            prev_paragraphs.extend(paragraphs)
        else:
            merged.append((title, list(paragraphs)))

    chapters = [Chapter(index=i, title=t, text="\n\n".join(ps)) for i, (t, ps) in enumerate(merged, start=1)]
    return Book(
        title=_metadata(book, "title", path.stem),
        author=_metadata(book, "creator", ""),
        cover=_cover(book),
        chapters=chapters,
    )
