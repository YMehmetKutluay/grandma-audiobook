import pytest

from audiobook.config import Settings
from audiobook.pipeline import Pipeline
from audiobook.text.soften import make_softener, soften_future, soften_present
from audiobook.tts.fake import FakeProvider

from test_pipeline import make_book, make_pipeline


@pytest.mark.parametrize(
    "written, spoken",
    [
        ("olacak", "olucak"),
        ("yapacak", "yapıcak"),
        ("gelecek", "gelicek"),
        ("görecek", "görücek"),
        ("okuyacak", "okuyucak"),
        ("kalacaklar", "kalıcaklar"),
        ("yapacağım", "yapıcam"),
        ("geleceğim", "gelicem"),
        ("olacağız", "olucaz"),
        ("gelecekler", "gelicekler"),
        ("yapacaksın", "yapıcaksın"),
        ("Olacak", "Olucak"),
        ("OLACAK", "OLUCAK"),
    ],
)
def test_future_tense_follows_vowel_harmony(written, spoken):
    assert soften_future(written) == spoken


@pytest.mark.parametrize("word", ["yiyecek", "içecek", "yakacak", "ocak", "gelir", "yapmayacak", "gelmeyecek", "acak"])
def test_future_leaves_nouns_negatives_and_other_words_alone(word):
    assert soften_future(word) == word


@pytest.mark.parametrize(
    "written, spoken",
    [
        ("geliyor", "geliyo"),
        ("okuyor", "okuyo"),
        ("geliyorum", "geliyom"),
        ("geliyorsun", "geliyosun"),
        ("geliyoruz", "geliyoz"),
        ("geliyorlar", "geliyolar"),
        ("Geliyor", "Geliyo"),
    ],
)
def test_present_drops_the_r(written, spoken):
    assert soften_present(written) == spoken


@pytest.mark.parametrize("word", ["gelir", "yor", "gitti"])
def test_present_leaves_other_words_alone(word):
    assert soften_present(word) == word


def test_only_the_last_word_of_each_sentence_changes():
    soften = make_softener(future=True, present=False)
    text = "Yarın gelecek diyorlar. Sonra olacak! Ne yapacak? Bence olacak… O gelecek, ama geç."
    assert soften(text) == "Yarın gelecek diyorlar. Sonra olucak! Ne yapıcak? Bence olucak… O gelecek, ama geç."


def test_closing_quotes_and_a_last_sentence_without_a_full_stop():
    soften = make_softener(future=True, present=True)
    assert soften('"Bu iş olacak." Dedi. Gidiyor') == '"Bu iş olucak." Dedi. Gidiyor'
    assert soften("Her şey olacak.\u201d") == "Her şey olucak.\u201d"
    assert soften("Her şey geliyor.") == "Her şey geliyo."


def test_each_rule_has_its_own_switch():
    assert make_softener(False, False) is None
    assert make_softener(True, False)("Gelecek. Geliyor.") == "Gelicek. Geliyor."
    assert make_softener(False, True)("Gelecek. Geliyor.") == "Gelecek. Geliyo."


class ClonedFakeProvider(FakeProvider):
    spoken_spelling = True  # like XTTS: a voice that imitates a person


def test_verbs_are_respelled_only_for_voices_that_imitate_a_person(tmp_path):
    book = make_book(["Yarın her şey olacak. Sonra herkes gelecek."])
    plain, plain_provider = make_pipeline(tmp_path / "plain", intro=False, soften_future_verbs=True)
    plain.build(book)
    assert "olacak" in " ".join(plain_provider.calls)
    cloned, cloned_provider = make_pipeline(
        tmp_path / "cloned", ClonedFakeProvider(), intro=False, soften_future_verbs=True, soften_present_verbs=True
    )
    cloned.build(book)
    spoken = " ".join(cloned_provider.calls)
    assert "olucak" in spoken and "gelicek" in spoken and "olacak" not in spoken


def test_turning_softening_on_rebuilds_a_cloned_voice_chapter_but_not_an_azure_style_one(tmp_path):
    book = make_book()
    off, provider = make_pipeline(tmp_path, ClonedFakeProvider())
    off.build(book)
    on = Pipeline(provider, Settings(provider="fake", voice="fake-voice", soften_future_verbs=True), tmp_path, sleep=lambda s: None)
    assert on.build(book).skipped == 0
    azure_like = Pipeline(FakeProvider(), Settings(provider="fake", voice="fake-voice", soften_future_verbs=True), tmp_path / "x")
    assert azure_like._respell is None
