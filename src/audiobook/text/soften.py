"""Spoken forms of sentence-final verbs.

Written Turkish and spoken Turkish differ in the last verb of a sentence. A speaker says "olucak" for the written
"olacak" and "geliyo" for "geliyor". A voice that reads the written form sounds stiff, so the text sent to the voice
can be respelled the way it is said. The book text and the editable text files are never changed.

Only the last word before . ! ? or an ellipsis is touched.

Future tense (-acak/-ecek): the first vowel of the suffix becomes a high vowel that follows vowel harmony with the
last vowel of the stem: a, ı -> ı; e, i -> i; o, u -> u; ö, ü -> ü. Person endings contract as in speech:
yapacağım -> yapıcam, yapacağız -> yapıcaz.

Present tense (-yor): the final r is dropped: geliyor -> geliyo, geliyorum -> geliyom, geliyorsun -> geliyosun.
"""
from __future__ import annotations

import re
from typing import Callable

from .turkish import tr_lower, tr_upper

_LETTERS = r"\wçğıöşüÇĞİÖŞÜ"
# A word followed by the end of a sentence: the word, the sentence punctuation (with closing quotes), then a space or the end.
_SENTENCE_FINAL_WORD = re.compile(
    rf"(?<![{_LETTERS}])(?P<word>[{_LETTERS}]+)(?P<end>[.!?…]+[\"')\]»”’]*)(?=\s|$)"
)
_VOWELS = "aeıioöuü"
_HARMONY = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}

# Future tense: (written ending, spoken ending without the vowel, which depends on the stem). "a" and "e" stand for the vowel.
_FUTURE_ENDINGS = [
    ("acağım", "cam"), ("eceğim", "cem"),
    ("acağız", "caz"), ("eceğiz", "cez"),
    ("acaksınız", "caksınız"), ("eceksiniz", "ceksiniz"),
    ("acaksın", "caksın"), ("eceksin", "ceksin"),
    ("acaklar", "caklar"), ("ecekler", "cekler"),
    ("acak", "cak"), ("ecek", "cek"),
]
# Words that end like a future tense verb but are nouns when they end a sentence ("yiyecek" = food, "içecek" = drink).
_FUTURE_NOUNS = {"yiyecek", "içecek", "yakacak"}
_PRESENT_ENDINGS = [("yorsunuz", "yosunuz"), ("yorsun", "yosun"), ("yorum", "yom"), ("yoruz", "yoz"), ("yorlar", "yolar"), ("yor", "yo")]


def _last_vowel(text: str) -> str | None:
    for ch in reversed(text):
        if ch in _VOWELS:
            return ch
    return None


def soften_future(word: str) -> str:
    """'olacak' -> 'olucak'. Words that are not a future tense verb are returned unchanged."""
    lower = tr_lower(word)
    if lower in _FUTURE_NOUNS:
        return word
    for written, spoken in _FUTURE_ENDINGS:
        if not lower.endswith(written):
            continue
        stem = lower[: -len(written)]
        vowel = _last_vowel(stem)
        # A stem without a vowel is not a verb stem. Negatives (yapmayacak) change shape in speech, so they are left alone.
        if vowel is None or stem.endswith(("may", "mey")):
            return word
        return _restore_case(word, stem + _HARMONY[vowel] + spoken)
    return word


def soften_present(word: str) -> str:
    """'geliyor' -> 'geliyo'. Words that are not a present tense verb are returned unchanged."""
    lower = tr_lower(word)
    for written, spoken in _PRESENT_ENDINGS:
        if lower.endswith(written):
            stem = lower[: -len(written)]
            # The suffix is -yor after a vowel and -(ı)yor after a consonant: either way a vowel precedes the y.
            if len(stem) >= 2 and stem[-1] in _VOWELS:
                return _restore_case(word, stem + spoken)
            return word
    return word


def _restore_case(original: str, result: str) -> str:
    if len(original) > 1 and original == tr_upper(original):
        return tr_upper(result)
    if original[:1] == tr_upper(original[:1]) and original[:1] != tr_lower(original[:1]):
        return tr_upper(result[:1]) + result[1:]
    return result


def make_softener(future: bool, present: bool) -> Callable[[str], str] | None:
    """A function that respells the sentence-final verbs of a text, or None when nothing is switched on."""
    if not (future or present):
        return None

    def soften_word(word: str) -> str:
        if future:
            changed = soften_future(word)
            if changed != word:
                return changed
        return soften_present(word) if present else word

    def soften(text: str) -> str:
        return _SENTENCE_FINAL_WORD.sub(lambda m: soften_word(m.group("word")) + m.group("end"), text)

    return soften
