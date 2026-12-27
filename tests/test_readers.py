import zipfile

import pytest

from audiobook.config import Settings
from audiobook.errors import BookReadError, ProtectedBookError, ScannedPdfError, UnsupportedFormatError
from audiobook.readers import load_book, read_book

SETTINGS = Settings()


def test_epub_chapters_and_metadata(sample_epub):
    book = read_book(sample_epub, SETTINGS)
    assert book.title == "Test Kitabı"
    assert book.author == "Yazar Adı"
    # cover page and nav skipped; the short dedication merged into the last chapter
    assert [c.title for c in book.chapters] == ["Başlangıç", "Orta Kısım", "Son"]
    assert [c.index for c in book.chapters] == [1, 2, 3]
    assert "Anneannem için" in book.chapters[-1].text
    assert "Test Kitabı" not in book.chapters[0].text
    # headings are removed from the body (they are announced separately), footnote <sup> removed
    assert "Başlangıç" not in book.chapters[0].text
    assert book.chapters[0].text.count("\n\n") == 2


def test_epub_drm_is_rejected(sample_epub, tmp_path):
    protected = tmp_path / "protected.epub"
    with zipfile.ZipFile(sample_epub) as src, zipfile.ZipFile(protected, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("META-INF/rights.xml", "<rights/>")
    with pytest.raises(ProtectedBookError, match="DRM"):
        read_book(protected, SETTINGS)


def test_epub_font_obfuscation_is_not_drm(sample_epub, tmp_path):
    fonts = tmp_path / "fonts.epub"
    xml = (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
        '<EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/></EncryptedData></encryption>'
    )
    with zipfile.ZipFile(sample_epub) as src, zipfile.ZipFile(fonts, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("META-INF/encryption.xml", xml)
    assert len(read_book(fonts, SETTINGS).chapters) == 3


def test_epub_content_encryption_is_drm(sample_epub, tmp_path):
    protected = tmp_path / "enc.epub"
    xml = (
        '<encryption><EncryptedData><EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
        "</EncryptedData></encryption>"
    )
    with zipfile.ZipFile(sample_epub) as src, zipfile.ZipFile(protected, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("META-INF/encryption.xml", xml)
    with pytest.raises(ProtectedBookError):
        read_book(protected, SETTINGS)


def test_invalid_files(tmp_path):
    bad = tmp_path / "bad.epub"
    bad.write_text("not a zip")
    with pytest.raises(BookReadError):
        read_book(bad, SETTINGS)
    mobi = tmp_path / "x.mobi"
    mobi.write_text("x")
    with pytest.raises(UnsupportedFormatError):
        read_book(mobi, SETTINGS)
    with pytest.raises(BookReadError, match="not found"):
        read_book(tmp_path / "missing.epub", SETTINGS)


def test_pdf_removes_headers_footers_and_hyphenation(sample_pdf):
    book = read_book(sample_pdf, SETTINGS)
    text = "\n".join(c.text for c in book.chapters)
    assert "Running Header" not in text
    assert "hyphenated" in text and "yazar is split" in text
    assert [c.title for c in book.chapters] == ["Chapter 1", "Chapter 2"]
    assert "third page continues" in book.chapters[0].text  # paragraph on page 2 stays in chapter 1
    assert "The second chapter begins" in book.chapters[1].text
    assert book.title == "PDF Test" and book.author == "Some Author"
    for chapter in book.chapters:
        assert not any(line.strip() in {"1", "2", "3", "4"} for line in chapter.text.split("\n\n"))


def test_pdf_outline_is_used(sample_pdf_outline):
    book = read_book(sample_pdf_outline, SETTINGS)
    assert [c.title for c in book.chapters] == ["Chapter 1", "Chapter 2"]
    assert "Chapter 2" not in book.chapters[1].text.split("\n\n")[0]
    assert "The last page ends" in book.chapters[1].text


def test_pdf_without_headings_is_split_by_size(tmp_path):
    # Remove heading detection by reading with a tiny part size from a PDF whose headings we ignore.
    import fitz

    plain = tmp_path / "plain.pdf"
    doc = fitz.open()
    for n in range(4):
        page = doc.new_page()
        for i in range(3):
            page.insert_textbox(
                fitz.Rect(72, 100 + i * 150, 520, 100 + i * 150 + 120),
                f"Paragraph {n}-{i}. " + "Ordinary running text without any headings at all. " * 3,
                fontsize=11,
            )
    doc.save(str(plain))
    doc.close()
    settings = Settings(pdf_part_chars=600)
    book = read_book(plain, settings)
    assert len(book.chapters) > 1
    assert all(c.title == "" for c in book.chapters)


def test_scanned_pdf_is_rejected(scanned_pdf):
    with pytest.raises(ScannedPdfError, match="OCR"):
        read_book(scanned_pdf, SETTINGS)


def test_edited_text_files_are_kept(sample_epub, tmp_path):
    text_dir = tmp_path / "text"
    book = load_book(sample_epub, SETTINGS, text_dir)
    first = text_dir / "001.txt"
    assert first.read_text(encoding="utf-8").startswith("# Başlangıç")
    first.write_text("# Yeni Başlık\n\nDüzeltilmiş paragraf.\n\nİkinci paragraf.\n", encoding="utf-8")

    again = load_book(sample_epub, SETTINGS, text_dir)
    assert again.chapters[0].title == "Yeni Başlık"
    assert again.chapters[0].text == "Düzeltilmiş paragraf.\n\nİkinci paragraf."
    assert again.chapters[1].text == book.chapters[1].text

    refreshed = load_book(sample_epub, SETTINGS, text_dir, refresh=True)
    assert refreshed.chapters[0].title == "Başlangıç"


def test_a_space_before_the_title_hash_keeps_the_title(sample_epub, tmp_path):
    text_dir = tmp_path / "text"
    first_run = load_book(sample_epub, SETTINGS, text_dir)
    title = first_run.chapters[0].title
    chapter_file = text_dir / "001.txt"
    chapter_file.write_text(" " + chapter_file.read_text(encoding="utf-8"), encoding="utf-8")
    assert load_book(sample_epub, SETTINGS, text_dir).chapters[0].title == title
    chapter_file.write_text("\ufeff" + chapter_file.read_text(encoding="utf-8").lstrip(), encoding="utf-8")
    assert load_book(sample_epub, SETTINGS, text_dir).chapters[0].title == title
