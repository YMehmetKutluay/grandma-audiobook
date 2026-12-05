import pytest

from audiobook.text import (
    apply_pronunciations,
    chunk_paragraph,
    clean_text,
    load_pronunciations,
    normalize_text,
    pronunciations_from_mapping,
)
from audiobook.text.turkish import number_to_words, ordinal_to_words, tr_lower, tr_upper


@pytest.mark.parametrize(
    "number,words",
    [
        (0, "sıfır"),
        (7, "yedi"),
        (10, "on"),
        (21, "yirmi bir"),
        (100, "yüz"),
        (101, "yüz bir"),
        (200, "iki yüz"),
        (1000, "bin"),
        (1001, "bin bir"),
        (2000, "iki bin"),
        (1453, "bin dört yüz elli üç"),
        (1980, "bin dokuz yüz seksen"),
        (100000, "yüz bin"),
        (1000000, "bir milyon"),
        (2500000, "iki milyon beş yüz bin"),
        (-5, "eksi beş"),
    ],
)
def test_number_to_words(number, words):
    assert number_to_words(number) == words


@pytest.mark.parametrize(
    "number,words",
    [(1, "birinci"), (2, "ikinci"), (3, "üçüncü"), (4, "dördüncü"), (10, "onuncu"), (21, "yirmi birinci"), (100, "yüzüncü")],
)
def test_ordinals(number, words):
    assert ordinal_to_words(number) == words


def test_turkish_casing():
    assert tr_lower("IŞIK İSTANBUL") == "ışık istanbul"
    assert tr_upper("ışık istanbul") == "IŞIK İSTANBUL"
    assert tr_lower("ISPARTA") == "ısparta"


@pytest.mark.parametrize(
    "source,expected",
    [
        ("1453 yılında", "bin dört yüz elli üç yılında"),
        ("12.05.1980 tarihinde", "on iki mayıs bin dokuz yüz seksen tarihinde"),
        ("Saat 14:30'da", "Saat on dört otuzda"),
        ("Saat 9:05", "Saat dokuz sıfır beş"),
        ("1990'larda", "bin dokuz yüz doksanlarda"),
        ("3. kat", "üçüncü kat"),
        ("3'üncü kat", "üçüncü kat"),
        ("%50 indirim", "yüzde elli indirim"),
        ("50% indirim", "yüzde elli indirim"),
        ("50 TL", "elli lira"),
        ("₺12,50", "on iki lira elli kuruş"),
        ("3,14", "üç virgül on dört"),
        ("1.250 kişi", "bin iki yüz elli kişi"),
        ("Dr. Ahmet geldi", "doktor Ahmet geldi"),
        ("M.Ö. 500", "milattan önce beş yüz"),
        ("10 km yol", "on kilometre yol"),
        ("A4 kağıdı", "A4 kağıdı"),
    ],
)
def test_normalize(source, expected):
    assert normalize_text(source) == expected


def test_normalize_keeps_sentence_end_after_abbreviation():
    assert normalize_text("Kitap, defter vb. Sonra gitti.") == "Kitap, defter ve benzeri. Sonra gitti."
    assert normalize_text("kitap vb. almak") == "kitap ve benzeri almak"


def test_normalize_keeps_turkish_letters():
    text = "Çağlar boyunca şöyle ığdır üzüm."
    assert normalize_text(text) == text


def test_sentence_start_number_is_not_an_ordinal():
    assert normalize_text("Tam 5. Sonra gitti.") == "Tam 5. Sonra gitti.".replace("5", "beş")


def test_clean_text():
    cleaned = clean_text("Bu  bir   cümle¹ .\n\n— Merhaba dedi[12].\u00a0Tamam – evet.")
    assert cleaned == "Bu bir cümle.\n\nMerhaba dedi. Tamam, evet."


def test_clean_text_preserves_turkish_characters():
    text = "İstanbul'un ığdırlı çocukları şöyle güldü."
    assert clean_text(text) == text.replace("'", "'")


def test_pronunciations(tmp_path):
    file = tmp_path / "p.txt"
    file.write_text("# comment\nBeethoven = Betoven\nIsparta = Ispartaa\n", encoding="utf-8")
    entries = load_pronunciations(file)
    assert apply_pronunciations("beethoven ve BEETHOVEN, Beethoven'in", entries) == "Betoven ve Betoven, Betoven'in"
    assert apply_pronunciations("Isparta'da ısparta", entries) == "Ispartaa'da Ispartaa"
    assert apply_pronunciations("Beethovenlar", entries) == "Beethovenlar"  # whole words only


@pytest.mark.parametrize("limit", [60, 120, 400])
def test_chunks_respect_limit_and_never_split_words(limit):
    paragraph = " ".join(
        f"Bu, {i}. cümlenin uzun ve virgüllerle dolu bir örneği, sonunda biraz daha uzayıp gidiyor." for i in range(40)
    )
    paragraph += " " + " ".join(["çokuzunbirkelimeolmayan"] * 30)
    chunks = chunk_paragraph(paragraph, limit)
    assert all(len(c) <= limit for c in chunks)
    assert " ".join(chunks).split() == paragraph.split()  # nothing lost, no word cut


def test_chunks_merge_short_sentences():
    assert chunk_paragraph("Bir. İki. Üç.", 200) == ["Bir. İki. Üç."]


def test_chunk_empty():
    assert chunk_paragraph("   ", 100) == []
def test_one_sentence_per_chunk_when_asked():
    assert chunk_paragraph("Bir. İki. Üç.", 200, one_sentence_per_chunk=True) == ["Bir.", "İki.", "Üç."]
def test_one_sentence_per_chunk_still_splits_long_sentences_and_loses_nothing():
    text = "Kısa cümle. " + "Uzun, " * 30 + "bir cümle sonu. Son."
    chunks = chunk_paragraph(text, 60, one_sentence_per_chunk=True)
    assert all(len(c) <= 60 for c in chunks)
    assert " ".join(chunks).split() == text.split()
    assert chunks[0] == "Kısa cümle." and chunks[-1] == "Son."
def test_ends_sentence():
    from audiobook.text import ends_sentence
    assert ends_sentence("Gitti.") and ends_sentence("Gitti?\u201d") and ends_sentence("Gitti…")
    assert not ends_sentence("Gitti,") and not ends_sentence("Gitti")
@pytest.mark.parametrize(
    "written, spoken",
    [
        ("Londra Merkez KŞM Müdürü geldi.", "Londra Merkez ke, şe, me, Müdürü geldi."),
        ("Zaten F.S. 632'de bu soru sorulmazdı.", "Zaten fe, se, altı yüz otuz ikide bu soru sorulmazdı."),
        ("F.S.632'nin yapısı.", "fe, se, altı yüz otuz ikinin yapısı."),
        ("bir Y.Ş.İ. yaptırsan iyi olur.", "bir ye, şe, i, yaptırsan iyi olur."),
        ("H.G. Wells'in kitabı.", "he, ge, Wells'in kitabı."),
        ("BBC'nin haberi, TBMM'de.", "be, be, cenin haberi, te, be, me, mede."),
        ("Sonuç: F.S.", "Sonuç: fe, se."),
    ],
)
def test_acronyms_are_spelled_letter_by_letter(written, spoken):
    assert normalize_text(written) == spoken
@pytest.mark.parametrize(
    "text",
    ["ÜÇÜNCÜ BÖLÜM", "NATO ile NASA", "XIV. Louis geldi", "J. Smith geldi", "Dr. Aydın geldi", "TAZELİĞİ GARANTİLİDİR"],
)
def test_capital_words_with_vowels_roman_numerals_and_single_initials_are_not_spelled(text):
    spelled = normalize_text(text)
    assert "," not in spelled and " be" not in spelled
    assert spelled.replace("doktor", "Dr.") == text or text.startswith("Dr.")
def test_acronym_in_pronunciations_overrides_the_automatic_rule():
    entries = pronunciations_from_mapping({"KŞM": "kuluçka merkezi"})
    assert normalize_text(apply_pronunciations("KŞM Müdürü", entries)) == "kuluçka merkezi Müdürü"
