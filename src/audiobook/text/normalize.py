"""Expand numbers, dates, currency, abbreviations etc. into spoken Turkish."""

from __future__ import annotations

import re

from .turkish import number_to_words, ordinal_to_words

_MONTHS = [
    "",
    "ocak",
    "şubat",
    "mart",
    "nisan",
    "mayıs",
    "haziran",
    "temmuz",
    "ağustos",
    "eylül",
    "ekim",
    "kasım",
    "aralık",
]

# Number with optional thousands dots and decimal comma: 1.250,75 / 3,14 / 42
_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"

_UPPER = "A-ZÇĞİÖŞÜ"


# --- helpers -----------------------------------------------------------------


def _split_number(token: str) -> tuple[int, str | None]:
    """'1.250,75' -> (1250, '75'); '42' -> (42, None)."""
    integer, _, frac = token.partition(",")
    return int(integer.replace(".", "")), (frac or None)


def _number_token_to_words(token: str) -> str:
    integer, frac = _split_number(token)
    words = number_to_words(integer)
    if frac is None:
        return words
    zeros = len(frac) - len(frac.lstrip("0"))
    frac_words = " ".join(["sıfır"] * zeros)
    rest = frac.lstrip("0")
    if rest:
        frac_words = f"{frac_words} {number_to_words(int(rest))}".strip()
    return f"{words} virgül {frac_words}"


# --- abbreviations -------------------------------------------------------------

_ABBREVIATIONS = {
    "Dr.": "doktor",
    "Prof.": "profesör",
    "Doç.": "doçent",
    "Yrd.": "yardımcı",
    "Av.": "avukat",
    "Müh.": "mühendis",
    "Bkz.": "bakınız",
    "Sn.": "sayın",
    "Cad.": "cadde",
    "Sok.": "sokak",
    "Mah.": "mahalle",
    "örn.": "örneğin",
    "M.Ö.": "milattan önce",
    "M.S.": "milattan sonra",
}
_ABBR_RE = re.compile(
    "(?<![\\wçğıöşüÇĞİÖŞÜ])(" + "|".join(re.escape(a) for a in sorted(_ABBREVIATIONS, key=len, reverse=True)) + ")"
)

# Abbreviations that often end a sentence: keep a full stop if a new sentence follows.
_SENTENCE_FINAL = {"vb.": "ve benzeri", "vs.": "vesaire", "vd.": "ve diğerleri"}
_SENTENCE_FINAL_RE = re.compile(r"(?<![\wçğıöşü])(vb|vs|vd)\.")

_NO_RE = re.compile(r"\bNo\.\s*(?=\d)")
_UNITS = {"km": "kilometre", "kg": "kilogram", "cm": "santimetre", "mm": "milimetre"}
_UNIT_RE = re.compile(r"(?<=\d)\s?(km|kg|cm|mm)\b")


def _expand_abbreviations(text: str) -> str:
    text = _ABBR_RE.sub(lambda m: _ABBREVIATIONS[m.group(1)], text)

    def sentence_final(m: re.Match) -> str:
        expansion = _SENTENCE_FINAL[m.group(1) + "."]
        following = text_ref[0][m.end():]
        return expansion + ("." if re.match(rf"\s+[{_UPPER}]", following) else "")

    text_ref = [text]
    text = _SENTENCE_FINAL_RE.sub(sentence_final, text)
    text = _NO_RE.sub("numara ", text)
    text = _UNIT_RE.sub(lambda m: " " + _UNITS[m.group(1)], text)
    return text


# --- acronyms ------------------------------------------------------------------
# Turkish letter names, so that an acronym is read letter by letter instead of as a made-up word.
_LETTER_NAMES = {
    "a": "a", "b": "be", "c": "ce", "ç": "çe", "d": "de", "e": "e", "f": "fe", "g": "ge", "ğ": "yumuşak ge",
    "h": "he", "ı": "ı", "i": "i", "j": "je", "k": "ke", "l": "le", "m": "me", "n": "ne", "o": "o", "ö": "ö",
    "p": "pe", "r": "re", "s": "se", "ş": "şe", "t": "te", "u": "u", "ü": "ü", "v": "ve", "y": "ye", "z": "ze",
    "q": "kü", "w": "çift ve", "x": "iks",
}
_VOWELS_ANY_CASE = set("aeıioöuüAEIİOÖUÜ")
_ROMAN_RE = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
# Initials with dots: F.S. / Y.Ş.İ. / H.G. At least two letters, so a single initial ("J. Smith") is left alone.
_INITIALISM_RE = re.compile(rf"(?<![\wçğıöşüÇĞİÖŞÜ.])((?:[{_UPPER}]\.){{2,}})(?=(\d?))")
# Capital letters without any vowel (KŞM, TBMM, BBC) cannot be a word, so they are an acronym. Capital words with a
# vowel (BÖLÜM, NATO) are left as words; add the acronyms among them to 'pronunciations' in config.yaml (ABD: a be de).
_CAPS_RE = re.compile(rf"(?<![\wçğıöşüÇĞİÖŞÜ.])([{_UPPER}]{{2,}})(?:['’]([a-zçğıöşü]+))?(?![\wçğıöşüÇĞİÖŞÜ])")
def _spell(letters: str) -> str:
    # Commas make the voice say the letters one at a time. With plain spaces it runs them together ("keşeme").
    return ", ".join(_LETTER_NAMES[ch] for ch in letters.lower() if ch in _LETTER_NAMES)
def _spell_acronyms(text: str) -> str:
    def initialism(m: re.Match) -> str:
        spoken = _spell(m.group(1).replace(".", ""))
        following = text[m.end():]
        if m.group(2):  # F.S.632 -> "fe, se, 632"
            return spoken + ", "
        if not following.strip():  # the initials end the paragraph: keep the full stop
            return spoken + "."
        # A comma after the last letter keeps it apart from the next word. The dot of the abbreviation is dropped.
        return spoken + ("," if following[:1].isspace() else "")
    def caps(m: re.Match) -> str:
        word = m.group(1)
        if any(ch in _VOWELS_ANY_CASE for ch in word) or _ROMAN_RE.fullmatch(word):
            return m.group(0)
        spoken = _spell(word)
        if m.group(2):  # KŞM'nin: the ending is said right after the last letter name
            return spoken + m.group(2)
        return spoken + ("," if text[m.end():m.end() + 1].isspace() else "")
    text = _INITIALISM_RE.sub(initialism, text)
    return _CAPS_RE.sub(caps, text)
# --- dates, times, currency, percent -----------------------------------------

_DATE_RE = re.compile(r"(?<![\d.,/])(\d{1,2})[./](\d{1,2})[./](\d{4})(?![\d])")
_TIME_RE = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])(?:['’]([a-zçğıöşü]+))?")

_CURRENCY = {"₺": ("lira", "kuruş"), "TL": ("lira", "kuruş"), "$": ("dolar", "sent"), "€": ("avro", "sent")}
_CURRENCY_SYMBOLS = r"₺|TL|\$|€"
_CURRENCY_BEFORE_RE = re.compile(rf"(?<![\wçğıöşü])({_CURRENCY_SYMBOLS})\s?({_NUM})(?![\d])")
_CURRENCY_AFTER_RE = re.compile(rf"(?<![\d.,])({_NUM})\s?({_CURRENCY_SYMBOLS})(?![\wçğıöşüÇĞİÖŞÜ])")
_PERCENT_BEFORE_RE = re.compile(rf"%\s?({_NUM})")
_PERCENT_AFTER_RE = re.compile(rf"(?<![\d.,])({_NUM})\s?%")


def _date(m: re.Match) -> str:
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    return f"{number_to_words(day)} {_MONTHS[month]} {number_to_words(year)}"


def _time(m: re.Match) -> str:
    hour, minute = int(m.group(1)), int(m.group(2))
    words = number_to_words(hour)
    if minute:
        words += (" sıfır " if minute < 10 else " ") + number_to_words(minute)
    return words + (m.group(3) or "")  # "14:30'da" -> "on dört otuzda"


def _money(token: str, symbol: str) -> str:
    major_name, minor_name = _CURRENCY[symbol]
    integer, frac = _split_number(token)
    words = f"{number_to_words(integer)} {major_name}"
    if frac:
        minor = int(frac.ljust(2, "0")[:2])
        if minor:
            words += f" {number_to_words(minor)} {minor_name}"
    return words


# --- general numbers -----------------------------------------------------------

_ORDINAL_SUFFIX_RE = re.compile(r"\b(\d{1,15})['’]?(?:inci|ıncı|uncu|üncü|nci|ncı|ncu|ncü)\b")
# "3. kat": digits + period + lowercase word. A capital letter after the period is more likely a new sentence.
_ORDINAL_DOT_RE = re.compile(r"(?<![\d.,])(\d{1,3})\.(?=\s+[a-zçğıöşü])")
_NUMBER_SUFFIX_RE = re.compile(rf"(?<![\w.,])({_NUM})['’]([a-zçğıöşüA-ZÇĞİÖŞÜ]+)")
_NUMBER_RE = re.compile(rf"(?<![\w.,])({_NUM})(?![\w]|[.,]\d)")


def normalize_text(text: str) -> str:
    """Convert written forms into words a TTS voice reads correctly in Turkish."""
    text = _expand_abbreviations(text)
    text = _DATE_RE.sub(_date, text)
    text = _TIME_RE.sub(_time, text)
    text = _CURRENCY_BEFORE_RE.sub(lambda m: _money(m.group(2), m.group(1)), text)
    text = _CURRENCY_AFTER_RE.sub(lambda m: _money(m.group(1), m.group(2)), text)
    text = _PERCENT_BEFORE_RE.sub(lambda m: "yüzde " + _number_token_to_words(m.group(1)), text)
    text = _PERCENT_AFTER_RE.sub(lambda m: "yüzde " + _number_token_to_words(m.group(1)), text)
    text = _spell_acronyms(text)  # after currency ("50 TL"), before numbers ("F.S.632" needs its space)
    text = _ORDINAL_SUFFIX_RE.sub(lambda m: ordinal_to_words(int(m.group(1))), text)
    text = _ORDINAL_DOT_RE.sub(lambda m: ordinal_to_words(int(m.group(1))), text)
    text = _NUMBER_SUFFIX_RE.sub(lambda m: _number_token_to_words(m.group(1)) + m.group(2).lower(), text)
    text = _NUMBER_RE.sub(lambda m: _number_token_to_words(m.group(1)), text)
    return re.sub(r"[ \t]{2,}", " ", text)
