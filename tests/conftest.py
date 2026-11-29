import fitz
import pytest
from ebooklib import epub

PARAGRAPH = (
    "Bu, deneme kitabının bir paragrafıdır. Cümleler uzun olmalı ki bölüm yeterince büyük olsun ve "
    "birleştirilmesin. Sayılar da var: 1453 yılında İstanbul fethedildi. "
)


def _html(title, paragraphs):
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return f"<html><body><h1>{title}</h1>{body}</body></html>"


@pytest.fixture
def sample_epub(tmp_path):
    book = epub.EpubBook()
    book.set_identifier("test-id")
    book.set_title("Test Kitabı")
    book.set_language("tr")
    book.add_author("Yazar Adı")

    cover = epub.EpubHtml(title="Cover", file_name="cover.xhtml", lang="tr")
    cover.content = "<html><body><h1>Test Kitabı</h1><p>Yazar Adı</p></body></html>"

    chapters = []
    for number, title in enumerate(["Başlangıç", "Orta Kısım", "Son"], start=1):
        item = epub.EpubHtml(title=title, file_name=f"chap{number}.xhtml", lang="tr")
        item.content = _html(title, [PARAGRAPH * 3 + f"<sup>{n}</sup>" for n in range(1, 4)])
        chapters.append(item)

    dedication = epub.EpubHtml(title="Ithaf", file_name="chap4.xhtml", lang="tr")
    dedication.content = _html("İthaf", ["Anneannem için, sevgiyle. Bu kitap onun için hazırlandı, çünkü okumayı çok severdi."])

    for item in [cover, *chapters, dedication]:
        book.add_item(item)
    book.toc = tuple(chapters)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", cover, *chapters, dedication]

    path = tmp_path / "test.epub"
    epub.write_epub(str(path), book)
    return path


def _make_pdf(path, with_outline):
    doc = fitz.open()
    chapter_texts = {
        1: ["Chapter 1", "The first paragraph of the first chapter is here and it is rather long to make sure that "
            "the extraction has enough text to work with on every page of this test file.",
            "A second paragraph continues with a hyphen-\nated word that should be joined, ya-\nzar is split."],
        2: ["The third page continues the first chapter with another reasonably long paragraph of ordinary text "
            "so that the average characters per page stays above the scanned threshold."],
        3: ["Chapter 2", "The second chapter begins here with a paragraph that is also quite long and ordinary, "
            "just like the paragraphs before it, so extraction has plenty to read."],
        4: ["The last page ends the second chapter with one more sentence of ordinary running text for the test."],
    }
    for number in range(1, 5):
        page = doc.new_page()
        page.insert_text((72, 30), "Test Book Running Header", fontsize=9)
        page.insert_text((300, 820), str(number), fontsize=9)
        y = 120
        for paragraph in chapter_texts[number]:
            rect = fitz.Rect(72, y, 520, y + 120)
            page.insert_textbox(rect, paragraph, fontsize=11)
            y += 140
    if with_outline:
        doc.set_toc([[1, "Chapter 1", 1], [1, "Chapter 2", 3]])
    doc.set_metadata({"title": "PDF Test", "author": "Some Author"})
    doc.save(str(path))
    doc.close()


@pytest.fixture
def sample_pdf(tmp_path):
    path = tmp_path / "sample.pdf"
    _make_pdf(path, with_outline=False)
    return path


@pytest.fixture
def sample_pdf_outline(tmp_path):
    path = tmp_path / "outline.pdf"
    _make_pdf(path, with_outline=True)
    return path


@pytest.fixture
def scanned_pdf(tmp_path):
    doc = fitz.open()
    for _ in range(3):
        doc.new_page()
    path = tmp_path / "scanned.pdf"
    doc.save(str(path))
    doc.close()
    return path
